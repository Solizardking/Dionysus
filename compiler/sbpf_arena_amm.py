"""Source-driven AMM Arena kernels with the frozen upstream ABI adapter.

Lowers native/examples/arena_amm.crust to an sBPF v3 ELF that follows the
published benchmark specification of RattleSolana/rattlec's examples/amm.rt
(pinned at 35110d3c13d1686f3be198c75ee42656a5c41c5f, Apache-2.0) exactly:

* one writable pool account owned by the program, 24 bytes of data
  (initialized flag, reserve x, reserve y), instruction data of three
  little-endian u64s (tag, a, b);
* entrypoint check order: account count / writability, then instruction
  length, then ownership, then pool length, returning error codes 1-8;
* the instruction-data address is found with the spec's own formula,
  align8(input + 96 + data_len + 10240) + 8, so pools with more than
  24 bytes of data parse correctly;
* logging contract: one sol_log_ message plus one sol_log_64_ numbers
  line for init, successful swaps and slippage rejections;
* mul_div faults (divisor zero, quotient above u64) log the spec's
  message and abort, as the spec's helper does. Checked-arithmetic
  overflow elsewhere routes to the same abort block; the frozen corpus
  reaches neither path.

The kernels are Crust source; this adapter owns only the entrypoint
shape, the syscalls and the stores, like compiler/sbpf_draft_amm.py.
"""
import struct

from . import ast_nodes as A
from .errors import CompileError
from .parser import parse_source
from .typecheck import check_module
from .sbpf_draft_amm import Expressions, _drop_unread_spills
from .sbpf_finance_wide import (LDX, LDXB, STX, ADD, ADDI, ANDI, MOV, MOVI,
                                JA, JEQI, JNEI, JNE, EXIT)
from .sbpf_finance_amm import CallAsm, JLT

CALL_IMM = 0x85
SOL_LOG = 0x207559BD     # murmur3-32("sol_log_"), Anza's registered id.
SOL_LOG_64 = 0x5C2A3178  # murmur3-32("sol_log_64_"), same registry.
ABORT = 0xB6FC1A11       # murmur3-32("abort"), same registry.

# Input-buffer layout (the aligned Solana entrypoint serialization).
NUM_ACCOUNTS = 0
IS_WRITABLE = 10         # low byte of the u64 at input+8
OWNER = 48
DATA_LEN = 88
DATA = 96
FLAG, X_OFF, Y_OFF = DATA, DATA + 8, DATA + 16
GROWTH_ROOM = 10240

# Staging slots for the instruction words and the swap quote. The kernel
# expression engine spills from -32 downward and refuses past -512; these
# sit below its range and _image asserts nothing else reaches them.
TAG_S, A_S, B_S, Q_S = -1024, -1032, -1040, -1048
STAGING = {TAG_S, A_S, B_S, Q_S}

MESSAGES = (
    ("init", b"pool initialized: reserve x, reserve y"),
    ("swap", b"swap: in, out, reserve in, reserve out"),
    ("slippage", b"slippage: would receive"),
    ("muldiv", b"mul_div: result does not fit 64 bits"),
)


def _rodata():
    """Concatenate the log messages, each starting on an 8-byte boundary."""
    blob, offsets = bytearray(), {}
    for name, text in MESSAGES:
        offsets[name] = (len(blob), len(text))
        blob += text
        blob += b"\0" * (-len(blob) % 8)
    return bytes(blob), offsets


RODATA, MSG = _rodata()


def _syscall(asm, ident):
    """Emit a syscall call; the id is an unsigned 32-bit hash packed as i32."""
    asm.op(CALL_IMM, 0, 0, 0, ident - (1 << 32) if ident >= (1 << 31) else ident)


def _log_msg(asm, name):
    offset, length = MSG[name]
    asm.op(MOVI, 1, i=offset)
    asm.op(MOVI, 2, i=length)
    _syscall(asm, SOL_LOG)


def _log_64(asm):
    """Emit sol_log_64_; the caller has already placed values in r1-r5."""
    _syscall(asm, SOL_LOG_64)


def _image(functions):
    asm = CallAsm()
    op, jmp = asm.op, asm.jmp

    # Entrypoint checks, in the spec's order. Error codes: 8 BAD_INPUT,
    # 2 NOT_OWNED. The data-length value is read early only to locate the
    # instruction data; its own < 24 check runs after ownership, as specced.
    op(LDX, 2, 1, NUM_ACCOUNTS)
    jmp(JNEI, 2, 0, "err8", 1)                       # accounts != 1
    op(LDXB, 2, 1, IS_WRITABLE)
    jmp(JNEI, 2, 0, "err8", 1)                       # pool not writable
    op(LDX, 9, 1, DATA_LEN)                          # r9 = pool data length
    op(MOV, 3, 1)
    op(ADDI, 3, i=DATA)
    op(ADD, 3, 9)
    op(ADDI, 3, i=GROWTH_ROOM)
    op(ADDI, 3, i=7)
    op(ANDI, 3, i=-8)                                # r3 = &ix length
    op(ADDI, 3, i=8)
    op(LDX, 4, 3, 0)
    jmp(JNEI, 4, 0, "err8", 24)                      # ix length != 24
    for j in range(0, 32, 8):                        # owner != program id
        op(LDX, 2, 1, OWNER + j)
        op(LDX, 4, 3, 32 + j)
        jmp(JNE, 2, 4, "err2")
    op(MOVI, 2, i=24)
    jmp(JLT, 9, 2, "err8")                           # pool data < 24 bytes

    # Stage the instruction words; their address varies with data length.
    op(LDX, 2, 3, 8)
    op(STX, 10, 2, TAG_S)
    op(LDX, 2, 3, 16)
    op(STX, 10, 2, A_S)
    op(LDX, 2, 3, 24)
    op(STX, 10, 2, B_S)

    op(LDX, 2, 10, TAG_S)
    jmp(JEQI, 2, 0, "init", 0)
    dispatch = Expressions(asm, functions)
    dispatch.guard("uninit_error", [(1, FLAG)])      # tag != 0, no pool -> 4
    op(LDX, 2, 10, TAG_S)
    jmp(JEQI, 2, 0, "swap_xy", 1)
    jmp(JEQI, 2, 0, "swap_yx", 2)
    jmp(JA, 0, 0, "err1")                            # unknown instruction

    # ---- init -------------------------------------------------------------
    asm.label("init")
    init = Expressions(asm, functions)
    init.guard("init_error", [(1, FLAG), (10, A_S), (10, B_S)])
    for name, off in (("init_flag", FLAG), ("init_x", X_OFF), ("init_y", Y_OFF)):
        init.call(name, [A.Ident(name="a0"), A.Ident(name="a1")],
                  {"a0": (10, A_S), "a1": (10, B_S)})
        op(STX, 1, 0, off)
        init.forget(0)
    op(LDX, 6, 10, A_S)
    op(LDX, 7, 10, B_S)
    _log_msg(asm, "init")
    op(MOV, 1, 6)
    op(MOV, 2, 7)
    op(MOVI, 3, i=0)
    op(MOVI, 4, i=0)
    op(MOVI, 5, i=0)
    _log_64(asm)
    op(MOVI, 0, i=0)
    op(EXIT)

    # ---- swaps ------------------------------------------------------------
    for label, rin, rout in (("swap_xy", X_OFF, Y_OFF), ("swap_yx", Y_OFF, X_OFF)):
        asm.label(label)
        swap = Expressions(asm, functions)
        swap.guard("zero_error", [(10, A_S)])
        swap.call("quote", [A.Ident(name="a0"), A.Ident(name="a1"), A.Ident(name="a2")],
                  {"a0": (1, rin), "a1": (1, rout), "a2": (10, A_S)})
        quoted = swap.keep(9, "quote_error", "next_in", "next_out")
        swap.forget()
        if quoted[0] == "reg":
            op(STX, 10, quoted[1], Q_S)
        else:
            op(LDX, 6, *quoted)
            op(STX, 10, 6, Q_S)
        swap.guard("quote_error", [quoted, (1, rout)])
        swap.forget()
        op(LDX, 6, 10, Q_S)                          # out
        op(LDX, 7, 10, B_S)                          # min_out
        jmp(JLT, 6, 7, "slippage")
        swap.call("next_in", [A.Ident(name="a0"), A.Ident(name="a1")],
                  {"a0": (1, rin), "a1": (10, A_S)})
        new_in = swap.keep(8, "next_out")
        swap.forget()
        swap.call("next_out", [A.Ident(name="a0"), A.Ident(name="a1")],
                  {"a0": (1, rout), "a1": (10, Q_S)})
        if new_in[0] != "reg":
            op(LDX, 8, *new_in)
        op(STX, 1, 8, rin)
        op(STX, 1, 0, rout)
        op(LDX, 6, 10, A_S)                          # amount in
        op(LDX, 7, 10, Q_S)                          # amount out
        op(LDX, 8, 1, rin)                           # new reserve in
        op(LDX, 9, 1, rout)                          # new reserve out
        _log_msg(asm, "swap")
        op(MOV, 1, 6)
        op(MOV, 2, 7)
        op(MOV, 3, 8)
        op(MOV, 4, 9)
        op(MOVI, 5, i=0)
        _log_64(asm)
        op(MOVI, 0, i=0)
        op(EXIT)

    # ---- shared tails -------------------------------------------------------
    asm.label("slippage")                            # r6 = out, r7 = min_out
    _log_msg(asm, "slippage")
    op(MOV, 1, 6)
    op(MOV, 2, 7)
    op(MOVI, 3, i=0)
    op(MOVI, 4, i=0)
    op(MOVI, 5, i=0)
    _log_64(asm)
    op(MOVI, 0, i=5)
    jmp(JA, 0, 0, "ret")

    asm.label("err1")
    op(MOVI, 0, i=1)
    jmp(JA, 0, 0, "ret")
    asm.label("err2")
    op(MOVI, 0, i=2)
    jmp(JA, 0, 0, "ret")
    asm.label("err8")
    op(MOVI, 0, i=8)
    jmp(JA, 0, 0, "ret")

    # Kernel arithmetic faults land here (mul_div divisor/overflow and any
    # checked overflow): the spec logs its message and aborts.
    asm.label("arithmetic_error")
    _log_msg(asm, "muldiv")
    _syscall(asm, ABORT)
    op(EXIT)                                         # unreachable

    asm.label("ret")
    op(EXIT)

    for code, dst, src, off, _imm in asm.rows:
        if off in STAGING:
            continue
        if (code == LDX and src == 10 and off < -512) or \
           (code == STX and dst == 10 and off < -512):
            raise CompileError("kernel expression reached the adapter's staging slots")
    _drop_unread_spills(asm)
    return _elf(asm.code())


def _elf(code):
    """Two load segments: read-only data at address 0 (the sBPF v3 loader
    maps it there, as in compiler/sbpf_hello.py) and text at 1 << 32."""
    base = 1 << 32
    head = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 247, 1,
                       base, 64, 0, 3, 64, 56, 2, 0, 0, 0)
    data = struct.pack("<IIQQQQQQ", 1, 4, 176, 0, 0, len(RODATA), len(RODATA), 8)
    text = struct.pack("<IIQQQQQQ", 1, 1, 176 + len(RODATA), base, base,
                       len(code), len(code), 8)
    return head + data + text + RODATA + code


def compile_arena_amm(source):
    """Lower the Arena AMM Crust kernels into the frozen-spec sBPF image."""
    module = parse_source(source)
    check_module(module)
    functions = {it.name: it for it in module.items if isinstance(it, A.FnDecl)}
    signatures = {"init_error": 3, "init_flag": 2, "init_x": 2, "init_y": 2,
                  "uninit_error": 1, "zero_error": 1, "net_in": 1, "quote": 3,
                  "quote_error": 2, "next_in": 2, "next_out": 2}
    for name, arity in signatures.items():
        fn = functions.get(name)
        if fn is None or [t for _, t in fn.params] != ["u64"] * arity or fn.ret_type != "u64":
            raise CompileError(f"arena AMM expects {name} with {arity} u64 inputs and u64 result")
    return _image(functions)
