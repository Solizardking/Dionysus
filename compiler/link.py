"""Compile Crust modules one at a time, and link them into one sBPF v3 program.

An object holds each function's code with its calls left open. The linker closes them: it drops
functions nothing calls, keeps one copy of functions whose code is the same, puts the rest in a fixed
order, and writes the ELF. The same objects always give the same bytes.

A linked program reads up to five u64 arguments from its instruction and writes one u64 to its account,
with the account and instruction layout of ``sbpf-wide-expr``. A module is u64 functions made of
``let``, calls, ``muldiv`` and the checked operators ``+ - * / %``. Anything else is refused.

Between functions: arguments in r1 to r5, the result in r0, and r1 = 1 on return if it trapped. The VM
restores r6 to r9 after a call.
"""
import hashlib
import json
import struct
from dataclasses import dataclass

from . import ast_nodes as A
from .errors import CompileError
from .parser import parse_source
from .sbpf_finance_amm import CallAsm
from .sbpf_finance_wide import (ADD, ADDI, DIV, EXIT, IX, JA, JEQI, JGT, JLTI, JNEI, LDX, MOD, MOV, MOVI, MUL,
                                OUT, STX, SUB, elf, emit_muldiv, prelude)
from .typecheck import check_module

OBJECT, RECEIPT = "crust/object/v1", "crust/link-receipt/v1"
START, RUNTIME = "crust.start", "crust.muldiv"       # a dot keeps these apart from source names
CALL, LDDW, MULI, DIVI, MODI = 0x85, 0x18, 0x27, 0x37, 0x97
U64, IMM, SLOTS, MAX_ARGS, MAX_DEPTH = (1 << 64) - 1, (1 << 31) - 1, 500, 5, 60
# What an object's code may contain. Loads and stores only reach the function's own frame.
PLAIN = {ADD, ADDI, SUB, MUL, MULI, DIV, DIVI, MOD, MODI, MOV, MOVI}
JUMPS = {JA, JEQI, JNEI, JGT, JLTI}


class LinkError(Exception):
    """The modules do not fit together, or an object is not one this compiler could have made."""


def _pack(rows):
    return b"".join(struct.pack("<BBhi", c, d | s << 4, o, i) for c, d, s, o, i in rows)


def _rows(code):
    return [(c, r & 15, r >> 4, o, i) for c, r, o, i in struct.iter_unpack("<BBhi", code)]


class _Asm(CallAsm):
    """Local jumps are closed here. Calls stay open, for the linker."""

    def open_code(self):
        rows = list(self.rows)
        for k, name in self.jumps:
            c, d, s, _, i = rows[k]
            rows[k] = (c, d, s, self.labels[name] - k - 1, i)
        return _pack(rows)


def _calls(node):
    if isinstance(node, A.Call):
        return True
    return isinstance(node, A.BinOp) and (_calls(node.left) or _calls(node.right))


def _function(fn, arity):
    """One function's open code and its calls, as (instruction, symbol, number of arguments)."""
    if fn.ret_type != "u64" or len(fn.params) > MAX_ARGS or any(t != "u64" for _, t in fn.params):
        raise CompileError(f"{fn.name}: a linked function takes up to {MAX_ARGS} u64 values and returns one", fn.line, fn.col)
    if fn.body.tail is None or any(not isinstance(s, A.Let) for s in fn.body.stmts):
        raise CompileError(f"{fn.name}: expected lets, then a final value", fn.line, fn.col)
    asm, env, calls, used = _Asm(), {}, [], 0
    leaf = not any(map(_calls, [s.expr for s in fn.body.stmts] + [fn.body.tail]))

    def store(reg):
        nonlocal used
        used += 1
        if used > SLOTS:
            raise CompileError(f"{fn.name} needs too much stack", fn.line, fn.col)
        asm.op(STX, 10, reg, -8 * used)
        return -8 * used

    def const(dst, value):
        if value <= IMM:
            asm.op(MOVI, dst, i=value)
        elif value == U64:
            asm.op(MOVI, dst, i=-1)
        else:
            low, high = struct.unpack("<ii", struct.pack("<Q", value))
            asm.op(LDDW, dst, i=low)
            asm.op(0, i=high)

    def plain(node):
        return isinstance(node, (A.IntLit, A.Ident))

    def load(node, dst):
        if isinstance(node, A.IntLit):
            const(dst, node.value)
        elif node.name not in env:
            const(dst, U64)                              # U64_MAX, the only other name that type-checks
        else:
            kind, at = env[node.name]
            asm.op(MOV, dst, at) if kind == "reg" else asm.op(LDX, dst, 10, at)

    def expr(node, dst):
        if plain(node):
            load(node, dst)
        elif isinstance(node, A.Call):
            name, args = RUNTIME if node.name == "muldiv" else node.name, node.args
            if name not in arity:
                raise CompileError(f"linked modules cannot use {node.name}", node.line, node.col)
            held = {}
            for k, arg in enumerate(args):
                if not plain(arg):
                    expr(arg, dst)
                    held[k] = store(dst)
            for k, arg in enumerate(args):
                asm.op(LDX, k + 1, 10, held[k]) if k in held else load(arg, k + 1)
            calls.append((len(asm.rows), name, len(args)))
            asm.op(CALL, 0, 1, 0, 0)
            asm.jmp(JNEI, 1, 0, "fail", 0)
            asm.op(MOV, dst, 0)
        elif isinstance(node, A.BinOp) and node.op in ("+", "-", "*", "/", "%"):
            left, right = node.left, node.right
            if node.op in "+*" and isinstance(left, A.IntLit):
                left, right = right, left
            expr(left, dst)
            if isinstance(right, A.IntLit) and 0 < right.value <= IMM:
                with_literal(node.op, dst, right.value)
                return
            if dst == 9:
                raise CompileError("this expression is nested too deeply; use a let", node.line, node.col)
            expr(right, dst + 1)
            checked(node.op, dst, dst + 1)
        else:
            raise CompileError("linked modules support u64 values, lets, calls, muldiv and + - * / %", node.line, node.col)

    def with_literal(op, d, value):
        if op == "+":
            asm.op(ADDI, d, i=value)
            asm.jmp(JLTI, d, 0, "fail", value)
        elif op == "-":
            asm.jmp(JLTI, d, 0, "fail", value)
            asm.op(ADDI, d, i=-value)
        elif op == "*":
            const(0, U64 // value)
            asm.jmp(JGT, d, 0, "fail")
            asm.op(MULI, d, i=value)
        else:
            asm.op(DIVI if op == "/" else MODI, d, i=value)

    def checked(op, d, t):
        if op == "+":
            asm.op(ADD, d, t)
            asm.jmp(JGT, t, d, "fail")
        elif op == "-":
            asm.jmp(JGT, t, d, "fail")
            asm.op(SUB, d, t)
        elif op == "*":
            zero = asm.fresh("zero")
            asm.jmp(JEQI, d, 0, zero, 0)
            asm.op(MOVI, 0, i=-1)
            asm.op(DIV, 0, d)
            asm.jmp(JGT, t, 0, "fail")
            asm.label(zero)
            asm.op(MUL, d, t)
        else:
            asm.jmp(JEQI, t, 0, "fail", 0)
            asm.op(DIV if op == "/" else MOD, d, t)

    for k, (name, _) in enumerate(fn.params, 1):
        env[name] = ("reg", k) if leaf else ("slot", store(k))
    for s in fn.body.stmts:
        expr(s.expr, 6)
        env[s.name] = ("slot", store(6))
    expr(fn.body.tail, 6)
    asm.op(MOV, 0, 6)
    asm.op(MOVI, 1, i=0)
    asm.op(EXIT)
    if any(name == "fail" for _, name in asm.jumps):
        asm.label("fail")
        asm.op(MOVI, 1, i=1)
        asm.op(EXIT)
    try:
        return asm.open_code(), calls
    except struct.error:
        raise CompileError(f"{fn.name} is too large", fn.line, fn.col) from None


def runtime_code():
    """r0 = floor(r1 * r2 / r3), or r1 = 1 if r3 is zero or the quotient does not fit."""
    asm = _Asm()
    for to, frm in ((6, 1), (7, 2), (8, 3)):
        asm.op(MOV, to, frm)
    asm.jmp(JEQI, 8, 0, "fail", 0)
    asm.jmp(JEQI, 7, 0, "small", 0)
    asm.op(MOVI, 0, i=-1)
    asm.op(DIV, 0, 7)
    asm.jmp(JGT, 6, 0, "wide")
    asm.label("small")
    asm.op(MUL, 6, 7)
    asm.op(DIV, 6, 8)
    asm.label("done")
    asm.op(MOV, 0, 6)
    asm.op(MOVI, 1, i=0)
    asm.op(EXIT)
    asm.label("wide")
    emit_muldiv(asm, "fail", short=True, nonzero=True)
    asm.jmp(JA, 0, 0, "done")
    asm.label("fail")
    asm.op(MOVI, 1, i=1)
    asm.op(EXIT)
    return asm.open_code()


def signatures(source):
    """Each function a module defines, with its number of arguments."""
    return {f.name: len(f.params) for f in parse_source(source).items if isinstance(f, A.FnDecl)}


def compile_object(source, module, imports=None):
    """Compile one module. ``imports`` gives the arity of functions that other modules define."""
    tree, imports = parse_source(source), dict(imports or {})
    if not tree.items or not all(isinstance(f, A.FnDecl) for f in tree.items):
        raise CompileError("a linked module holds functions only", 1, 1)
    own = {f.name: len(f.params) for f in tree.items}
    outside = {n: k for n, k in imports.items() if n not in own}
    stubs = [A.FnDecl(name=n, params=[(f"a{j}", "u64") for j in range(k)], ret_type="u64", line=1, col=1,
                      body=A.Block(tail=A.IntLit(value=0, line=1, col=1), line=1, col=1)) for n, k in outside.items()]
    check_module(A.Module(items=tree.items + stubs, line=1, col=1))
    functions = []
    for f in tree.items:
        code, calls = _function(f, {**outside, **own, RUNTIME: 3})
        functions.append({"name": f.name, "params": len(f.params), "code": code.hex(), "calls": [list(c) for c in calls]})
    return {"schema": OBJECT, "module": module, "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "functions": functions}


def object_sha256(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def compile_modules(modules):
    """Compile ``[(name, source), ...]`` separately, each seeing only the others' signatures."""
    seen = {}
    for _, source in modules:
        for name, count in signatures(source).items():
            seen.setdefault(name, count)
    return [compile_object(source, name, seen) for name, source in modules]


def _check_function(where, f):
    """Refuse code that could leave its function, reach memory outside its frame, or call the runtime directly."""
    try:
        name, params, code, calls = f["name"], f["params"], bytes.fromhex(f["code"]), [tuple(c) for c in f["calls"]]
        sites = {at: (symbol, count) for at, symbol, count in calls}
    except (KeyError, TypeError, ValueError):
        raise LinkError(f"{where}: malformed function") from None
    where = f"{where}: {name}"
    if not isinstance(name, str) or not name.isidentifier() or type(params) is not int or not 0 <= params <= MAX_ARGS \
            or not code or len(code) % 8 or len(sites) != len(calls):
        raise LinkError(f"{where} is malformed")
    rows, wide = _rows(code), set()
    for k, (op, d, s, off, imm) in enumerate(rows):
        if k in wide:
            if (op, d, s, off) != (0, 0, 0, 0):
                raise LinkError(f"{where} has a broken wide constant")
        elif op == LDDW:
            wide.add(k + 1)
    seen = set()
    for k, (op, d, s, off, imm) in enumerate(rows):
        if k in wide:
            continue
        ok = op == EXIT or op == LDDW and d < 10 and k + 1 < len(rows)
        if op in PLAIN:
            ok = d < 10 and s < 10 and (op not in (DIVI, MODI) or imm != 0)
        elif op in (LDX, STX):
            frame, reg = (s, d) if op == LDX else (d, s)
            ok = frame == 10 and reg < 10 and -8 * SLOTS <= off <= -8 and off % 8 == 0
        elif op in JUMPS:
            ok = d < 10 and s < 10 and 0 <= k + 1 + off < len(rows) and k + 1 + off not in wide
        elif op == CALL:
            ok = (d, s, off, imm) == (0, 1, 0, 0) and k in sites
            seen.add(k)
        if not ok:
            raise LinkError(f"{where} has an instruction the linker does not allow, at {k}")
    if seen != set(sites) or rows[-1][0] not in (EXIT, JA) or len(rows) - 1 in wide:
        raise LinkError(f"{where} is malformed")
    return name, params, code, calls


@dataclass(frozen=True)
class Linked:
    elf: bytes
    entry: str
    params: int
    layout: list     # [{symbol, offset, bytes, sha256, merged}], in program order
    dropped: list


def _start(entry, params):
    asm = _Asm()
    prelude(asm, "reject")
    asm.op(MOV, 6, 1)
    for k in range(params):
        asm.op(LDX, k + 1, 6, IX + 8 + 8 * k)
    at = len(asm.rows)
    asm.op(CALL, 0, 1, 0, 0)
    asm.jmp(JNEI, 1, 0, "reject", 0)
    asm.op(STX, 6, 0, OUT)
    asm.op(MOVI, 0, i=0)
    asm.op(EXIT)
    asm.label("reject")
    asm.op(MOVI, 0, i=1)
    asm.op(EXIT)
    return asm.open_code(), [(at, entry, params)]


def link(objects, entry):
    """Link objects into one program that runs ``entry``."""
    table = {RUNTIME: (3, runtime_code(), [], "the Crust runtime")}
    for obj in objects:
        if not isinstance(obj, dict) or obj.get("schema") != OBJECT or not isinstance(obj.get("functions"), list):
            raise LinkError("not a Crust object")
        where = str(obj.get("module"))
        for f in obj["functions"]:
            name, params, code, calls = _check_function(where, f)
            if name in table:
                raise LinkError(f"{name} is defined in both {table[name][3]} and {where}")
            table[name] = (params, code, calls, where)
    if entry not in table or entry == RUNTIME:
        raise LinkError(f"no module defines {entry}")

    order, state, depth = [], {}, {}

    def visit(name, needed_by, count, path):
        if name not in table:
            raise LinkError(f"{needed_by} calls {name}, which no module defines")
        if table[name][0] != count:
            raise LinkError(f"{needed_by} calls {name} with {count} arguments, but it takes {table[name][0]}")
        if state.get(name) == "open":
            raise LinkError("functions may not call themselves: " + " -> ".join([*path[path.index(name):], name]))
        if name in state:
            return
        state[name] = "open"
        order.append(name)
        if len(path) >= MAX_DEPTH:
            raise LinkError(f"calls nest more than {MAX_DEPTH} deep")
        for _, symbol, args in table[name][2]:
            visit(symbol, name, args, [*path, name])
        state[name] = "done"
        depth[name] = 1 + max((depth[c[1]] for c in table[name][2]), default=0)
        if depth[name] > MAX_DEPTH:
            raise LinkError(f"calls nest more than {MAX_DEPTH} deep")
    visit(entry, "the program", table[entry][0], [])

    # Shortest call depth first: by then every callee already has its one copy.
    kept, same = {}, {}
    for name in sorted(order, key=lambda n: (depth[n], order.index(n))):
        params, code, calls, _ = table[name]
        same[name] = kept.setdefault((params, code, tuple((at, same[c]) for at, c, _ in calls)), name)
    first = {}
    for name in order:                                   # name each copy after the first function to need it
        first.setdefault(same[name], name)
    final = {name: first[same[name]] for name in order}

    start, open_calls = _start(entry, table[entry][0])
    parts = [(START, start, open_calls)] + [(n, table[n][1], table[n][2]) for n in order if final[n] == n]
    offsets, at = {}, 0
    for name, code, _ in parts:
        offsets[name] = at
        at += len(code)
    text, layout = b"", []
    for name, code, calls in parts:
        rows = _rows(code)
        for k, symbol, _ in calls:
            rows[k] = (CALL, 0, 1, 0, offsets[final[symbol]] // 8 - (offsets[name] // 8 + k + 1))
        closed = _pack(rows)
        text += closed
        layout.append({"symbol": name, "offset": offsets[name], "bytes": len(closed),
                       "sha256": hashlib.sha256(closed).hexdigest(),
                       "merged": [n for n in order if n != name and final[n] == name]})
    dropped = sorted(n for n in table if n not in state and n != RUNTIME)
    return Linked(elf(text), entry, table[entry][0], layout, dropped)


def build_receipt(modules, objects, linked, proof=None):
    """Tie the final ELF to its sources, its objects and, if there is one, its proof. No times or paths."""
    return {"schema": RECEIPT, "entry": linked.entry, "elf_sha256": hashlib.sha256(linked.elf).hexdigest(),
            "elf_bytes": len(linked.elf),
            "modules": [{"module": name, "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                         "object_sha256": object_sha256(obj)} for (name, source), obj in zip(modules, objects, strict=True)],
            "layout": linked.layout, "dropped": linked.dropped, "proof": proof}
