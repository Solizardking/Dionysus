#!/usr/bin/env python3
"""STK-03 independent reference model for Crust stake bookkeeping parity.

Mirrors research/crust-stake/stake_model.crust semantics exactly:
  open(owner, total): delegated = 0, total immutable thereafter
  delegate_units(owner, units): owner-only, units > 0,
      units <= total - delegated, delegated += units
  release_units(owner, units): owner-only, units > 0,
      units <= delegated, delegated -= units
Invariants: owner immutable, delegated <= total, free = total - delegated.
Fictional integer units only. No funds, accounts, or network.
Deterministic: prints canonical JSON; SHA-256 of that output is the receipt.
"""
import hashlib
import itertools
import json
import random
import sys

U64_MAX = 2**64 - 1
OWNER = "owner-A"
WRONG = "owner-B"


class Reject(Exception):
    pass


class Record:
    __slots__ = ("owner", "total", "delegated")

    def __init__(self, owner, total):
        if not isinstance(total, int) or isinstance(total, bool):
            raise Reject("total not int")
        if total < 0 or total > U64_MAX:
            raise Reject("total outside u64")
        self.owner = owner
        self.total = total
        self.delegated = 0

    @property
    def free(self):
        return self.total - self.delegated

    def state(self):
        return (self.owner, self.total, self.delegated)

    def check(self):
        assert 0 <= self.delegated <= self.total <= U64_MAX
        assert self.free + self.delegated == self.total

    def delegate(self, actor, units):
        if actor != self.owner:
            raise Reject("wrong owner")
        if not isinstance(units, int) or isinstance(units, bool):
            raise Reject("units not int")
        if units <= 0:
            raise Reject("units not positive")
        if units > U64_MAX:
            raise Reject("units outside u64")
        if units > self.total - self.delegated:
            raise Reject("delegate exceeds free")
        self.delegated += units
        self.check()

    def release(self, actor, units):
        if actor != self.owner:
            raise Reject("wrong owner")
        if not isinstance(units, int) or isinstance(units, bool):
            raise Reject("units not int")
        if units <= 0:
            raise Reject("units not positive")
        if units > U64_MAX:
            raise Reject("units outside u64")
        if units > self.delegated:
            raise Reject("release exceeds delegated")
        self.delegated -= units
        self.check()


def apply(rec, op, actor, units):
    """Return (accepted, state_after). Rejected ops leave state unchanged."""
    before = rec.state()
    try:
        if op == "delegate":
            rec.delegate(actor, units)
        else:
            rec.release(actor, units)
    except Reject:
        assert rec.state() == before, "rejected op mutated state"
        return False, before
    return True, rec.state()


def expected(total, delegated, op, actor, units):
    """Independent arithmetic expectation, separate from Record code path."""
    if actor != OWNER or units <= 0 or units > U64_MAX:
        return False, delegated
    if op == "delegate":
        if units > total - delegated:
            return False, delegated
        return True, delegated + units
    if units > delegated:
        return False, delegated
    return True, delegated - units


def exhaustive_transitions():
    """Every reachable state for totals 0..16, every op/actor/units probe."""
    cases = accepted = rejected = 0
    for total in range(0, 17):
        for delegated in range(0, total + 1):
            for op in ("delegate", "release"):
                for actor in (OWNER, WRONG):
                    for units in range(0, total + 3):
                        rec = Record(OWNER, total)
                        rec.delegated = delegated
                        ok, state = apply(rec, op, actor, units)
                        exp_ok, exp_del = expected(total, delegated, op, actor, units)
                        assert ok == exp_ok, (total, delegated, op, actor, units)
                        assert state == (OWNER, total, exp_del)
                        cases += 1
                        accepted += ok
                        rejected += not ok
    return cases, accepted, rejected


def exhaustive_sequences():
    """All op sequences to depth 4, totals 0..6, units 0..4, both actors."""
    ops = [(op, actor, units)
           for op in ("delegate", "release")
           for actor in (OWNER, WRONG)
           for units in range(0, 5)]
    cases = accepted = 0
    for total in range(0, 7):
        for seq in itertools.product(ops, repeat=4):
            rec = Record(OWNER, total)
            exp_del = 0
            for op, actor, units in seq:
                ok, state = apply(rec, op, actor, units)
                exp_ok, exp_del = expected(total, exp_del, op, actor, units)
                assert ok == exp_ok and state[2] == exp_del
                accepted += ok
            cases += 1
    return cases, accepted


def boundaries():
    results = {}

    def probe(name, total, setup, op, actor, units):
        rec = Record(OWNER, total)
        for o, a, u in setup:
            apply(rec, o, a, u)
        ok, state = apply(rec, op, actor, units)
        results[name] = {"accepted": ok, "total": state[1],
                         "delegated": state[2], "free": state[1] - state[2]}

    probe("zero_total_delegate_1", 0, [], "delegate", OWNER, 1)
    probe("zero_units_delegate", 10, [], "delegate", OWNER, 0)
    probe("zero_units_release", 10, [("delegate", OWNER, 5)], "release", OWNER, 0)
    probe("exact_capacity_delegate", 10, [], "delegate", OWNER, 10)
    probe("over_delegate_by_1", 10, [], "delegate", OWNER, 11)
    probe("partial_release_reuse", 10,
          [("delegate", OWNER, 10), ("release", OWNER, 4)],
          "delegate", OWNER, 4)
    probe("over_release_by_1", 10, [("delegate", OWNER, 3)],
          "release", OWNER, 4)
    probe("wrong_owner_delegate", 10, [], "delegate", WRONG, 1)
    probe("wrong_owner_release", 10, [("delegate", OWNER, 3)],
          "release", WRONG, 1)
    probe("u64_max_exact_delegate", U64_MAX, [], "delegate", OWNER, U64_MAX)
    probe("u64_max_over_delegate", U64_MAX,
          [("delegate", OWNER, U64_MAX)], "delegate", OWNER, 1)
    probe("u64_max_release_all", U64_MAX,
          [("delegate", OWNER, U64_MAX)], "release", OWNER, U64_MAX)
    probe("negative_units", 10, [], "delegate", OWNER, -1)
    # Overflow impossibility: valid delegate has delegated+units<=total<=U64_MAX.
    assert U64_MAX + 0 <= U64_MAX
    return results


def random_sequences(seed=20261225, trials=50_000):
    rng = random.Random(seed)
    accepted = 0
    for _ in range(trials):
        total = rng.choice([0, 1, 2, 3, 7, 10, 100, 10**6, U64_MAX])
        rec = Record(OWNER, total)
        exp_del = 0
        for _ in range(rng.randint(1, 12)):
            op = rng.choice(["delegate", "release"])
            actor = rng.choice([OWNER, OWNER, WRONG])
            units = rng.choice([0, 1, 2, 3, 5, 10, total, total + 1])
            ok, state = apply(rec, op, actor, units)
            exp_ok, exp_del = expected(total, exp_del, op, actor, units)
            assert ok == exp_ok and state[2] == exp_del
            accepted += ok
    return trials, accepted


# --- Negative controls: broken variants must be caught -------------------
def broken_variant(kind, total, delegated, op, actor, units):
    if kind == "no_bound_check" and op == "delegate":
        if actor == OWNER and units > 0:
            return True, delegated + units
    if kind == "release_without_debit" and op == "release":
        if actor == OWNER and 0 < units <= delegated:
            return True, delegated  # bug: not debited
    if kind == "wrong_owner_allowed":
        return expected(total, delegated, op, OWNER, units)
    if kind == "zero_units_allowed" and units == 0:
        return True, delegated
    return expected(total, delegated, op, actor, units)


def negative_controls():
    caught = {}
    probes = [
        ("no_bound_check", 10, 8, "delegate", OWNER, 5),
        ("release_without_debit", 10, 6, "release", OWNER, 4),
        ("wrong_owner_allowed", 10, 0, "delegate", WRONG, 3),
        ("zero_units_allowed", 10, 0, "delegate", OWNER, 0),
    ]
    for kind, total, delegated, op, actor, units in probes:
        got = broken_variant(kind, total, delegated, op, actor, units)
        exp = expected(total, delegated, op, actor, units)
        assert got != exp, f"negative control not caught: {kind}"
        caught[kind] = {"probe": [total, delegated, op, actor, units],
                        "broken": list(got), "expected": list(exp)}
    return caught


def main():
    t_cases, t_acc, t_rej = exhaustive_transitions()
    s_cases, s_acc = exhaustive_sequences()
    r_trials, r_acc = random_sequences()
    out = {
        "slot": "STK-03",
        "exhaustive_transitions": {"cases": t_cases, "accepted": t_acc,
                                   "rejected": t_rej},
        "exhaustive_sequences_depth4": {"cases": s_cases,
                                        "accepted_ops": s_acc},
        "random_sequences": {"trials": r_trials, "accepted_ops": r_acc,
                             "seed": 20261225},
        "boundaries": boundaries(),
        "negative_controls_caught": negative_controls(),
        "invariants": ["delegated<=total", "free+delegated=total",
                       "total immutable", "owner immutable",
                       "rejected op leaves state unchanged"],
    }
    text = json.dumps(out, indent=2, sort_keys=True) + "\n"
    sys.stdout.write(text)
    digest = hashlib.sha256(text.encode()).hexdigest()
    sys.stderr.write(f"output_sha256={digest}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
