"""Prove that a linked ELF computes its Crust modules, for every input.

The engine runs the final bytes symbolically, following calls between functions, and compares every exit
with the modules' source, where a call means the called function's own source. The linker's map of the
program is not trusted, and neither are the objects.

Assumed, not proved: the sBPF semantics here, the loader, the input layout, the facts listed in
``verify.wide_expr``, and that the 128-bit helper returns floor(r1 * r2 / r3), or r1 = 1 when r3 is zero
or the quotient exceeds u64. A call counts as the helper only if the bytes there are exactly the known
helper. Its arithmetic is tested against big integers, not proved.
"""
from __future__ import annotations

import hashlib
import struct

import z3

from compiler import ast_nodes as A
from compiler.link import runtime_code
from compiler.parser import parse_source
from compiler.sbpf_finance_wide import IX, OUT, elf
from verify.wide_expr import ALU, HEADER, JUMPS, MAX, Terms, Unproved, integer, literal

SCHEMA = "crust/linked-proof/v1"
INPUT = "input"


def unused(op):
    """Fields an instruction does not use, as indexes into (registers, offset, immediate). They must be zero."""
    if op == 0x95:
        return 0, 1, 2
    if op in (0x79, 0x71, 0x7b):
        return (2,)
    if op == 0x05:
        return 0, 2
    if op & 7 == 7:
        return (1, 2) if op & 8 else (1,)
    return (2,) if op in JUMPS and op & 8 else ()


class Spec:
    """The checked meaning of the entry function: a value, and the condition that nothing traps."""

    def __init__(self, terms, words, sources, entry):
        self.t, self.ok, self.functions = terms, [], {}
        for source in sources:
            for f in parse_source(source).items:
                if f.name in self.functions:
                    raise Unproved(f"{f.name} is defined twice")
                self.functions[f.name] = f
        self.value = self.call(entry, words[:len(self.functions[entry].params)], ())

    def call(self, name, args, path):
        if name in path:
            raise Unproved(f"{name} calls itself")
        f, path = self.functions[name], (*path, name)
        env = dict(zip((n for n, _ in f.params), args, strict=True))
        for s in f.body.stmts:
            env[s.name] = self.eval(s.expr, env, path)
        return self.eval(f.body.tail, env, path)

    def eval(self, node, env, path):
        t = self.t
        if isinstance(node, A.IntLit):
            return z3.IntVal(node.value)
        if isinstance(node, A.Ident):
            return env[node.name] if node.name in env else z3.IntVal(MAX)
        if isinstance(node, A.Call):
            args = [self.eval(a, env, path) for a in node.args]
            if node.name != "muldiv":
                return self.call(node.name, args, path)
            value = t.helper(*args)
            self.ok += [args[2] > 0, value <= MAX]
            return value
        a, b = self.eval(node.left, env, path), self.eval(node.right, env, path)
        if node.op in "/%":
            self.ok.append(b > 0)
            return t.div(a, b) if node.op == "/" else t.mod(a, b)
        value = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: t.mul(a, b)}[node.op]()
        self.ok += [value >= 0, value <= MAX]
        return value


class State:
    def __init__(self, reg, stack, out, pc, conds, frames):
        self.reg, self.stack, self.out, self.pc, self.conds, self.frames = reg, stack, out, pc, conds, frames

    def fork(self, pc, cond, changes):
        s = State(list(self.reg), dict(self.stack), self.out, pc, [*self.conds, cond], list(self.frames))
        for k, v in changes.items():
            s.reg[k] = v
        return s


def prove(sources, entry, image, timeout_ms=20_000, max_paths=20_000):
    """Prove that ``image`` runs ``entry`` as the module sources define it, or raise Unproved."""
    text = image[HEADER:]
    if not text or len(text) % 8 or image != elf(text):
        raise Unproved("unexpected ELF header or layout")
    code = [struct.unpack_from("<BBhi", text, 8 * k) for k in range(len(text) // 8)]
    helper = runtime_code()
    solver = z3.Solver()
    solver.set("timeout", timeout_ms)
    terms, memory, fresh = Terms(solver), {}, 0

    def field(off, size=8):
        if (off, size) not in memory:
            memory[off, size] = v = z3.Int(f"in{off}_{size}")
            solver.add(v >= 0, v < 1 << 8 * size)
        return memory[off, size]
    words = [field(IX + 8 + 8 * i) for i in range(9)]
    spec = Spec(terms, words, sources, entry)
    valid = z3.And(field(0) == 1, field(10, 1) == 1, field(88) == 48, field(IX) == 80,
                   *[field(48 + j) == field(IX + 88 + j) for j in range(0, 32, 8)], *spec.ok)

    def ask(state, *claims):
        return solver.check(*state.conds, *claims)

    def settle(state, claim, what):
        result = ask(state, claim)
        if result == z3.sat:
            model = solver.model()
            raise Unproved(f"{what}; candidate words "
                           f"{[model.eval(w, model_completion=True).as_long() for w in words[:len(spec.functions[entry].params)]]}")
        if result != z3.unsat:
            raise Unproved(f"undecided: {what}")

    def branch(state, ways):
        live = [state.fork(pc, cond, change) for cond, pc, change in ways if ask(state, cond) != z3.unsat]
        todo.extend(live[1:])
        return live[0] if live else None

    counts = {"accepting": 0, "rejecting": 0}
    first = State([None] * 11, {}, None, 0, [], [])
    first.reg[1], first.reg[10] = INPUT, 0               # r10 holds the depth of the current frame
    todo = [first]
    while todo:
        s = todo.pop()
        for _ in range(4000):
            if s is None:
                break
            if not 0 <= s.pc < len(code):
                raise Unproved("execution left the program")
            op, regs, off, imm = code[s.pc]
            dst, src, cls = regs & 15, regs >> 4, op & 7
            s.pc += 1
            if dst > 10 or src > 10 or any((regs, off, imm)[k] for k in unused(op)):
                raise Unproved(f"malformed instruction at {s.pc - 1}")

            def value(k):
                v = s.reg[k] if k < 10 else None
                if v is None or isinstance(v, str):
                    raise Unproved(f"r{k} is not a known number at {s.pc - 1}")
                return v
            constant = integer(imm & MAX)
            if not op & 8 and src and (op in JUMPS or cls == 7):
                raise Unproved(f"malformed instruction at {s.pc - 1}")
            if op == 0x95:
                if s.frames:
                    s.pc, s.reg[6:10] = s.frames.pop()
                    s.stack = {k: v for k, v in s.stack.items() if k[0] != s.reg[10]}
                    s.reg[10] -= 1
                    continue
                status = literal(z3.simplify(integer(value(0))))
                if status == 0:
                    if s.out is None:
                        raise Unproved("accepts without writing the result")
                    settle(s, z3.Not(z3.And(valid, s.out == spec.value)), "accepted, but the source differs")
                    counts["accepting"] += 1
                elif status == 1:
                    if s.out is not None:
                        raise Unproved("rejects after writing the result")
                    settle(s, valid, "rejected, but the source accepts")
                    counts["rejecting"] += 1
                else:
                    raise Unproved("unexpected exit code")
                if sum(counts.values()) > max_paths:
                    raise Unproved("too many paths")
                break
            if op == 0x85:
                target = s.pc + imm
                if src != 1 or dst or off or not 0 <= target < len(code):
                    raise Unproved("unexpected call")
                if text[8 * target:8 * target + len(helper)] == helper:
                    a, b, d = value(1), value(2), value(3)
                    q, fresh = terms.helper(a, b, d), fresh + 1
                    unknown = z3.Int(f"unspecified{fresh}")
                    solver.add(unknown >= 0, unknown <= MAX)
                    good, gone = z3.And(d > 0, q <= MAX), dict.fromkeys((2, 3, 4, 5))
                    s = branch(s, [(good, s.pc, {**gone, 0: q, 1: z3.IntVal(0)}),
                                   (z3.Not(good), s.pc, {**gone, 0: unknown, 1: z3.IntVal(1)})])
                    continue
                if len(s.frames) >= 62:
                    raise Unproved("calls nest too deeply")
                s.frames.append((s.pc, s.reg[6:10]))
                s.reg[10] += 1
                s.pc = target
            elif op == 0x18:
                if s.pc >= len(code) or dst > 9 or code[s.pc][:3] != (0, 0, 0):
                    raise Unproved("broken wide constant")
                s.reg[dst] = integer((imm & 0xffffffff) | (code[s.pc][3] & 0xffffffff) << 32)
                s.pc += 1
            elif op in (0x79, 0x71):
                size = 8 if op == 0x79 else 1
                if dst > 9:
                    raise Unproved("r10 is written")
                if src == 10 and size == 8 and (s.reg[10], off) in s.stack:
                    s.reg[dst] = s.stack[s.reg[10], off]
                elif src != 10 and isinstance(s.reg[src], str):
                    if off >= IX:
                        settle(s, z3.Not(z3.And(field(0) == 1, field(88) == 48)),
                               "instruction data is read before its position is established")
                    s.reg[dst] = field(off, size)
                else:
                    raise Unproved("load from unmodelled memory")
            elif op == 0x7b:
                if dst == 10 and -4096 <= off < 0 and off % 8 == 0:
                    s.stack[s.reg[10], off] = value(src)
                elif dst != 10 and isinstance(s.reg[dst], str) and off == OUT and s.out is None:
                    s.out = value(src)
                else:
                    raise Unproved("store to unmodelled memory")
            elif op == 0x05:
                s.pc += off
            elif op in JUMPS:
                a, b = value(dst), value(src) if op & 8 else constant
                cond = {"eq": a == b, "ne": a != b, "gt": a > b, "ge": a >= b, "lt": a < b, "le": a <= b}[JUMPS[op]]
                s = branch(s, [(cond, s.pc + off, {}), (z3.Not(cond), s.pc, {})])
            elif cls == 7 and op >> 4 in ALU and dst < 10:
                name = ALU[op >> 4]
                if name == "mov":
                    if op & 8 and src == 10:
                        raise Unproved("the frame pointer is copied")
                    s.reg[dst] = s.reg[src] if op & 8 else constant
                    continue
                a, b = value(dst), value(src) if op & 8 else constant
                if name in ("div", "mod"):
                    settle(s, b == 0, "a division by zero is reachable")
                    s.reg[dst] = (terms.div if name == "div" else terms.mod)(a, b)
                elif name == "mul":
                    n = terms.mul(a, b)
                    s.reg[dst] = n if ask(s, n > MAX) == z3.unsat else terms.low(n)
                else:
                    total = z3.simplify(a + b if name == "add" else a - b)
                    wraps = total > MAX if name == "add" else total < 0
                    s = branch(s, [(z3.Not(wraps), s.pc, {dst: total}), (wraps, s.pc, {
                        dst: z3.simplify(total - MAX - 1 if name == "add" else total + MAX + 1)})])
            else:
                raise Unproved(f"unsupported opcode {op:#x}")
        else:
            raise Unproved("too many steps on one path")
    if not counts["accepting"] or solver.check(valid) != z3.sat:
        raise Unproved("no accepting input")
    return {"schema": SCHEMA, "status": "proved", "entry": entry, "elf_sha256": hashlib.sha256(image).hexdigest(),
            "claim": "no modelled input exists on which these final bytes and the Crust modules disagree",
            "paths": counts, "assumes": ["the sBPF semantics in verify/linked.py", "the loader and the account serialization",
                                         "the 128-bit helper returns the exact quotient or its failure flag"]}
