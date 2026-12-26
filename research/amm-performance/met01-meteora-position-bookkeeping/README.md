# MET-01 (#652): Meteora synthetic liquidity-position bookkeeping

Offline, synthetic comparison of ordinary DLMM liquidity-position accounting
against pinned public documentation. Fictional positions only: no real
accounts, transactions, signing, broadcasting, funds, deployment, live API
testing, or partnership/production-compatibility claim.

## Pinned references

- Meteora DLMM formulas documentation,
  https://docs.meteora.ag/core-products/dlmm/formulas (accessed 2026-12-26;
  describes program release 0.13.1 behavior). Formulas paraphrased below;
  no documentation text or code copied. Documentation license not stated
  on the page, so nothing is reproduced verbatim.
- Meteora DLMM dynamic positions documentation,
  https://docs.meteora.ag/core-products/dlmm/dynamic-positions
  (accessed 2026-12-26): inclusive bin range, 70-bin default position
  width, 1,400-bin maximum, per-bin liquidity shares.
- Crust compiler/interpreter pinned at
  6e7068db9862c57ecee50b96dd6b78a6b672e5bb (Solizardking/Crust main,
  2026-12-25). Model executed with `compiler.interp` at that revision.

## What is modeled (position_bookkeeping.crust, original native Crust)

- `liquidity_value`: bin liquidity `L = P*x + y`, price as exact rational,
  x term floored.
- `mint_shares`: empty bin share = `L_in`; otherwise
  `floor(L_in * existing_supply / L_bin)`.
- `withdraw_amount`: pro-rata `floor(share_removed * bin_amount / supply)`.
- `pending_fee`: scaled analogue of
  `floor(floor(share/2^64) * accumulator_delta / 2^64)`.
- `minimum_liquidity_ok`: 0.13.1 rule, share is 0 or at least the minimum;
  whole-share withdrawal always allowed.
- `position_width`: inclusive bin count `upper - lower + 1`.
- `bin_array_slot`: offset mod 70 (70 bins per bin array / default position).

`reference.py` is an independent exact-`Fraction` implementation written
from the same documented formulas; `test_met01.py` runs the Crust model in
the real parser/typechecker/interpreter and compares every fixture
(50 cases in `results.txt`), plus conservation properties (minted shares
never redeem above the deposit; two positions' withdrawals never exceed
the bin amount), a two-positions-one-bin scenario, and negative controls
(ceiling minting, exclusive width, rounded-up withdrawal all differ).

## Reproduce

From the repository root, with this directory at
`research/amm-performance/met01-meteora-position-bookkeeping/`:

    python3 research/amm-performance/met01-meteora-position-bookkeeping/reference.py
    python3 research/amm-performance/met01-meteora-position-bookkeeping/test_met01.py

Expected: reference output matches `results.txt`; 6 tests, OK
(`test-run1.txt` / `test-run2.txt`, two identical runs, timing normalized).

## Limitations (named)

- Scaled units: real DLMM shares, the Q64.64 price and the 2^64
  `MINIMUM_LIQUIDITY` exceed Crust's u64 model type (interpreter types are
  bool/str/u64 at the pinned revision), so fixtures use scaled-down units.
  Formulas and floor-rounding direction are preserved; absolute magnitudes
  are not production values.
- Overflow boundary: `mint_shares(10^12, 10^12, 10^12)` traps with u64
  overflow in the model where the real program's wider intermediates would
  not (covered by `test_u64_overflow_boundary`). Fixtures keep products
  below 2^64.
- Signed bin IDs are offset-encoded; the signed `floor(bin_id/70)`
  bin-array index for negative IDs is not modeled, only the slot within a
  70-bin array.
- Not modeled: composition fee, dynamic/variable fees, volatility
  accumulator, fee/reward accumulator wrapping at u128::MAX, limit orders,
  liquidity mining, position extension beyond 70 bins, rent, and any
  on-chain account layout. This is a model-level accounting comparison,
  not compiled-program or deployed-program evidence.

## Disclosure

AI assistance was used to prepare this research package; all results were
produced by running the commands above. Commits carry DCO Signed-off-by.
