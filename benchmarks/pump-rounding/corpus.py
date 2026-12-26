# SPDX-License-Identifier: Apache-2.0
"""Fictional snapshots and a rational reference. No Crust or SDK imports."""
from fractions import Fraction
from itertools import product
from math import ceil, floor
from random import Random
from typing import NamedTuple

MAX = (1 << 64) - 1
BPS = 10_000


class Case(NamedTuple):
    side: int  # 0 budget buy, 1 target buy, 2 sell
    t: int     # virtual tokens
    q: int     # virtual quote
    r: int     # remaining tokens
    x: int     # request in quote units (0) or token units (1, 2)
    p: int     # protocol bps
    c: int     # effective creator bps


def cases():
    # In each direction, hit an exact quotient at a = 4k. Invert
    # the budget floor to get the first x that reaches this a.
    for k, p, c in [(1, 0, 0), (25, 75, 25), (2500, 1, 1), (2**55 + 3, 9, 91)]:
        budget = 1 + ceil(Fraction(4 * k * (BPS + p + c), BPS))
        for side, pivot in enumerate((budget, 4 * k, 4 * k)):
            # When the net input repeats at +1, include the first step past it.
            offsets = (-1, 0, 1, 2) if side == 0 and k in (25, 2500) else (-1, 0, 1)
            for delta in offsets:
                yield f"k{k}/{side}/{delta:+}", Case(
                    side, 12*k, 8*k, 8*k, pivot+delta, p, c)

    for side in range(3):
        for x in (0, 1, 2):
            yield f"dust/{side}/{x}", Case(side, 12, 8, 8, x, 75, 25)
        # One remaining token. A sell must not inherit a buy cap.
        for x in (1, 2, 8):
            yield f"last/{side}/{x}", Case(side, 5, 12, 1, x, 0, 0)

    for side, pivot in [(0, 17), (0, 25), (1, 8)]:
        for x in (pivot - 1, pivot, pivot + 1):
            yield f"cap/{side}/{x}", Case(side, 12, 8, 8, x, 0, 0)

    # At x = 5000 and t = q = 10000 the pre-bump quotient is 10000.
    for x in (4999, 5000, 5001):
        yield f"target/{x}", Case(1, 10000, 10000, 9999, x, 1, 1)
    for x in (19999, 20000, 20001, 20004, 20005, 20006):
        yield f"fee/{x}", Case(2, 20000, 20000, 18000, x, 1, 1)

    yield "split", Case(1, 12, 8, 8, 4, 1, 1)
    yield "whole-fee", Case(2, 12, 8, 8, 4, BPS, 0)
    yield "max-budget", Case(0, MAX, 1, MAX-1, MAX, 0, 0)
    yield "max-cost", Case(1, 2, MAX-1, 1, 1, 0, 0)
    yield "max-divisor", Case(2, MAX-5, MAX, 1, 5, 0, 0)
    yield "max-request", Case(1, 7, 23, 6, MAX, 31, 19)
    yield "budget-sum", Case(0, 12, MAX, 8, 2, 0, 0)
    yield "sell-sum", Case(2, MAX, 8, 8, 1, 0, 0)
    yield "wide-quotient", Case(1, 3, MAX, 2, 2, 0, 0)
    yield "bump-sum", Case(1, 2, MAX, 1, 1, 0, 0)
    yield "fee-sum", Case(1, 2, MAX-1, 1, 1, 1, 9999)
    yield "total-sum", Case(1, 2, MAX-1, 1, 1, 1, 0)
    yield "negative", Case(2, 12, 8, 8, 2, 1, 1)
    yield "no-tokens", Case(0, 0, 9, 6, 1, 0, 0)
    yield "no-quote", Case(1, 12, 0, 6, 0, 0, 0)
    yield "empty", Case(0, 12, 9, 0, 8, 0, 0)
    yield "same", Case(1, 12, 9, 12, 12, 0, 0)
    yield "above", Case(1, 12, 9, 13, 12, 0, 0)
    yield "bad-side", Case(3, 12, 9, 8, 2, 0, 0)
    yield "bad-p", Case(1, 12, 9, 8, 2, MAX, 1)
    yield "bad-c", Case(2, 12, 9, 8, 2, 1, MAX)
    yield "combined", Case(0, 12, 9, 8, 2, 1, BPS)


class Trace(NamedTuple):
    adjusted: int
    budget_rem: int | None
    divisor: int
    quotient: int
    remainder: int
    protocol: int
    creator: int
    exact_model: int
    status: str


def reference(case):
    """Difference of rational reserves at constant product, then integer fees."""
    s, t, q, r, x, p, c = case
    if not (s in (0, 1, 2) and 0 < r < t and q and p + c <= BPS):
        return None

    invariant = t * q
    rem = None
    if s == 0:
        a, rem = divmod(max(0, x - 1) * BPS, BPS + p + c)
        divisor = q + a
        delta = t - Fraction(invariant, divisor)
    elif s == 1:
        a = min(x, r)
        divisor = t - a
        delta = Fraction(invariant, divisor) - q
    else:
        a = x
        divisor = t + a
        delta = q - Fraction(invariant, divisor)

    z = floor(delta)
    remainder = int((delta - z) * divisor)
    gross = z + int(s == 1 and x > 0)
    protocol, creator = (ceil(Fraction(gross * rate, BPS)) if s else 0
                         for rate in (p, c))
    total = protocol + creator
    amount = (min(z, r), gross + total, gross - total)[s]
    status = "ok"
    for reason, value in (("divisor", divisor), ("quotient", z), ("bump", gross),
                          ("fees", total), ("total", amount)):
        if value > MAX:
            status = reason + "-overflow"
            break
    if amount < 0:
        status = "fee-underflow"
    return Trace(a, rem, divisor, z, remainder, protocol, creator, amount, status)


def sweep():
    """Small systematic grid followed by a seeded wide-input sample."""
    rates = ((0, 0), (1, 1), (300, 0), (0, 300), (30, 70), (7500, 2500))
    for t in range(2, 12):
        for s, q, r, x, (p, c) in product(
                range(3), range(1, 14), sorted({1, t-1}), range(2*t+1), rates):
            yield Case(s, t, q, r, x, p, c)
    rng = Random(648)
    for _ in range(2400):
        t, q = rng.randint(2, MAX), rng.randint(1, MAX)
        r, x = rng.randint(1, t-1), rng.randint(0, MAX)
        p = rng.randrange(500)
        yield Case(rng.randrange(3), t, q, r, x, p, rng.randrange(350))
