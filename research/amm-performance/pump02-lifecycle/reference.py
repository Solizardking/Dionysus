#!/usr/bin/env python3
"""Independent reference for the PUMP-02 synthetic launch lifecycle.

Written from the pinned public specification's transition rules
(pump-fun/pump-public-docs e244b35b, docs/PUMP_PROGRAM_README.md, sections
"State / Bonding curve" and "Instructions"), not from the Crust source.
Offline and synthetic only: fictional counters, no accounts, transactions,
signing, funds or live APIs. Pricing/fees are out of scope; buy/sell amounts
are inputs.

Run: python3 reference.py
Prints a JSON summary (fixture count, checks, mutation controls, digest).
Exit code 0 only if every invariant holds and every mutation is caught.
"""

import hashlib
import json
import random
import sys

U64_MAX = 2**64 - 1


class Rejected(Exception):
    pass


class Launch:
    """Bookkeeping record mirroring the specification's bonding-curve fields."""

    def __init__(self, virtual_token, virtual_sol, real_token, total_supply):
        if real_token == 0:
            raise Rejected("real_token must start positive")
        if real_token > total_supply:
            raise Rejected("real_token above total_supply")
        if virtual_token < real_token:
            raise Rejected("virtual_token below real_token")
        if virtual_sol == 0:
            raise Rejected("virtual_sol must start positive")
        self.virtual_token = virtual_token
        self.virtual_sol = virtual_sol
        self.real_token = real_token
        self.real_sol = 0
        self.total_supply = total_supply
        self.initial_real_token = real_token
        self.token_offset = virtual_token - real_token
        self.sol_offset = virtual_sol
        self.complete = 0
        self.migrated = 0

    def state(self):
        return (
            self.virtual_token, self.virtual_sol, self.real_token,
            self.real_sol, self.total_supply, self.complete, self.migrated,
        )

    def check_invariants(self):
        assert self.virtual_token == self.real_token + self.token_offset
        assert self.virtual_sol == self.real_sol + self.sol_offset
        assert self.real_token <= self.initial_real_token <= self.total_supply
        assert self.complete in (0, 1) and self.migrated in (0, 1)
        if self.migrated:
            assert self.complete == 1 and self.real_token == 0

    def buy(self, token_amount, sol_amount):
        if self.complete or self.migrated:
            raise Rejected("buy after complete/migrated")
        if token_amount == 0 or token_amount > self.real_token:
            raise Rejected("buy token_amount out of range")
        if sol_amount == 0 or sol_amount > U64_MAX - self.virtual_sol:
            raise Rejected("buy sol_amount out of range")
        self.virtual_token -= token_amount
        self.real_token -= token_amount
        self.virtual_sol += sol_amount
        self.real_sol += sol_amount
        if self.real_token == 0:
            self.complete = 1

    def sell(self, token_amount, sol_amount):
        if self.complete or self.migrated:
            raise Rejected("sell after complete/migrated")
        if token_amount == 0 or token_amount > self.initial_real_token - self.real_token:
            raise Rejected("sell token_amount out of range")
        if sol_amount == 0 or sol_amount > self.real_sol:
            raise Rejected("sell sol_amount out of range")
        self.virtual_token += token_amount
        self.real_token += token_amount
        self.virtual_sol -= sol_amount
        self.real_sol -= sol_amount

    def migrate(self):
        if not (self.complete == 1 and self.real_token == 0):
            raise Rejected("migrate before complete")
        self.migrated = 1  # idempotent: a second call changes nothing


def run_sequence(launch, steps):
    """Apply steps, checking invariants and rejection atomicity each time."""
    outcomes = []
    for op, args in steps:
        before = launch.state()
        try:
            getattr(launch, op)(*args)
            outcomes.append([op, list(args), "ok", list(launch.state())])
        except Rejected:
            assert launch.state() == before, f"rejected {op} mutated state"
            outcomes.append([op, list(args), "rejected", list(before)])
        launch.check_invariants()
    return outcomes


def fixtures():
    cases = []

    # Clean full lifecycle at the specification's documented initial values
    # (Global example in the pinned README), fictional amounts only.
    cases.append(("documented-initials-lifecycle", Launch(
        1_073_000_000_000_000, 30_000_000_000, 793_100_000_000_000,
        1_000_000_000_000_000), [
        ("buy", (1_000_000_000, 40_000_000)),
        ("sell", (400_000_000, 15_000_000)),
        ("buy", (792_500_000_000_000, 85_000_000_000)),
        ("migrate", ()),
        ("migrate", ()),          # idempotent
        ("buy", (1, 1)),          # rejected: complete
        ("sell", (1, 1)),         # rejected: complete (model choice)
    ]))

    # Small lifecycle that stalls below completion; migrate must reject.
    cases.append(("stalls-below-threshold", Launch(1_000, 300, 700, 1_000), [
        ("buy", (100, 50)),
        ("migrate", ()),
        ("sell", (100, 50)),
        ("migrate", ()),
    ]))

    # Boundary and invalid transitions on a tiny curve.
    cases.append(("boundary-and-invalid", Launch(10, 5, 4, 10), [
        ("sell", (1, 1)),         # nothing sold yet
        ("buy", (0, 1)),
        ("buy", (5, 1)),          # more than real reserves
        ("buy", (4, 0)),
        ("buy", (1, U64_MAX)),    # would overflow virtual_sol
        ("buy", (4, 9)),          # empties real reserves -> complete
        ("migrate", ()),
        ("migrate", ()),
    ]))

    # Deterministic seeded random sequences over small fictional curves.
    rng = random.Random(20261226)
    for i in range(200):
        real = rng.randint(1, 500)
        launch = Launch(real + rng.randint(0, 500), rng.randint(1, 500),
                        real, real + rng.randint(0, 500))
        steps = []
        for _ in range(40):
            op = rng.choice(["buy", "buy", "sell", "migrate"])
            if op == "migrate":
                steps.append((op, ()))
            else:
                steps.append((op, (rng.randint(0, 600), rng.randint(0, 600))))
        cases.append((f"seeded-random-{i}", launch, steps))
    return cases


def mutation_controls():
    """Each deliberately broken rule must be caught by the invariant checks."""
    caught = {}

    # 1. Buy moves virtual and real token reserves by different amounts.
    launch = Launch(1_000, 300, 700, 1_000)
    launch.virtual_token -= 101
    launch.real_token -= 100
    try:
        launch.check_invariants()
        caught["unequal-token-move"] = False
    except AssertionError:
        caught["unequal-token-move"] = True

    # 2. Complete flag set while real tokens remain, then migrated.
    launch = Launch(1_000, 300, 700, 1_000)
    launch.complete = 1
    launch.migrated = 1
    try:
        launch.check_invariants()
        caught["migrate-before-empty"] = False
    except AssertionError:
        caught["migrate-before-empty"] = True

    # 3. Sell returns more tokens than were ever bought.
    launch = Launch(1_000, 300, 700, 1_000)
    launch.buy(10, 5)
    try:
        launch.sell(11, 5)
        caught["oversell"] = False
    except Rejected:
        caught["oversell"] = True

    # 4. Second migrate changes reserves (must be a no-op).
    launch = Launch(10, 5, 4, 10)
    launch.buy(4, 9)
    launch.migrate()
    before = launch.state()
    launch.migrate()
    caught["migrate-not-idempotent"] = launch.state() == before

    return caught


def main():
    all_outcomes = {}
    total_steps = 0
    for name, launch, steps in fixtures():
        outcomes = run_sequence(launch, steps)
        total_steps += len(outcomes)
        all_outcomes[name] = outcomes
    mutations = mutation_controls()
    digest = hashlib.sha256(
        json.dumps(all_outcomes, sort_keys=True).encode()).hexdigest()
    summary = {
        "fixtures": len(all_outcomes),
        "steps": total_steps,
        "invariants": "all held after every step; rejected steps left state unchanged",
        "mutation_controls_caught": mutations,
        "outcomes_sha256": digest,
    }
    print(json.dumps(summary, indent=2))
    if not all(mutations.values()):
        print("FAIL: a mutation control was not caught", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
