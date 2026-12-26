#!/usr/bin/env python3
"""Independent integer oracle for the AMM Arena frozen specification.

Written directly from the published spec (RattleSolana/rattlec
examples/amm.rt @ 35110d3c13d1686f3be198c75ee42656a5c41c5f, Apache-2.0):
a 24-byte pool (initialized flag, reserve x, reserve y), instructions of
three little-endian u64s (tag, a, b), error codes 1-8, a 0.3% fee taken
as (a // 1000) * 3 + ((a % 1000) * 3) // 1000, and u128 mul_div pricing
with an abort contract. Pure Python integers; no Solana, no VM. The
replay gates the compiled candidate against this oracle on every call:
success/failure, the error code, the sol_log_64 numbers and the full
post-state must all agree.

The oracle models the program logic for a well-formed account (one
writable, program-owned pool with at least 24 data bytes and a 24-byte
instruction). Harness-shape rejections (codes 8 and 2) are exercised by
fixtures in replay.py with explicit expectations from the spec's check
order.
"""

MASK64 = (1 << 64) - 1

UNKNOWN_INSTRUCTION = 1
NOT_OWNED = 2
ALREADY_INITIALIZED = 3
NOT_INITIALIZED = 4
SLIPPAGE = 5
ZERO_AMOUNT = 6
NO_LIQUIDITY = 7
BAD_INPUT = 8


class Abort(Exception):
    """The spec's mul_div / checked-arithmetic abort: the call dies with
    no error code and no state change."""


def _checked_add(x, y):
    if x + y > MASK64:
        raise Abort(f"checked add overflow: {x} + {y}")
    return x + y


def mul_div(a, b, c):
    """floor(a * b / c) in 128 bits; aborts as the spec's helper does."""
    if c == 0:
        raise Abort("mul_div: divisor is zero")
    q = (a * b) // c
    if q > MASK64:
        raise Abort("mul_div: result does not fit 64 bits")
    return q


def amount_out(amount_in, reserve_in, reserve_out):
    fee = (amount_in // 1000) * 3 + ((amount_in % 1000) * 3) // 1000
    in_after_fee = amount_in - fee
    return mul_div(reserve_out, in_after_fee,
                   _checked_add(reserve_in, in_after_fee))


def process(state, tag, a, b):
    """One call against pool ``state`` = (flag, x, y).

    Returns (code, new_state, numbers) where ``numbers`` is the
    sol_log_64 tuple the call emits, or None. Raises Abort for the
    spec's abort paths (state unchanged)."""
    flag, x, y = state
    if tag == 0:
        if flag != 0:
            return ALREADY_INITIALIZED, state, None
        if a == 0 or b == 0:
            return ZERO_AMOUNT, state, None
        return 0, (1, a, b), (a, b, 0, 0, 0)
    if flag == 0:
        return NOT_INITIALIZED, state, None
    if tag == 1:
        rin, rout, swap_xy = x, y, True
    elif tag == 2:
        rin, rout, swap_xy = y, x, False
    else:
        return UNKNOWN_INSTRUCTION, state, None
    if a == 0:
        return ZERO_AMOUNT, state, None
    out = amount_out(a, rin, rout)
    if out == 0 or out >= rout:
        return NO_LIQUIDITY, state, None
    if out < b:
        return SLIPPAGE, state, (out, b, 0, 0, 0)
    new_in = _checked_add(rin, a)
    new_out = rout - out
    new_state = (flag, new_in, new_out) if swap_xy else (flag, new_out, new_in)
    return 0, new_state, (a, out, new_in, new_out, 0)


def xorshift64(seed):
    """The corpus PRNG: classic xorshift64 (shifts 13/7/17), one u64
    per draw, advanced before each use as in the upstream runner."""
    s = seed & MASK64
    while True:
        s ^= (s << 13) & MASK64
        s ^= s >> 7
        s ^= (s << 17) & MASK64
        s &= MASK64
        yield s


def corpus():
    """The frozen 105-call AMM corpus, in order, with expected outcomes.

    Returns a list of dicts: name, tag, a, b, and the oracle's expected
    (code, state, numbers) after the call, tracked sequentially from an
    empty pool exactly as the upstream runner drives its pool."""
    calls = [
        ("swap before init", 1, 10, 0),
        ("init", 0, 1_000_000_000_000, 5_000_000_000_000),
        ("init twice", 0, 1, 1),
        ("zero swap", 1, 0, 0),
        ("slippage", 1, 1_000_000, MASK64),
    ]
    state = (0, 0, 0)
    expected = []
    for name, tag, a, b in calls:
        code, state, numbers = process(state, tag, a, b)
        expected.append({"name": name, "tag": tag, "a": a, "b": b,
                         "code": code, "state": state, "numbers": numbers})
    gen = xorshift64(42)
    for i in range(100):
        s = next(gen)
        tag = 1 + (i % 2)
        rin = state[1] if tag == 1 else state[2]
        a = 1 + s % (rin // 10)
        code, state, numbers = process(state, tag, a, 0)
        expected.append({"name": f"swap {i}", "tag": tag, "a": a, "b": 0,
                         "code": code, "state": state, "numbers": numbers})
    return expected


if __name__ == "__main__":
    calls = corpus()
    codes = [c["code"] for c in calls]
    assert codes[:5] == [NOT_INITIALIZED, 0, ALREADY_INITIALIZED,
                         ZERO_AMOUNT, SLIPPAGE], codes[:5]
    assert all(c == 0 for c in codes[5:]), "every corpus swap must succeed"
    # The fee identity the compiler relies on, checked against the
    # spec's decomposition on boundary and pseudo-random inputs.
    probes = [0, 1, 999, 1000, 1001, 2**64 - 1, 2**64 - 616]
    gen = xorshift64(7)
    probes += [next(gen) for _ in range(1000)]
    for v in probes:
        spec_fee = (v // 1000) * 3 + ((v % 1000) * 3) // 1000
        assert spec_fee == (v * 3) // 1000, v
    print(f"oracle self-check OK: {len(calls)} corpus calls, "
          f"first codes {codes[:5]}, 100 swaps all succeed")
