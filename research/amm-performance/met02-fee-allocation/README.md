# MET-02 · Meteora synthetic fee allocation conformance

Refs #653. Activated for @GalleylaCryptoCurrancy on 2026-12-26 (0.25 SOL,
deadline January 6, 2027). Offline and synthetic only: fictional integer
records, no real accounts, transactions, signing, broadcasting, funds,
deployment, live API testing, or partnership/production-compatibility claim.

## Problem

The AMM ecosystem lane ([`../ecosystem.md`](../ecosystem.md)) asks whether
Crust can express a documented external fee-allocation rule exactly —
including who keeps each rounding remainder — and prove conservation
(parts sum exactly to the whole) against a separate integer reference,
instead of asserting compatibility from a prose description.

## Solution

`fee_allocation.crust` is original native Crust source modelling the
"Fee Split" arithmetic published on the Meteora DLMM formulas page
(<https://docs.meteora.ag/core-products/dlmm/formulas>, retrieved
2026-12-26; documentation only — no Meteora code or text copied, only the
published arithmetic rules re-implemented):

| Rule | Formula | Remainder owner |
| --- | --- | --- |
| Protocol fee | `floor(trading fee × protocol share bps / 10,000)` | — |
| LP fee | `trading fee − protocol fee` | LP keeps the rounding remainder |
| Host fee | `floor(protocol fee × 2,000 / 10,000)` (`HOST_FEE_BPS`) | — |
| Protocol remainder | `protocol fee − host fee` | Protocol treasury |
| Total MM fee | `ceil(trading fee × MM amount in / total amount in)` | Rounding favors MM |
| Total limit-order fee | `trading fee − total MM fee` | — |
| Limit-order participant | `floor(limit-order fee × 5,000 / 10,000)` (`LIMIT_ORDER_FEE_SHARE`) | — |
| Limit-order protocol | `limit-order fee − participant` | Protocol |
| Host on limit order | `min(floor(floor(LO fee × share / 10,000) × 2,000 / 10,000), LO protocol fee)` | Capped at LO protocol fee |
| Mixed host / remainder | documented sums of the above | Conservation identity below |

Documented share values covered: standard pool `1,000` bps, launch pool
`2,000` bps, maximum `2,500` bps (asserted in the Crust source).
A generic per-position credit (`position_fee_floor`, rounded down when
credited) checks multi-recipient conservation with the undistributed
dust reported explicitly, never silently assigned.

`reference.py` is a separate implementation of the same published rules
using exact rational arithmetic (`fractions.Fraction`) with explicit
floor/ceil — a different method from the Crust integer
multiply-then-divide, so agreement cross-checks rounding direction and
remainder ownership.

## Files

| File | Content |
| --- | --- |
| `fee_allocation.crust` | Original native Crust fee-split functions |
| `reference.py` | Independent Fraction-based integer reference |
| `fixtures.json` | Deterministic fictional fixtures (seed `65320261226`) |
| `compare.py` | Compiles the Crust source, compares every fixture, checks conservation + expected traps, spot-checks the interpreter |
| `test_met02.py` | Hand-computed reference checks |
| `results.json` / `receipt.json` | Counts, status, SHA-256 hashes, pinned reference |

## Reproduce

From the repository root:

```bash
./crust check research/amm-performance/met02-fee-allocation/fee_allocation.crust
python3 research/amm-performance/met02-fee-allocation/test_met02.py
python3 research/amm-performance/met02-fee-allocation/compare.py
```

## Results

Verified locally 2026-12-26 against Crust checkout
`6e54092e6e7d04093d037cd26f080f7cb985ee29` (Python 3.12.3):

- `./crust check .../fee_allocation.crust` → `ok`
- `test_met02.py` → 6/6 hand-computed checks pass
- `compare.py` → **status: pass, failures: []** — 198 MM-split +
  53 host-split + 258 mixed-split + 50 position cases compared exactly
  against the independent reference, 4 expected traps outside the
  supported domain, 7 interpreter (`crust eval`) spot-checks matching
  the compiled output; max position dust 4 (within bound).
  Full counts in `results.json`, SHA-256 hashes in `receipt.json`.

Conservation identities checked on every fixture:
`LP fee + protocol remainder + host fee = trading fee` (MM-only) and
`MM LP fee + limit-order participant fee + protocol remainder + host fee
= trading fee` (mixed), plus `sum(position credits) + dust = total`
with `0 ≤ dust < number of positions`.

## Limitations

- Model-level arithmetic only. This is not a proof about any deployed
  Meteora program, and no compatibility with production is claimed.
- The documented release-0.13.1 edge cases (trading fee takes the whole
  input; a bin fills no limit order) are named in the formulas page but
  are **not** modelled here; the core split formulas above are.
- Supported domain: protocol share ≤ 2,500 bps and every intermediate
  product fits `u64`. Outside that domain the Crust checked arithmetic
  traps (verified as expected traps in `fixtures.json`) instead of
  wrapping; the Python reference uses unbounded integers, so those
  inputs are reported as unsupported rather than forced to match.
- Fee-per-token accumulators, bin pricing, variable/base fee rates, and
  collect-fee modes are out of scope for this slot.
- Testing over deterministic fixtures is evidence, not a formal proof.

## Disclosure

AI assistance was used for research, drafting, and code. All results
were reproduced and verified locally before submission. Signed-off
(DCO) commit.
