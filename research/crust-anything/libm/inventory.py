#!/usr/bin/env python3
"""Deterministic active-body inventory for rust-lang/libm (CA-10).

Reads Rust source files statically without executing build scripts or proc macros.
Separates #[cfg(test)] modules from active candidate bodies and preserves every
blocked body in the denominator with an explicit reason.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

PINNED_COMMIT = "8f7436d260f000f054042545bb6e4c0d99fe35b2"
LICENSE_SPDX = "MIT"

TOKEN_RE = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|r#*\"(?:.*?)\"#*|[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[^\s]",
    re.S,
)
CFG_TEST_RE = re.compile(r"#\s*\[\s*cfg\s*\(\s*test\s*\)\s*\]")
CFG_ATTR_RE = re.compile(r"#\s*\[\s*cfg\s*\([^]]*\)\s*\]")
SIG_RE = re.compile(
    r"^(?P<vis>pub(?:\([^)]*\))?\s+)?(?:const\s+)?(?:unsafe\s+)?(?:extern\s+\"[^\"]*\"\s+)?"
    r"fn\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?P<gen><[^>{]*>)?\s*\((?P<params>[^)]*)\)\s*(?:->\s*(?P<ret>[^{]+))?",
    re.S,
)
GENERIC_DELEGATE_RE = re.compile(
    r"super::generic::(?P<helper>fabs|copysign|fmin|fmax|fminimum|fmaximum|fminimum_num|fmaximum_num|trunc|floor|ceil|round|rint_round)\s*\("
)
ROUNDEVEN_DELEGATE_RE = re.compile(r"\broundeven_impl\s*\(")
NEXTAFTER_NAMES = {"nextafterf": 32, "nextafter": 64}
CALL_RE = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_:]*)!\s*\(|\b([a-zA-Z_][a-zA-Z0-9_:]*)\s*\(")
FLOAT_WIDTH = {"f16": 16, "f32": 32, "f64": 64, "f128": 128}
SUPPORTED_HELPERS = {
    "fabs",
    "copysign",
    "fmin",
    "fmax",
    "fminimum",
    "fmaximum",
    "fminimum_num",
    "fmaximum_num",
    "trunc",
    "floor",
    "ceil",
    "round",
    "roundeven",
    "rint",
    "nextafter",
}


def parse_active_math_modules(libm_root: Path) -> set[str]:
    """Read `mod <name>;` declarations from libm/src/math/mod.rs."""
    mod_rs = libm_root / "libm" / "src" / "math" / "mod.rs"
    if not mod_rs.is_file():
        return set()
    txt = mod_rs.read_text(encoding="utf-8", errors="replace")
    return set(re.findall(r"(?m)^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;", txt))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def strip_test_modules(source: str) -> tuple[str, int]:
    """Remove #[cfg(test)] mod ... { ... } blocks and count removed lines."""
    removed_blocks = 0
    out = source
    while True:
        m = CFG_TEST_RE.search(out)
        if not m:
            break
        # Verify it precedes a `mod` block
        after = out[m.end():]
        mm = re.match(r"(\s|#\[[^\]]*\])*mod\s+[A-Za-z_][A-Za-z0-9_]*\s*\{", after, re.S)
        if not mm:
            # Replace marker so we don't loop forever
            out = out[:m.start()] + "/*cfg_test_item*/" + out[m.end():]
            continue
        brace_idx = m.end() + mm.end() - 1
        depth = 0
        i = brace_idx
        while i < len(out):
            ch = out[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    out = out[:m.start()] + "\n" * out[m.start():i + 1].count("\n") + out[i + 1:]
                    removed_blocks += 1
                    break
            i += 1
        else:
            break
    return out, removed_blocks


def extract_fns(source: str, rel_path: str) -> list[dict]:
    """Extract top-level and impl/mod fn bodies with balanced braces."""
    matches = [m for m in TOKEN_RE.finditer(source) if not m.group().startswith(("//", "/*"))]
    fns = []
    i = 0
    n = len(matches)
    while i < n:
        if matches[i].group() == "fn" and i + 1 < n:
            # Check not inside a `use` or closure
            prev = matches[i - 1].group() if i > 0 else ""
            if prev in (".", "::", "use", "type"):
                i += 1
                continue
            # Walk back to capture visibility / qualifiers on the same statement
            start_idx = i
            while start_idx > 0 and matches[start_idx - 1].group() in (
                "pub", "const", "unsafe", "extern", "async", ")", "crate", "super", "in"
            ):
                if matches[start_idx - 1].group() == ")":
                    # Step back across pub(...)
                    k = start_idx - 2
                    while k >= 0 and matches[k].group() != "(":
                        k -= 1
                    if k > 0 and matches[k - 1].group() == "pub":
                        start_idx = k - 1
                        continue
                    break
                start_idx -= 1
            # Walk forward to '{' or ';'
            j = i + 1
            paren_depth = 0
            body_start = None
            while j < n:
                tok = matches[j].group()
                if tok == "(":
                    paren_depth += 1
                elif tok == ")":
                    paren_depth = max(0, paren_depth - 1)
                elif paren_depth == 0 and tok == "{":
                    body_start = j
                    break
                elif paren_depth == 0 and tok == ";":
                    break
                j += 1
            if body_start is None:
                i += 1
                continue
            depth = 1
            k = body_start + 1
            while k < n and depth > 0:
                tok = matches[k].group()
                if tok == "{":
                    depth += 1
                elif tok == "}":
                    depth -= 1
                k += 1
            if depth != 0:
                i += 1
                continue
            start_off = matches[start_idx].start()
            end_off = matches[k - 1].end()
            full_text = source[start_off:end_off]
            header_text = source[start_off:matches[body_start].start()].strip()
            body_text = source[matches[body_start].start():end_off]
            line = source.count("\n", 0, start_off) + 1
            # Collect immediately preceding #[cfg(...)] attributes
            prefix = source[max(0, start_off - 400):start_off]
            cfg_attrs = CFG_ATTR_RE.findall(prefix.split("\n\n")[-1])
            sm = SIG_RE.match(header_text)
            if not sm:
                i = k
                continue
            name = sm.group("name")
            vis = (sm.group("vis") or "private").strip()
            generics = (sm.group("gen") or "").strip()
            params = " ".join((sm.group("params") or "").split())
            ret = " ".join((sm.group("ret") or "()").split())
            fns.append({
                "id": f"{rel_path}:{line}:{name}",
                "file": rel_path,
                "line": line,
                "name": name,
                "visibility": vis,
                "generics": generics,
                "params": params,
                "ret_type": ret,
                "cfg_attrs": cfg_attrs,
                "body_sha256": sha256_text(full_text),
                "header": header_text,
                "body": body_text,
                "full_text": full_text,
            })
            i = k
            continue
        i += 1
    return fns


def classify_fn(fn: dict) -> tuple[str, str, dict | None]:
    """Classify each active fn body and assign an honest blocked reason if unsupported."""
    file_rel = fn["file"]
    body = fn["body"]
    ret = fn["ret_type"]
    params = fn["params"]
    generics = fn["generics"]

    # Detect calls, macros, unsafe, arch hooks
    has_unsafe = "unsafe" in fn["header"] or re.search(r"\bunsafe\s*\{", body) is not None
    has_select_impl = "select_implementation!" in body
    macros = sorted({m.group(1) for m in CALL_RE.finditer(body) if m.group(1)})
    calls = sorted({m.group(2) for m in CALL_RE.finditer(body) if m.group(2) and m.group(2) not in ("if", "while", "for", "match", "return")})

    # Check if this is a top-level delegating wrapper to roundeven_impl or nextafter/nextafterf
    if (
        fn["visibility"] == "pub"
        and not generics
        and ret in FLOAT_WIDTH
        and file_rel.startswith("libm/src/math/")
        and "/generic/" not in file_rel
        and "/arch/" not in file_rel
        and "/support/" not in file_rel
        and not has_unsafe
    ):
        width = FLOAT_WIDTH[ret]
        p_types = [p.split(":", 1)[1].strip() for p in params.split(",") if ":" in p]
        if ROUNDEVEN_DELEGATE_RE.search(body) and p_types == [ret]:
            if width > 64:
                return ("blocked", "float_width_exceeds_u64_f128", {"helper": "roundeven", "float_type": ret, "width": width, "arity": 1})
            return ("lowerable_ieee754_bits", "", {"helper": "roundeven", "float_type": ret, "width": width, "arity": 1})
        if fn["name"] in NEXTAFTER_NAMES and p_types == [ret, ret]:
            return ("lowerable_ieee754_bits", "", {"helper": "nextafter", "float_type": ret, "width": width, "arity": 2})

    # Check if this is a top-level delegating wrapper to super::generic::{supported}
    gm = GENERIC_DELEGATE_RE.search(body)
    if (
        gm
        and fn["visibility"] == "pub"
        and not generics
        and ret in FLOAT_WIDTH
        and file_rel.startswith("libm/src/math/")
        and "/generic/" not in file_rel
        and "/arch/" not in file_rel
        and "/support/" not in file_rel
    ):
        helper = gm.group("helper")
        width = FLOAT_WIDTH[ret]
        # Verify all params match the return float type
        p_types = [p.split(":", 1)[1].strip() for p in params.split(",") if ":" in p]
        if p_types and all(pt == ret for pt in p_types) and not has_unsafe:
            if width > 64:
                return (
                    "blocked",
                    "float_width_exceeds_u64_f128",
                    {"helper": helper, "float_type": ret, "width": width, "arity": len(p_types)},
                )
            return (
                "lowerable_ieee754_bits",
                "",
                {
                    "helper": helper,
                    "float_type": ret,
                    "width": width,
                    "arity": len(p_types),
                    "has_select_implementation": has_select_impl,
                },
            )

    if "/arch/" in file_rel:
        return "blocked", "arch_specific_backend", None
    if "/support/" in file_rel:
        return "blocked", "support_trait_or_infra", None
    if "/generic/" in file_rel:
        if generics:
            return "blocked", "generic_template_source", None
        return "blocked", "generic_helper_requires_float_ops", None
    if has_unsafe:
        return "blocked", "unsafe_rust_construct", None
    if generics:
        return "blocked", "generic_function_signature", None
    if has_select_impl:
        return "blocked", "arch_dispatch_macro_with_transcendental_or_complex_body", None
    if any(k in body for k in ("while ", "for ", "loop ")):
        return "blocked", "imperative_loop_unsupported_in_core_crust", None
    if any(ft in ret or ft in params for ft in ("f16", "f32", "f64", "f128")):
        return "blocked", "native_float_transcendental_or_bit_ops", None
    if macros:
        return "blocked", "macro_invocation_unsupported", None
    return "blocked", "non_scalar_or_unsupported_signature", None


def build_inventory(libm_root: Path) -> dict:
    math_dir = libm_root / "libm" / "src" / "math"
    if not math_dir.is_dir():
        raise FileNotFoundError(f"Expected libm/src/math under {libm_root}")

    rs_files = sorted(math_dir.rglob("*.rs"))
    active_top_mods = parse_active_math_modules(libm_root)
    unreferenced_top_files = []
    records = []
    excluded_test_blocks = 0
    status_counts = Counter()
    reason_counts = Counter()
    file_hashes = {}

    for path in rs_files:
        rel = path.relative_to(libm_root).as_posix()
        rel_math = path.relative_to(math_dir)
        is_unreferenced_top = (
            len(rel_math.parts) == 1
            and path.stem not in ("mod", *active_top_mods)
        )
        if is_unreferenced_top:
            unreferenced_top_files.append(rel)
        raw_bytes = path.read_bytes()
        file_hashes[rel] = hashlib.sha256(raw_bytes).hexdigest()
        src = raw_bytes.decode("utf-8", errors="replace")
        active_src, n_test = strip_test_modules(src)
        excluded_test_blocks += n_test
        for fn in extract_fns(active_src, rel):
            if is_unreferenced_top:
                status, reason, meta = "blocked", "unreferenced_legacy_standalone_file", None
            else:
                status, reason, meta = classify_fn(fn)
            status_counts[status] += 1
            if reason:
                reason_counts[reason] += 1
            calls = sorted({
                m.group(2) for m in CALL_RE.finditer(fn["body"])
                if m.group(2) and m.group(2) not in ("if", "while", "for", "match", "return", "let")
            })
            records.append({
                "id": fn["id"],
                "file": fn["file"],
                "line": fn["line"],
                "name": fn["name"],
                "visibility": fn["visibility"],
                "generics": fn["generics"],
                "params": fn["params"],
                "ret_type": fn["ret_type"],
                "cfg_attrs": fn["cfg_attrs"],
                "body_sha256": fn["body_sha256"],
                "calls": calls[:20],
                "license": LICENSE_SPDX,
                "status": status,
                "blocked_reason": reason,
                "lowering_meta": meta,
            })

    return {
        "schema": "crust-anything/libm-inventory/v1",
        "source_repo": "https://github.com/rust-lang/libm",
        "pinned_commit": PINNED_COMMIT,
        "license": LICENSE_SPDX,
        "files_scanned": len(rs_files),
        "unreferenced_top_level_files": sorted(unreferenced_top_files),
        "excluded_cfg_test_mod_blocks": excluded_test_blocks,
        "total_active_bodies": len(records),
        "status_counts": dict(sorted(status_counts.items())),
        "blocked_reason_counts": dict(sorted(reason_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "records": records,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("libm_root", type=Path)
    ap.add_argument("output_json", type=Path)
    args = ap.parse_args()
    inv = build_inventory(args.libm_root)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(inv, indent=2) + "\n", encoding="utf-8")
    summary = {k: inv[k] for k in (
        "pinned_commit", "files_scanned", "excluded_cfg_test_mod_blocks",
        "total_active_bodies", "status_counts", "blocked_reason_counts",
    )}
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

