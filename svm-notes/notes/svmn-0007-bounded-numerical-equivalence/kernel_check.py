#!/usr/bin/env python3
"""SVMN-B05: Bounded numerical equivalence for a synthetic 2-stage fixed-point kernel.

Compares exact rational linear interpolation over Q:
    f_Q(x, y, a, b) = ((b - a) * x + a * y) / b
against:
    f_1div(x, y, a, b) = ((b - a) * x + a * y) // b
    f_fp(x, y, a, b)   = ((S - w) * x + w * y) // S,  where w = (a * S) // b

Separates three distinct evidence classes in one deterministic canonical-LF JSON receipt:
  1. checker_verified_bounds  - Z3 5.5.0 exact integer universal refutations (unsat)
                                and witnessed negative counterexamples (sat) over D.
  2. exhaustive_finite_checks - Complete small-grid check (S = 100, 1,040 tuples) vs Fraction.
  3. sampled_tests            - Deterministic SplitMix64(20261224) samples in D (2,000 tuples).

Offline, synthetic integer math only. No financial execution, keys, or network access.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent

SCALE_D = 1000000
X_MAX_D = 1000000000
Y_MAX_D = 1000000000
B_MAX_D = 10000000
U64_MAX = (1 << 64) - 1
SPLITMIX_MASK = (1 << 64) - 1
SEED = 20261224


def sha_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def splitmix64_stream(seed: int):
    state = seed & SPLITMIX_MASK
    while True:
        state = (state + 0x9E3779B97F4A7C15) & SPLITMIX_MASK
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & SPLITMIX_MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & SPLITMIX_MASK
        yield (z ^ (z >> 31)) & SPLITMIX_MASK


def f_rational(x: int, y: int, a: int, b: int) -> Fraction:
    return Fraction((b - a) * x + a * y, b)


def f_1div(x: int, y: int, a: int, b: int) -> int:
    return ((b - a) * x + a * y) // b


def f_fp(x: int, y: int, a: int, b: int, s: int) -> tuple[int, int]:
    w = (a * s) // b
    return ((s - w) * x + w * y) // s, w


def bound_b2_sym(x: int, y: int, b: int, s: int) -> Fraction:
    return Fraction((b - 1) * abs(y - x), b * s) + Fraction(s - 1, s)


def bound_b4_sym(x: int, y: int, b: int, s: int) -> Fraction:
    tail = max(Fraction(s - 1, s), Fraction(b - 1, b))
    return Fraction((b - 1) * abs(y - x), b * s) + tail


def frac_str(f: Fraction) -> str:
    return f"{f.numerator}/{f.denominator}"


def run_z3_checks() -> dict:
    try:
        import z3
    except ImportError:
        return {"status": "not_run", "reason": "z3-solver not installed"}

    z3_ver = z3.get_version_string()
    if hasattr(z3, "set_param"):
        z3.set_param("sat.random_seed", 0)
        z3.set_param("smt.random_seed", 0)

    def make_env():
        solver = z3.Solver()
        x, y, a, b = z3.Ints("x y a b")
        w, y_fp, y_1div = z3.Ints("w y_fp y_1div")
        # Domain D (fixed scale S = 10^6)
        solver.add(0 <= x, x <= X_MAX_D)
        solver.add(0 <= y, y <= Y_MAX_D)
        solver.add(1 <= b, b <= B_MAX_D)
        solver.add(0 <= a, a <= b)
        # Exact non-negative floor division relations: q * den <= num < (q + 1) * den
        solver.add(0 <= w, w * b <= a * SCALE_D, a * SCALE_D < (w + 1) * b)
        num_fp = (SCALE_D - w) * x + w * y
        solver.add(0 <= y_fp, y_fp * SCALE_D <= num_fp, num_fp < (y_fp + 1) * SCALE_D)
        num_q = (b - a) * x + a * y
        solver.add(0 <= y_1div, y_1div * b <= num_q, num_q < (y_1div + 1) * b)
        diff_1div = num_q - y_1div * b
        diff_fp = num_q * SCALE_D - y_fp * b * SCALE_D
        abs_yx = z3.If(y >= x, y - x, x - y)
        abs_diff_fp = z3.If(diff_fp >= 0, diff_fp, -diff_fp)
        abs_fp_1div = z3.If(y_1div >= y_fp, y_1div - y_fp, y_fp - y_1div)
        return solver, {
            "x": x, "y": y, "a": a, "b": b, "w": w,
            "y_fp": y_fp, "y_1div": y_1div,
            "num_fp": num_fp, "num_q": num_q,
            "diff_1div": diff_1div, "diff_fp": diff_fp,
            "abs_yx": abs_yx, "abs_diff_fp": abs_diff_fp,
            "abs_fp_1div": abs_fp_1div,
        }

    def check_universal(cid: str, statement: str, bad_pred):
        solver, v = make_env()
        solver.add(bad_pred(v))
        res = solver.check()
        if res != z3.unsat:
            raise RuntimeError(f"Z3 universal check {cid} did not return unsat: {res}")
        return {
            "id": cid,
            "kind": "universal_bound_refutation",
            "statement": statement,
            "checker_result": "unsat",
            "verified": True,
        }

    def check_counterexample(
        cid: str,
        statement: str,
        witness_pred,
        canonical_input: tuple[int, int, int, int],
    ):
        # 1. Unconstrained Z3 existence proof over D (do not serialize arbitrary solver model).
        solver, v = make_env()
        solver.add(witness_pred(v))
        res = solver.check()
        if res != z3.sat:
            raise RuntimeError(f"Z3 counterexample check {cid} did not return sat: {res}")

        # 2. Pin a fixed minimal canonical tuple and verify it satisfies the exact SMT predicate.
        cx, cy, ca, cb = canonical_input
        pin_solver, pv = make_env()
        pin_solver.add(pv["x"] == cx, pv["y"] == cy, pv["a"] == ca, pv["b"] == cb)
        pin_solver.add(witness_pred(pv))
        pin_res = pin_solver.check()
        if pin_res != z3.sat:
            raise RuntimeError(
                f"Z3 canonical witness {canonical_input} for {cid} did not return sat: {pin_res}"
            )

        # 3. Independently replay the canonical witness with exact Python Fraction arithmetic.
        fq = f_rational(cx, cy, ca, cb)
        yfp, wv = f_fp(cx, cy, ca, cb, SCALE_D)
        y1 = f_1div(cx, cy, ca, cb)
        err_fp = fq - yfp
        return {
            "id": cid,
            "kind": "negative_counterexample_witness",
            "statement": statement,
            "checker_result": "sat",
            "canonical_witness_verified": True,
            "witness_selection": "canonical_pinned_and_z3_verified",
            "witness": {
                "x": cx, "y": cy, "a": ca, "b": cb, "S": SCALE_D,
                "w": wv, "f_Q": frac_str(fq), "f_fp": yfp, "f_1div": y1,
                "f_Q_minus_f_fp": frac_str(err_fp),
            },
            "independently_replayed": True,
        }

    universals = [
        check_universal(
            "B1_single_div_error",
            "0 <= f_Q - f_1div <= (b - 1) / b",
            lambda v: z3.Or(v["diff_1div"] < 0, v["diff_1div"] > v["b"] - 1),
        ),
        check_universal(
            "B2_upper_signed",
            "f_Q - f_fp <= ((b - 1) / b) * (y - x) / S + (S - 1) / S when y >= x, else (S - 1) / S",
            lambda v: z3.If(
                v["y"] >= v["x"],
                v["diff_fp"] > (v["b"] - 1) * (v["y"] - v["x"]) + v["b"] * (SCALE_D - 1),
                v["diff_fp"] > v["b"] * (SCALE_D - 1),
            ),
        ),
        check_universal(
            "B2_lower_signed",
            "f_Q - f_fp >= 0 when y >= x, else -((b - 1) / b) * (x - y) / S",
            lambda v: z3.If(
                v["y"] >= v["x"],
                v["diff_fp"] < 0,
                v["diff_fp"] < -(v["b"] - 1) * (v["x"] - v["y"]),
            ),
        ),
        check_universal(
            "B2_symmetric",
            "|f_Q - f_fp| <= ((b - 1) * |y - x|) / (b * S) + (S - 1) / S",
            lambda v: v["abs_diff_fp"] > (v["b"] - 1) * v["abs_yx"] + v["b"] * (SCALE_D - 1),
        ),
        check_universal(
            "B2_equal_endpoints_exact",
            "x == y => f_fp == f_Q (error is exactly 0)",
            lambda v: z3.And(v["x"] == v["y"], v["diff_fp"] != 0),
        ),
        check_universal(
            "B3_convex_range",
            "min(x, y) <= f_fp(x, y, a, b) <= max(x, y)",
            lambda v: z3.Or(
                v["y_fp"] < z3.If(v["x"] <= v["y"], v["x"], v["y"]),
                v["y_fp"] > z3.If(v["x"] >= v["y"], v["x"], v["y"]),
            ),
        ),
        check_universal(
            "B4_fp_vs_1div_equiv",
            "|f_1div - f_fp| <= ((b - 1) * |y - x|) / (b * S) + max((S - 1)/S, (b - 1)/b)",
            lambda v: v["abs_fp_1div"] * v["b"] * SCALE_D
            > (v["b"] - 1) * v["abs_yx"]
            + z3.If(
                v["b"] * (SCALE_D - 1) >= SCALE_D * (v["b"] - 1),
                v["b"] * (SCALE_D - 1),
                SCALE_D * (v["b"] - 1),
            ),
        ),
        check_universal(
            "B5_u64_intermediates_fit",
            "a*S <= U64_MAX and (S-w)*x + w*y <= U64_MAX and (b-a)*x + a*y <= U64_MAX",
            lambda v: z3.Or(
                v["a"] * SCALE_D > U64_MAX,
                v["num_fp"] > U64_MAX,
                v["num_q"] > U64_MAX,
            ),
        ),
    ]

    # Verify independent Fraction replay of counterexamples confirms each predicate holds
    def verify_n1(w):
        return abs(Fraction(w["f_Q_minus_f_fp"])) > 1

    def verify_n2(w):
        return Fraction(w["f_Q_minus_f_fp"]) < 0

    def verify_n3(w):
        return w["a"] > 0 and w["y"] > w["x"] and w["w"] == 0 and w["f_fp"] == w["x"] and Fraction(w["f_Q"]) > w["x"]

    def verify_n4(w):
        err = Fraction(w["f_Q_minus_f_fp"])
        return w["y"] >= w["x"] and err > Fraction((w["b"] - 1) * (w["y"] - w["x"]), w["b"] * w["S"])

    counterexamples = [
        check_counterexample(
            "N1_naive_one_unit_bound_false",
            "False claim: |f_Q - f_fp| <= 1 for all (x, y, a, b) in D",
            lambda v: v["abs_diff_fp"] > v["b"] * SCALE_D,
            (0, 2000002, 1, 3),
        ),
        check_counterexample(
            "N2_one_sided_floor_false",
            "False claim: f_fp <= f_Q always holds because both stages use floor division",
            lambda v: v["diff_fp"] < 0,
            (1500002, 0, 2, 3),
        ),
        check_counterexample(
            "N3_scale_collapse_b_gt_S",
            "Resolution collapse when b > S and a > 0: w == 0 drops all progress toward y",
            lambda v: z3.And(v["a"] > 0, v["y"] > v["x"], v["w"] == 0, v["num_q"] > v["x"] * v["b"]),
            (0, 1, 1, 1000001),
        ),
        check_counterexample(
            "N4_second_stage_tail_necessary",
            "False claim: for y >= x, f_Q - f_fp <= ((b - 1) / b) * (y - x) / S (dropping (S-1)/S)",
            lambda v: z3.And(v["y"] >= v["x"], v["diff_fp"] > (v["b"] - 1) * (v["y"] - v["x"])),
            (0, 1, 1, 2),
        ),
    ]

    checks = [verify_n1, verify_n2, verify_n3, verify_n4]
    for item, fn in zip(counterexamples, checks):
        if not fn(item["witness"]):
            raise RuntimeError(f"Independent witness replay failed for {item['id']}")

    return {
        "status": "proved_within_declared_domain",
        "z3_version": z3_ver,
        "domain": {
            "S": SCALE_D,
            "x_min": 0, "x_max": X_MAX_D,
            "y_min": 0, "y_max": Y_MAX_D,
            "b_min": 1, "b_max": B_MAX_D,
            "a_range": "0 <= a <= b",
            "arithmetic": "exact unbounded integers (Z3 Int) encoding floor division",
        },
        "universal_bounds_verified": len(universals),
        "universal_bounds_total": len(universals),
        "universal_bounds": universals,
        "negative_counterexamples": counterexamples,
    }


def run_exhaustive_small_grid() -> dict:
    s_small = 100
    xs = [0, 1, 7, 100]
    ys = [0, 1, 7, 100]
    total = 0
    b2_violations = 0
    b4_violations = 0
    overestimate_count = 0
    error_gt_1_count = 0
    max_abs_err = Fraction(0)
    max_ratio = Fraction(0)
    worst_case = None

    for x in xs:
        for y in ys:
            for b in range(1, 11):
                for a in range(0, b + 1):
                    total += 1
                    fq = f_rational(x, y, a, b)
                    yfp, _ = f_fp(x, y, a, b, s_small)
                    y1 = f_1div(x, y, a, b)
                    err = fq - yfp
                    aerr = abs(err)
                    bnd2 = bound_b2_sym(x, y, b, s_small)
                    bnd4 = bound_b4_sym(x, y, b, s_small)
                    if aerr > bnd2:
                        b2_violations += 1
                    if abs(y1 - yfp) > bnd4:
                        b4_violations += 1
                    if err < 0:
                        overestimate_count += 1
                    if aerr > 1:
                        error_gt_1_count += 1
                    if aerr > max_abs_err:
                        max_abs_err = aerr
                        worst_case = {
                            "x": x, "y": y, "a": a, "b": b, "S": s_small,
                            "f_Q": frac_str(fq), "f_fp": yfp,
                            "abs_err": frac_str(aerr), "bound_b2": frac_str(bnd2),
                        }
                    if bnd2 > 0:
                        r = aerr / bnd2
                        if r > max_ratio:
                            max_ratio = r

    if b2_violations != 0 or b4_violations != 0:
        raise RuntimeError("Exhaustive small grid violated a conservative bound")

    return {
        "scale_S": s_small,
        "x_values": xs,
        "y_values": ys,
        "b_range": [1, 10],
        "cases_checked": total,
        "b2_bound_violations": b2_violations,
        "b4_bound_violations": b4_violations,
        "overestimate_count_f_fp_gt_f_Q": overestimate_count,
        "error_gt_1_count": error_gt_1_count,
        "max_observed_abs_error": frac_str(max_abs_err),
        "max_observed_error_to_bound_ratio": f"{float(max_ratio):.6f}",
        "worst_case_observed": worst_case,
        "exhaustive_only_within_small_grid": True,
    }


def run_sampled_domain(n_samples: int = 2000) -> dict:
    rng = splitmix64_stream(SEED)
    b2_violations = 0
    b4_violations = 0
    overestimate_count = 0
    error_gt_1_count = 0
    scale_collapse_count = 0
    max_abs_err = Fraction(0)
    max_ratio = Fraction(0)
    worst_case = None

    for idx in range(n_samples):
        mode = idx % 4
        if mode == 0:
            # Uniform across D
            x = next(rng) % (X_MAX_D + 1)
            y = next(rng) % (Y_MAX_D + 1)
            b = 1 + (next(rng) % B_MAX_D)
            a = next(rng) % (b + 1)
        elif mode == 1:
            # High-contrast endpoints (y >> x or x >> y)
            if (next(rng) & 1) == 0:
                x = next(rng) % 1000
                y = Y_MAX_D - (next(rng) % 1000)
            else:
                x = X_MAX_D - (next(rng) % 1000)
                y = next(rng) % 1000
            b = 1 + (next(rng) % B_MAX_D)
            a = next(rng) % (b + 1)
        elif mode == 2:
            # Small-b non-divisible ratios near 1/3, 2/3, 1/7
            x = next(rng) % (X_MAX_D + 1)
            y = next(rng) % (Y_MAX_D + 1)
            b = 2 + (next(rng) % 16)
            a = 1 + (next(rng) % (b - 1))
        else:
            # Scale-collapse regime: b > S with tiny positive a
            x = next(rng) % (X_MAX_D + 1)
            y = next(rng) % (Y_MAX_D + 1)
            b = SCALE_D + 1 + (next(rng) % (B_MAX_D - SCALE_D))
            a = 1 + (next(rng) % 20)

        fq = f_rational(x, y, a, b)
        yfp, w = f_fp(x, y, a, b, SCALE_D)
        y1 = f_1div(x, y, a, b)
        err = fq - yfp
        aerr = abs(err)
        bnd2 = bound_b2_sym(x, y, b, SCALE_D)
        bnd4 = bound_b4_sym(x, y, b, SCALE_D)

        if aerr > bnd2:
            b2_violations += 1
        if abs(y1 - yfp) > bnd4:
            b4_violations += 1
        if err < 0:
            overestimate_count += 1
        if aerr > 1:
            error_gt_1_count += 1
        if b > SCALE_D and a > 0 and w == 0:
            scale_collapse_count += 1
        if aerr > max_abs_err:
            max_abs_err = aerr
            worst_case = {
                "sample_index": idx,
                "x": x, "y": y, "a": a, "b": b, "S": SCALE_D, "w": w,
                "f_Q": frac_str(fq), "f_fp": yfp,
                "abs_err": frac_str(aerr), "bound_b2": frac_str(bnd2),
                "abs_err_decimal_approx": f"{float(aerr):.4f}",
            }
        if bnd2 > 0:
            r = aerr / bnd2
            if r > max_ratio:
                max_ratio = r

    if b2_violations != 0 or b4_violations != 0:
        raise RuntimeError("Sampled suite violated a conservative bound")

    return {
        "prng": "SplitMix64",
        "seed": SEED,
        "samples_checked": n_samples,
        "mix": "25% uniform, 25% high-contrast endpoints, 25% small-b ratios, 25% scale-collapse b>S",
        "b2_bound_violations": b2_violations,
        "b4_bound_violations": b4_violations,
        "overestimate_count_f_fp_gt_f_Q": overestimate_count,
        "error_gt_1_count": error_gt_1_count,
        "scale_collapse_hits": scale_collapse_count,
        "max_observed_abs_error": frac_str(max_abs_err),
        "max_observed_abs_error_decimal_approx": f"{float(max_abs_err):.4f}",
        "max_observed_error_to_bound_ratio": f"{float(max_ratio):.6f}",
        "worst_case_observed": worst_case,
        "note": "Sampled tests are empirical spot-checks only and do not establish universal bounds.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-z3", action="store_true", help="skip Z3 universal checks (records status=not_run)")
    parser.add_argument("--samples", type=int, default=2000, help="number of SplitMix64 samples (default: 2000)")
    args = parser.parse_args()

    z3_section = {"status": "not_run", "reason": "skipped via --skip-z3"} if args.skip_z3 else run_z3_checks()
    grid_section = run_exhaustive_small_grid()
    sample_section = run_sampled_domain(args.samples)

    receipt = {
        "schema": "crust/svmn-b05-receipt/v1",
        "note_id": "SVMN-0007",
        "bounty_slot": "SVMN-B05",
        "title": "Bounded numerical equivalence for a synthetic 2-stage fixed-point kernel",
        "python_minimum": "3.10",
        "sources": {
            "kernel_check.py": sha_lf(Path(__file__)),
        },
        "kernel_spec": {
            "exact_rational": "f_Q(x, y, a, b) = ((b - a) * x + a * y) / b over Q",
            "single_div": "f_1div(x, y, a, b) = ((b - a) * x + a * y) // b",
            "two_stage_fixed_point": "w = (a * S) // b; f_fp(x, y, a, b) = ((S - w) * x + w * y) // S",
            "fixed_scale_S": SCALE_D,
        },
        "checker_verified_bounds": z3_section,
        "exhaustive_finite_checks": grid_section,
        "sampled_tests": sample_section,
        "unproved_or_out_of_scope": [
            "No proof for arbitrary symbolic scale S or unbounded x, y, b beyond domain D.",
            "No compiled sBPF / Solana VM / Clarity bytecode equivalence theorem.",
            "No floating-point (IEEE-754) error model; exact rational and integer floor division only.",
            "No financial execution, fee model, AMM curve, oracle feed, or mainnet liquidity claim.",
        ],
    }

    payload = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sys.stdout.buffer.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
