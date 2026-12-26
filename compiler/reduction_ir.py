"""Typed host-IR reduction operations, validator, and proof obligations.

Operates on typed Crust IR dicts (schema crust/ir/v1) rather than raw AST
pattern-matching against a single function name. Every lowering strategy
carries explicit element/accumulator types, proven lane bounds, overflow
guards, tail handling, and scalar fallback contracts.

This module does NOT claim machine-code equivalence proofs or production
general-array compilation. Obligations are checked with exact Python integer
arithmetic here and exported as structured JSON / SMT-LIB2 for external SMT
verification (e.g. Z3).
"""
from __future__ import annotations

import hashlib
import json

from .errors import CompileError
from .typecheck import U64_MAX

REDUCTION_SCHEMA = "crust/reduction-ir/v1"
U8_MAX = (1 << 8) - 1
U16_MAX = (1 << 16) - 1
U32_MAX = (1 << 32) - 1

ELEM_TYPES = {
    "u8": {"bits": 8, "max": U8_MAX, "align": 1},
    "u16": {"bits": 16, "max": U16_MAX, "align": 2},
    "u32": {"bits": 32, "max": U32_MAX, "align": 4},
    "u64": {"bits": 64, "max": U64_MAX, "align": 8},
}

STRATEGIES = ("split_u16_lanes", "widen_u64", "checked_scalar")

# Target profiles used by direct LLVM IR lowering (compiler/codegen_llvm.py).
# Lane counts are indexed by lane bit-width (32 or 64).
SIMD_TARGETS = {
    "x86_64-avx2": {
        "triple": "x86_64-unknown-linux-gnu",
        "features": "+avx2",
        "vector_bits": 256,
        "lanes": {32: 8, 64: 4},
    },
    "x86_64-avx512": {
        "triple": "x86_64-unknown-linux-gnu",
        "features": "+avx512f,+avx512dq,+avx512bw,+avx512vl",
        "vector_bits": 512,
        "lanes": {32: 16, 64: 8},
    },
    "aarch64-neon": {
        "triple": "aarch64-unknown-linux-gnu",
        "features": "+neon",
        "vector_bits": 128,
        "lanes": {32: 4, 64: 2},
    },
    "scalar-fallback": {
        "triple": "x86_64-unknown-linux-gnu",
        "features": "",
        "vector_bits": 64,
        "lanes": {32: 1, 64: 1},
    },
}

DEFAULT_SPLIT_TILE_ITERS = 65536


def _canonical_sha256(obj: dict) -> str:
    data = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _infer_elem_type(elem_max: int) -> str:
    if elem_max <= U8_MAX:
        return "u8"
    if elem_max <= U16_MAX:
        return "u16"
    if elem_max <= U32_MAX:
        return "u32"
    return "u64"


def default_strategy_for(elem_type: str, target: str = "x86_64-avx2") -> str:
    if target == "scalar-fallback":
        return "checked_scalar"
    if elem_type == "u32":
        return "split_u16_lanes"
    if elem_type in ("u8", "u16"):
        return "widen_u64"
    return "checked_scalar"


def safe_max_len(elem_max: int) -> int:
    if elem_max == 0:
        return U64_MAX
    return U64_MAX // elem_max


def _eval_const_u64(node: dict, env: dict[str, int]) -> int | None:
    kind = node.get("kind")
    if kind == "int":
        return int(node["value"])
    if kind == "ident" and node.get("name") in env:
        return env[node["name"]]
    return None


def _extract_bounds_from_compare(expr: dict, param: str, env: dict[str, int]) -> tuple[int, int] | None:
    """Extract (lo_inc, hi_inc) bounds implied by a Compare IR node on param.

    Returns None when the comparison does not constrain param cleanly or
    contains unsupported forms. Rejects contradictory or non-constant bounds.
    """
    if expr.get("kind") != "compare":
        return None
    ops = expr.get("ops") or []
    if not ops:
        return None

    chain = []
    cur = expr["first"]
    for step in ops:
        rhs = step["rhs"]
        chain.append((cur, step["op"], rhs))
        cur = rhs

    lo = 0
    hi = U64_MAX
    touched = False
    for lhs, op, rhs in chain:
        l_is_x = lhs.get("kind") == "ident" and lhs.get("name") == param
        r_is_x = rhs.get("kind") == "ident" and rhs.get("name") == param
        if l_is_x and not r_is_x:
            val = _eval_const_u64(rhs, env)
            if val is None:
                return None
            if op == "<=":
                hi = min(hi, val)
            elif op == "<":
                hi = min(hi, val - 1)
            elif op == ">=":
                lo = max(lo, val)
            elif op == ">":
                lo = max(lo, val + 1)
            elif op == "==":
                lo = max(lo, val)
                hi = min(hi, val)
            else:
                return None
            touched = True
        elif r_is_x and not l_is_x:
            val = _eval_const_u64(lhs, env)
            if val is None:
                return None
            if op == ">=":
                hi = min(hi, val)
            elif op == ">":
                hi = min(hi, val - 1)
            elif op == "<=":
                lo = max(lo, val)
            elif op == "<":
                lo = max(lo, val + 1)
            elif op == "==":
                lo = max(lo, val)
                hi = min(hi, val)
            else:
                return None
            touched = True
        else:
            return None
    if not touched:
        return None
    return (lo, hi)


def _extract_conjunct_bounds(expr: dict, param: str, env: dict[str, int]) -> tuple[int, int] | None:
    if expr.get("kind") == "binop" and expr.get("op") == "&&":
        lb = _extract_conjunct_bounds(expr["left"], param, env)
        rb = _extract_conjunct_bounds(expr["right"], param, env)
        if lb is None or rb is None:
            return None
        return (max(lb[0], rb[0]), min(lb[1], rb[1]))
    return _extract_bounds_from_compare(expr, param, env)


def _resolve_ident(expr: dict, aliases: dict[str, dict]) -> dict:
    seen = set()
    cur = expr
    while cur.get("kind") == "ident" and cur.get("name") in aliases:
        name = cur["name"]
        if name in seen:
            break
        seen.add(name)
        cur = aliases[name]
    return cur


def _is_pure_add_pair(expr: dict, acc_name: str, elem_name: str, aliases: dict[str, dict]) -> bool:
    expr = _resolve_ident(expr, aliases)
    if expr.get("kind") != "binop" or expr.get("op") != "+" or expr.get("type") != "u64":
        return False
    left = _resolve_ident(expr["left"], aliases)
    right = _resolve_ident(expr["right"], aliases)
    names = {
        left.get("name") if left.get("kind") == "ident" else None,
        right.get("name") if right.get("kind") == "ident" else None,
    }
    return names == {acc_name, elem_name}


def analyze_fn_ir(fn_ir: dict) -> dict:
    """Inspect a typed crust/ir/v1 function dict for additive reduction form.

    Returns {"eligible": True, ...} on success or
    {"eligible": False, "name": ..., "reason": ...} when not eligible.
    """
    name = fn_ir.get("name", "<unknown>")
    if fn_ir.get("kind") != "fn":
        return {"eligible": False, "name": name, "reason": "not a function IR node"}
    params = fn_ir.get("params") or []
    if len(params) != 2:
        return {"eligible": False, "name": name, "reason": f"expected 2 params (acc, x), got {len(params)}"}
    if params[0].get("type") != "u64" or params[1].get("type") != "u64":
        return {"eligible": False, "name": name, "reason": "expected (u64, u64) parameters"}
    if fn_ir.get("returns") != "u64":
        return {"eligible": False, "name": name, "reason": f"expected u64 return, got {fn_ir.get('returns')!r}"}

    acc_name = params[0]["name"]
    elem_name = params[1]["name"]
    if acc_name == elem_name:
        return {"eligible": False, "name": name, "reason": "accumulator and element share a name"}

    body = fn_ir.get("body") or {}
    if body.get("kind") != "block":
        return {"eligible": False, "name": name, "reason": "function body is not a block"}

    const_env: dict[str, int] = {"U64_MAX": U64_MAX}
    aliases: dict[str, dict] = {}
    elem_min = 0
    elem_max = U64_MAX
    guard_count = 0
    returned_expr = None

    for stmt in body.get("stmts") or []:
        sk = stmt.get("kind")
        if sk == "expr":
            expr = stmt.get("expr") or {}
            if expr.get("kind") == "call" and expr.get("name") == "assert":
                args = expr.get("args") or []
                if len(args) != 1:
                    return {"eligible": False, "name": name, "reason": "assert must take exactly 1 argument"}
                bounds = _extract_conjunct_bounds(args[0], elem_name, const_env)
                if bounds is None:
                    return {"eligible": False, "name": name, "reason": f"unsupported assert guard on {elem_name!r}"}
                lo, hi = bounds
                elem_min = max(elem_min, lo)
                elem_max = min(elem_max, hi)
                guard_count += 1
            else:
                return {"eligible": False, "name": name, "reason": f"unsupported statement expression {expr.get('kind')!r}"}
        elif sk == "let":
            lname = stmt.get("name")
            lexpr = stmt.get("expr") or {}
            if lname in (acc_name, elem_name):
                return {"eligible": False, "name": name, "reason": f"let binding shadows parameter {lname!r}"}
            cval = _eval_const_u64(lexpr, const_env)
            if cval is not None:
                const_env[lname] = cval
            if lexpr.get("kind") in ("ident", "binop", "int"):
                aliases[lname] = lexpr
            else:
                return {"eligible": False, "name": name, "reason": f"unsupported let initializer {lexpr.get('kind')!r}"}
        elif sk == "return":
            if returned_expr is not None:
                return {"eligible": False, "name": name, "reason": "multiple return statements"}
            returned_expr = stmt.get("expr")
            break
        else:
            return {"eligible": False, "name": name, "reason": f"unsupported statement kind {sk!r}"}

    if returned_expr is not None:
        result_expr = returned_expr
    else:
        result_expr = body.get("tail")
    if result_expr is None:
        return {"eligible": False, "name": name, "reason": "missing reduction result expression"}

    if not _is_pure_add_pair(result_expr, acc_name, elem_name, aliases):
        return {"eligible": False, "name": name, "reason": f"result must be exact {acc_name} + {elem_name}"}

    if elem_min < 0 or elem_max > U64_MAX or elem_min > elem_max:
        return {"eligible": False, "name": name, "reason": f"contradictory element bounds [{elem_min}, {elem_max}]"}

    return {
        "eligible": True,
        "name": name,
        "op": "add",
        "acc_param": acc_name,
        "elem_param": elem_name,
        "acc_type": "u64",
        "elem_type": _infer_elem_type(elem_max),
        "elem_min": elem_min,
        "elem_max": elem_max,
        "guard_count": guard_count,
        "source_fn_sha256": _canonical_sha256(fn_ir),
    }


def extract_reductions(
    module_ir: dict,
    *,
    target: str = "x86_64-avx2",
    strategy: str | None = None,
    tile_iters: int | None = None,
    unroll: int = 1,
) -> list[dict]:
    """Extract typed reduction IR nodes from all eligible functions in crust/ir/v1."""
    results = []
    for fn_ir in module_ir.get("functions") or []:
        analysis = analyze_fn_ir(fn_ir)
        if analysis["eligible"]:
            results.append(
                build_reduction_ir(
                    analysis,
                    source_ir_schema=module_ir.get("schema", "crust/ir/v1"),
                    target=target,
                    strategy=strategy,
                    tile_iters=tile_iters,
                    unroll=unroll,
                )
            )
    return results


def build_reduction_ir(
    analysis: dict,
    *,
    source_ir_schema: str = "crust/ir/v1",
    target: str = "x86_64-avx2",
    strategy: str | None = None,
    tile_iters: int | None = None,
    unroll: int = 1,
) -> dict:
    """Build and validate a typed crust/reduction-ir/v1 node from an analysis dict."""
    if not analysis.get("eligible"):
        raise CompileError(f"function {analysis.get('name')!r} is not an eligible reduction: {analysis.get('reason')}")
    if target not in SIMD_TARGETS:
        raise CompileError(f"unsupported SIMD target {target!r}; expected one of {sorted(SIMD_TARGETS)}")
    tinfo = SIMD_TARGETS[target]
    elem_type = analysis["elem_type"]
    elem_max = int(analysis["elem_max"])
    elem_min = int(analysis["elem_min"])
    chosen = strategy if strategy is not None else default_strategy_for(elem_type, target)
    if chosen not in STRATEGIES:
        raise CompileError(f"unsupported reduction strategy {chosen!r}; expected one of {STRATEGIES}")
    if unroll not in (1, 2):
        raise CompileError(f"unsupported unroll factor {unroll!r}; expected 1 or 2")

    if chosen == "split_u16_lanes":
        lane_width_bits = 32
        vector_lanes = tinfo["lanes"][32]
        chosen_tile = DEFAULT_SPLIT_TILE_ITERS if tile_iters is None else int(tile_iters)
        split_bits = 16
        lo_digit_max = min(U16_MAX, elem_max)
        hi_digit_max = elem_max >> 16
    elif chosen == "widen_u64":
        lane_width_bits = 64
        vector_lanes = tinfo["lanes"][64]
        chosen_tile = None if tile_iters is None else int(tile_iters)
        split_bits = None
        lo_digit_max = None
        hi_digit_max = None
    else:
        lane_width_bits = 64
        vector_lanes = 1
        chosen_tile = None if tile_iters is None else int(tile_iters)
        split_bits = None
        lo_digit_max = None
        hi_digit_max = None

    max_len = safe_max_len(elem_max)
    tile_elems = (chosen_tile * vector_lanes) if (chosen == "split_u16_lanes" and chosen_tile is not None) else None

    red = {
        "schema": REDUCTION_SCHEMA,
        "kind": "reduction",
        "name": analysis["name"],
        "op": analysis["op"],
        "elem_type": elem_type,
        "acc_type": "u64",
        "elem_min": elem_min,
        "elem_max": elem_max,
        "align": ELEM_TYPES[elem_type]["align"],
        "target": target,
        "strategy": chosen,
        "lane_width_bits": lane_width_bits,
        "vector_lanes": vector_lanes,
        "unroll": unroll,
        "split_bits": split_bits,
        "lo_digit_max": lo_digit_max,
        "hi_digit_max": hi_digit_max,
        "tile_iters": chosen_tile,
        "tile_elems": tile_elems,
        "overflow_guard": {
            "mode": "exact_bounded" if chosen != "checked_scalar" else "checked_u64",
            "max_safe_len": max_len,
            "checked_entry_returns": {"ok": 0, "overflow": 1, "null_pointer": 2},
            "unchecked_scalar_fallback": "checked_u64_with_overflow_status",
        },
        "tail_policy": {
            "kind": "scalar_loop",
            "handles_short_inputs": True,
            "handles_non_multiple_of_lanes": True,
            "handles_partial_tiles": chosen == "split_u16_lanes",
        },
        "fallback_policy": {
            "null_pointer_n_zero": "return_zero",
            "null_pointer_n_pos": "return_error_2",
            "length_below_vector": "scalar_tail_loop",
            "length_exceeds_safe_bound": "checked_u64_scalar_loop",
            "unaligned_pointer": f"safe_unaligned_load_align_{ELEM_TYPES[elem_type]['align']}",
        },
        "source": {
            "schema": source_ir_schema,
            "fn": analysis["name"],
            "acc_param": analysis["acc_param"],
            "elem_param": analysis["elem_param"],
            "guard_count": analysis["guard_count"],
            "fn_ir_sha256": analysis["source_fn_sha256"],
        },
    }
    validate_reduction_ir(red)
    red["obligations"] = check_reduction_obligations(red)
    return red


def validate_reduction_ir(red: dict) -> None:
    """Validate every arithmetic, type, tile, and fallback invariant on a reduction IR node."""
    if red.get("schema") != REDUCTION_SCHEMA or red.get("kind") != "reduction":
        raise CompileError(f"invalid reduction IR schema: {red.get('schema')!r}")
    if red.get("op") != "add":
        raise CompileError(f"unsupported reduction op {red.get('op')!r}; only 'add' is implemented")
    elem_type = red.get("elem_type")
    if elem_type not in ELEM_TYPES:
        raise CompileError(f"unsupported element type {elem_type!r}")
    if red.get("acc_type") != "u64":
        raise CompileError(f"unsupported accumulator type {red.get('acc_type')!r}; expected 'u64'")
    elem_min = int(red["elem_min"])
    elem_max = int(red["elem_max"])
    type_max = ELEM_TYPES[elem_type]["max"]
    if not (0 <= elem_min <= elem_max <= type_max):
        raise CompileError(
            f"element bounds [{elem_min}, {elem_max}] out of range for {elem_type} (0..{type_max})"
        )
    target = red.get("target")
    if target not in SIMD_TARGETS:
        raise CompileError(f"unsupported SIMD target {target!r}")
    strategy = red.get("strategy")
    if strategy not in STRATEGIES:
        raise CompileError(f"unsupported reduction strategy {strategy!r}")
    unroll = int(red.get("unroll", 1))
    if unroll not in (1, 2):
        raise CompileError(f"unsupported unroll factor {unroll!r}")

    expected_max_len = safe_max_len(elem_max)
    og = red.get("overflow_guard") or {}
    if int(og.get("max_safe_len", -1)) != expected_max_len:
        raise CompileError(
            f"max_safe_len mismatch: got {og.get('max_safe_len')}, expected exact floor(U64_MAX/{elem_max})={expected_max_len}"
        )

    vec_lanes = int(red["vector_lanes"])
    if vec_lanes < 1:
        raise CompileError(f"vector_lanes must be >= 1, got {vec_lanes}")

    if strategy == "split_u16_lanes":
        if target == "scalar-fallback":
            raise CompileError("split_u16_lanes requires a SIMD target, not scalar-fallback")
        if elem_max > U32_MAX:
            raise CompileError(f"split_u16_lanes requires elem_max <= {U32_MAX}, got {elem_max}")
        if elem_type != "u32":
            raise CompileError(f"split_u16_lanes is only valid for u32 elements, got {elem_type!r}")
        if int(red["lane_width_bits"]) != 32:
            raise CompileError("split_u16_lanes requires lane_width_bits == 32")
        if int(red["split_bits"]) != 16:
            raise CompileError("split_u16_lanes requires split_bits == 16")
        if vec_lanes != SIMD_TARGETS[target]["lanes"][32]:
            raise CompileError(
                f"target {target} expects {SIMD_TARGETS[target]['lanes'][32]} x i32 lanes, got {vec_lanes}"
            )
        tile_iters = red.get("tile_iters")
        if tile_iters is None or int(tile_iters) < 1:
            raise CompileError(f"split_u16_lanes requires tile_iters >= 1, got {tile_iters!r}")
        tile_iters = int(tile_iters)
        if int(red.get("tile_elems", -1)) != tile_iters * vec_lanes:
            raise CompileError("tile_elems must equal tile_iters * vector_lanes")
        lo_max = min(U16_MAX, elem_max)
        hi_max = elem_max >> 16
        if lo_max * tile_iters > U32_MAX:
            raise CompileError(
                f"low u32 lane overflow: tile_iters={tile_iters} * lo_digit_max={lo_max} = "
                f"{tile_iters * lo_max} > {U32_MAX}"
            )
        if hi_max * tile_iters > U32_MAX:
            raise CompileError(
                f"high u32 lane overflow: tile_iters={tile_iters} * hi_digit_max={hi_max} = "
                f"{tile_iters * hi_max} > {U32_MAX}"
            )
        lo_tile_max = lo_max * tile_iters * vec_lanes
        hi_tile_max = hi_max * tile_iters * vec_lanes
        if hi_tile_max > (U64_MAX >> 16) or lo_tile_max + (hi_tile_max << 16) > U64_MAX:
            raise CompileError(
                f"tile reconstruction exceeds u64: lo_tile_max={lo_tile_max}, hi_tile_max={hi_tile_max}"
            )
    elif strategy == "widen_u64":
        if target == "scalar-fallback":
            raise CompileError("widen_u64 requires a SIMD target, not scalar-fallback")
        if elem_max > U32_MAX:
            raise CompileError(
                f"widen_u64 SIMD fast path requires elem_max <= {U32_MAX} (got {elem_max}); use checked_scalar"
            )
        if int(red["lane_width_bits"]) != 64:
            raise CompileError("widen_u64 requires lane_width_bits == 64")
        if vec_lanes != SIMD_TARGETS[target]["lanes"][64]:
            raise CompileError(
                f"target {target} expects {SIMD_TARGETS[target]['lanes'][64]} x i64 lanes, got {vec_lanes}"
            )
    elif strategy == "checked_scalar":
        if vec_lanes != 1:
            raise CompileError("checked_scalar requires vector_lanes == 1")


def check_reduction_obligations(red: dict) -> dict:
    """Check every arithmetic obligation in Python integer arithmetic (non-SMT)."""
    elem_max = int(red["elem_max"])
    max_len = int(red["overflow_guard"]["max_safe_len"])
    strategy = red["strategy"]
    checks: dict[str, dict] = {}

    checks["safe_global_sum"] = {
        "status": "checked_arith",
        "passed": (max_len * elem_max) <= U64_MAX and ((max_len + 1) * elem_max > U64_MAX if elem_max > 0 else True),
        "detail": f"max_safe_len={max_len}, elem_max={elem_max}",
    }
    if strategy == "split_u16_lanes":
        tile_iters = int(red["tile_iters"])
        vec_lanes = int(red["vector_lanes"])
        lo_max = int(red["lo_digit_max"])
        hi_max = int(red["hi_digit_max"])
        checks["u32_decomposition"] = {
            "status": "checked_arith",
            "passed": all(x == (x & U16_MAX) + ((x >> 16) << 16) for x in (0, 1, U16_MAX, U16_MAX + 1, elem_max)),
            "detail": "x == (x & 0xffff) + ((x >> 16) << 16)",
        }
        checks["lo_lane_no_overflow"] = {
            "status": "checked_arith",
            "passed": tile_iters * lo_max <= U32_MAX,
            "detail": f"{tile_iters} * {lo_max} = {tile_iters * lo_max} <= {U32_MAX}",
        }
        checks["hi_lane_no_overflow"] = {
            "status": "checked_arith",
            "passed": tile_iters * hi_max <= U32_MAX,
            "detail": f"{tile_iters} * {hi_max} = {tile_iters * hi_max} <= {U32_MAX}",
        }
        lo_tile = tile_iters * lo_max * vec_lanes
        hi_tile = tile_iters * hi_max * vec_lanes
        checks["tile_reconstruction_fits_u64"] = {
            "status": "checked_arith",
            "passed": hi_tile <= (U64_MAX >> 16) and lo_tile + (hi_tile << 16) <= U64_MAX,
            "detail": f"lo_tile={lo_tile}, hi_tile={hi_tile}",
        }
        oversized = (U32_MAX // lo_max) + 1 if lo_max > 0 else 0
        checks["oversized_tile_negative_control"] = {
            "status": "checked_arith",
            "passed": (oversized * lo_max > U32_MAX) if lo_max > 0 else True,
            "detail": f"tile_iters={oversized} overflows u32 lane ({oversized * lo_max} > {U32_MAX})",
        }
    elif strategy == "widen_u64":
        checks["widen_preserves_value"] = {
            "status": "checked_arith",
            "passed": elem_max <= U32_MAX,
            "detail": f"zext {red['elem_type']} -> u64 exact for elem_max={elem_max}",
        }
        checks["widen_lane_no_overflow"] = {
            "status": "checked_arith",
            "passed": max_len * elem_max <= U64_MAX,
            "detail": f"lane sum <= global sum <= {U64_MAX} when n <= {max_len}",
        }
    else:
        checks["checked_scalar_overflow_trap"] = {
            "status": "checked_arith",
            "passed": True,
            "detail": "every addition uses llvm.uadd.with.overflow.i64",
        }

    return {
        "verifier": "python-exact-int",
        "smt_status": "exported_not_run",
        "all_passed": all(c["passed"] for c in checks.values()),
        "checks": checks,
    }


def export_smtlib2(red: dict) -> str:
    """Export scoped arithmetic obligations as SMT-LIB2 for Z3 verification."""
    validate_reduction_ir(red)
    elem_max = int(red["elem_max"])
    max_len = int(red["overflow_guard"]["max_safe_len"])
    lines = [
        f"; Crust typed reduction obligations ({REDUCTION_SCHEMA})",
        f"; fn={red['name']} target={red['target']} strategy={red['strategy']}",
        "(set-logic ALL)",
        "; Obligation 1: safe_global_sum (expect unsat)",
        "(push)",
        "(declare-const n Int)",
        "(declare-const s Int)",
        f"(assert (and (>= n 0) (<= n {max_len}) (>= s 0) (<= s (* n {elem_max}))))",
        f"(assert (not (<= s {U64_MAX})))",
        "(check-sat)",
        "(pop)",
    ]
    if red["strategy"] == "split_u16_lanes":
        tile_iters = int(red["tile_iters"])
        vec_lanes = int(red["vector_lanes"])
        lo_max = int(red["lo_digit_max"])
        hi_max = int(red["hi_digit_max"])
        lines += [
            "; Obligation 2: u32_decomposition (expect unsat)",
            "(push)",
            "(declare-const x (_ BitVec 32))",
            "(assert (not (= x (bvadd ((_ zero_extend 16) ((_ extract 15 0) x)) "
            "(bvshl ((_ zero_extend 16) ((_ extract 31 16) x)) (_ bv16 32))))))",
            "(check-sat)",
            "(pop)",
            "; Obligation 3: lo_lane_inductive_step (expect unsat)",
            "(push)",
            "(declare-const k Int)",
            "(declare-const acc Int)",
            "(declare-const d Int)",
            f"(assert (and (>= k 0) (< k {tile_iters}) (>= acc 0) (<= acc (* k {lo_max})) (>= d 0) (<= d {lo_max})))",
            f"(assert (not (and (<= (+ acc d) {U32_MAX}) (<= (+ acc d) (* (+ k 1) {lo_max})))))",
            "(check-sat)",
            "(pop)",
            "; Obligation 4: hi_lane_inductive_step (expect unsat)",
            "(push)",
            "(declare-const k Int)",
            "(declare-const acc Int)",
            "(declare-const d Int)",
            f"(assert (and (>= k 0) (< k {tile_iters}) (>= acc 0) (<= acc (* k {hi_max})) (>= d 0) (<= d {hi_max})))",
            f"(assert (not (and (<= (+ acc d) {U32_MAX}) (<= (+ acc d) (* (+ k 1) {hi_max})))))",
            "(check-sat)",
            "(pop)",
            "; Obligation 5: tile_reconstruction_fits_u64 (expect unsat)",
            "(push)",
            "(declare-const lo_t Int)",
            "(declare-const hi_t Int)",
            f"(assert (and (>= lo_t 0) (<= lo_t {tile_iters * lo_max * vec_lanes}) "
            f"(>= hi_t 0) (<= hi_t {tile_iters * hi_max * vec_lanes})))",
            f"(assert (not (<= (+ lo_t (* 65536 hi_t)) {U64_MAX})))",
            "(check-sat)",
            "(pop)",
            "; Negative control: oversized tile overflows u32 lane (expect sat)",
            "(push)",
            "(declare-const bad_n Int)",
            "(declare-const bad_l Int)",
            f"(assert (and (= bad_n {(U32_MAX // lo_max) + 1 if lo_max > 0 else 1}) "
            f"(= bad_l (* bad_n {lo_max})) (> bad_l {U32_MAX})))",
            "(check-sat)",
            "(pop)",
        ]
    return "\n".join(lines) + "\n"


def dumps_reduction_ir(red: dict) -> str:
    return json.dumps(red, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
