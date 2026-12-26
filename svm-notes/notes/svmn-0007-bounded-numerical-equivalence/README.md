# SVMN-0007 (`SVMN-B05`): Conservative rational error bounds for a synthetic two-stage fixed-point kernel

**Status:** draft (independently reviewable; maintainer review pending)

Research question: for a small synthetic two-stage floor-rounded linear interpolation kernel, what conservative rational error bounds hold universally over a declared `u64`-safe integer domain, which intuitive bounds **fail**, and how do checker-verified mathematical bounds compare to exhaustive small-grid and sampled empirical observations?

## Claim and scope

This note establishes **eight checker-verified universal rational bounds (`B1`–`B5`)** and **four witnessed negative counterexamples (`N1`–`N4`)** over a declared finite integer domain `D` (`~5 × 10^31` input tuples) using exact `Z3 5.5.0` integer constraints (`Int`, encoding floor division without overflow). Separately, it reports **exhaustive finite checks** (`1,040` small-grid tuples) and **deterministic sampled spot-checks** (`2,000` `SplitMix64` tuples) against exact `fractions.Fraction` arithmetic.

**What this note does NOT establish:**
- No proof for arbitrary symbolic scale `S` or unbounded integers outside `D`.
- No compiled sBPF, Solana VM, or Clarity bytecode equivalence theorem.
- No IEEE-754 floating-point model.
- No financial execution, fee model, AMM curve, oracle feed, security audit, or mainnet claim.

## Model and assumptions

All inputs are fictional non-negative integers with fixed scale `S = 1,000,000` in domain `D`:
- `0 <= x <= 1,000,000,000` (`10^9`)
- `0 <= y <= 1,000,000,000` (`10^9`)
- `1 <= b <= 10,000,000` (`10^7`)
- `0 <= a <= b`

Three definitions are compared over exact rationals `ℚ` and non-negative integer floor division `//`:
1. **Exact rational specification:** `f_Q(x, y, a, b) = ((b - a) * x + a * y) / b ∈ ℚ`
2. **Single-division integer rounding:** `f_1div(x, y, a, b) = ((b - a) * x + a * y) // b`
3. **Two-stage fixed-point integer kernel:** `w = (a * S) // b`, then `f_fp(x, y, a, b) = ((S - w) * x + w * y) // S`

Why floor truncation is asymmetric: rewriting the numerator before the second division gives `((S - w) * x + w * y) / S = f_Q - δ_w * (y - x) / S`, where `δ_w = (a * S) / b - w ∈ [0, (b - 1)/b]`. When `y < x`, truncating `w` *downward* shifts extra weight onto `x`, causing `f_fp` to **overestimate** `f_Q` despite both divisions rounding down.

Trusted components: Python 3.10+ stdlib (`fractions.Fraction`), `z3-solver==5.5.0` (exact `Int` solver), and the exact floor-division relation `q >= 0 ∧ q * den <= num < (q + 1) * den`.

## Reproduction

Pinned source commit (`Solizardking/Crust`, `main` before this PR): `4056fca86b2b4eec3fa06daf40b34d0c0de42a72`.
Toolchain: Python `>= 3.10` (recorded on Python `3.14`; receipt omits host Python version for cross-host determinism), `z3-solver==5.5.0`.

```sh
git clone https://github.com/Solizardking/Crust.git && cd Crust && \
python3 -m pip install z3-solver==5.5.0 && \
python3 svm-notes/notes/svmn-0007-bounded-numerical-equivalence/kernel_check.py > /tmp/svmn-0007-receipt.json && \
diff -u svm-notes/notes/svmn-0007-bounded-numerical-equivalence/results/receipt.json /tmp/svmn-0007-receipt.json
```

Before merge, replace the clone checkout with the PR branch head (`git fetch <fork> research/svmn-b05-bounded-numerical-equivalence && git checkout FETCH_HEAD`). Passing `--skip-z3` skips the prover and records `"status": "not_run"` (never treated as a pass).

### Artifacts and canonical LF SHA-256

| Path | SHA-256 | Role |
| --- | --- | --- |
| `kernel_check.py` | `93ce992a1879d896829b7b4f95ba6114e083f81381ff702806b694468fb52a18` | Checker and replay harness |
| `results/receipt.json` | `c7423445176599b3f7d800be4dfa5046e41baab727bd266dd77eea324ed04761` | Deterministic LF receipt (`7,838` B) |

Machine-readable metadata following `crust/svm-note-evidence/v1`: [`EVIDENCE.json`](EVIDENCE.json).

## Results

### 1. Checker-verified mathematical bounds (`Z3 5.5.0`, universal `unsat` over `D`)

| ID | Statement | Result |
| --- | --- | --- |
| `B1_single_div_error` | `0 <= f_Q - f_1div <= (b - 1) / b` | `unsat` (proved in `D`) |
| `B2_upper_signed` | `f_Q - f_fp <= ((b - 1)/b) * (y - x)/S + (S - 1)/S` if `y >= x`, else `(S - 1)/S` | `unsat` (proved in `D`) |
| `B2_lower_signed` | `f_Q - f_fp >= 0` if `y >= x`, else `-((b - 1)/b) * (x - y)/S` | `unsat` (proved in `D`) |
| `B2_symmetric` | `|f_Q - f_fp| <= ((b - 1) * |y - x|) / (b * S) + (S - 1)/S` | `unsat` (proved in `D`) |
| `B2_equal_endpoints_exact` | `x == y => f_fp == f_Q` (error is exactly `0`) | `unsat` (proved in `D`) |
| `B3_convex_range` | `min(x, y) <= f_fp <= max(x, y)` | `unsat` (proved in `D`) |
| `B4_fp_vs_1div_equiv` | `|f_1div - f_fp| <= ((b - 1) * |y - x|) / (b * S) + max((S - 1)/S, (b - 1)/b)` | `unsat` (proved in `D`) |
| `B5_u64_intermediates_fit` | `a*S`, `(S-w)*x + w*y`, `(b-a)*x + a*y <= 2^64 - 1` | `unsat` (proved in `D`) |

### 2. Negative results and refuted naive bounds (canonical `sat` witnesses, Z3-verified & replayed in `Fraction`)

To ensure cross-environment byte-identical receipts regardless of platform-specific Z3 model selection, each negative check runs **two** Z3 queries: (1) an unconstrained `sat` query proving existence over `D` without serializing the solver-chosen model, and (2) a pinned query verifying a fixed minimal canonical tuple satisfies the exact SMT predicate, followed by independent Python `fractions.Fraction` replay.

| ID | Refuted / negative claim | Canonical witness in `D` |
| --- | --- | --- |
| `N1_naive_one_unit_bound_false` | `|f_Q - f_fp| <= 1` everywhere | `x=0, y=2000002, a=1, b=3` → `w=333333`, `f_fp=666666`, `f_Q=2000002/3`, err `= 4/3` (`|err| > 1`) |
| `N2_one_sided_floor_false` | `f_fp <= f_Q` always (double floor) | `x=1500002, y=0, a=2, b=3` → `w=666666`, `f_fp=500001 > f_Q=1500002/3`, err `= -1/3` |
| `N3_scale_collapse_b_gt_S` | Positive step `a > 0` makes zero progress when `b > S` | `x=0, y=1, a=1, b=1000001` → `w=0`, `f_fp=0 < f_Q=1/1000001` |
| `N4_second_stage_tail_necessary` | Dropping `(S - 1)/S` from `B2_upper` when `y >= x` | `x=0, y=1, a=1, b=2` → `w=500000`, `f_fp=0`, err `= 1/2 > 1/2000000` |

### 3. Exhaustive finite check (small grid only — NOT a proof over `D`)

`S = 100`, `x, y ∈ {0, 1, 7, 100}`, `b ∈ [1, 10]`, `a ∈ [0, b]` (**1,040 tuples**):
- `B2` / `B4` violations: **0 / 0**
- Overestimates (`f_fp > f_Q`): **36**
- Errors `> 1` unit: **12**
- Worst observed error: `5/3` (at `x=7, y=100, a=8, b=9`, `B2 = 109/60`, error/bound ratio `0.917431`)
- Maximum observed error/bound ratio across grid: **`0.970874`**

### 4. Sampled tests (empirical spot-checks only — NOT universal bounds)

Deterministic `SplitMix64(20261224)`, **2,000 tuples** (25% uniform, 25% high-contrast endpoints, 25% small-`b` ratios, 25% `b > S` scale-collapse):
- `B2` / `B4` violations: **0 / 0**
- Overestimates (`f_fp > f_Q`): **887 / 2,000**
- Errors `> 1` unit: **1,761 / 2,000**
- Scale-collapse hits (`b > S, a > 0, w == 0`): **137**
- Worst observed error: `901891091/903964` (`≈ 997.7069`, at `x=650, y=999999211, a=370571, b=903964`, `B2 = 904865662293279/903964000000`, error/bound ratio `0.996713`)
- Maximum observed error/bound ratio across samples: **`0.999994`** — showing `B2` is nearly tight in `D`

### 5. Unproved / out-of-scope items

- `U1_unbounded_general_S`: no general theorem over arbitrary symbolic `S` or unbounded integers.
- `U2_compiled_vm_equivalence`: no compiled sBPF, Solana VM, or Clarity bytecode equivalence theorem.

## Limitations

- All results apply solely to the synthetic integer kernel and fixed domain `D` (`S = 10^6`).
- Checker-verified bounds trust `z3-solver==5.5.0` and the exact integer floor-division encoding.
- Two-stage floor division grows error linearly with `|y - x| / S`; contracts requiring `< 1`-unit precision should prefer a single widened division (`f_1div`, bounded by `(b - 1)/b < 1` per `B1`) where overflow-safe.
- Exhaustive small-grid and `SplitMix64` sampled runs are strictly separated from universal Z3 bounds and cannot substitute for proofs.

## Independent review and AI disclosure

- **Independent review:** pending (`EVIDENCE.json` records `independent_review.status = "pending"`).
- **AI contribution disclosure:** Prepared with AI coding assistance on 2026-12-24 (drafting `kernel_check.py`, `EVIDENCE.json`, and `README.md`, and running local verification). Commits carry `Signed-off-by`; independent maintainer review and clean-checkout reproduction remain separate.
