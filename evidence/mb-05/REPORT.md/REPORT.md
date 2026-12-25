# MB-05 — Adversarial model-vs-program search: Lever prediction program

**Bounty:** Crust issue #422 (MB-05), one slot, 0.25 SOL
**Contributor:** Bob Ashford (@BobAshfordWorks)
**Question:** Where do the model and the compiled program disagree?

## Verdict

**One genuine divergence was found** — a boundary observation on an input
outside the program's admitted envelope (Finding F1). Inside the admitted
envelope (collateral within the open-enforced [1,000,000, 1,000,000,000]
range, real oracle prices), the search found **no divergence**: 2,945
traces / 21,241 compared instructions in the canonical final-harness
dataset; 6,045 traces / 45,558 compared instructions across all runs
including preliminary batches. Every instruction was executed against
BOTH the compiled program in LiteSVM and an independent Python oracle
port of the Lean ledger model; accept/reject class, the full canonical
projection, and the hard invariants (conservation, at-most-once close,
per-market counters) were compared after **every** instruction.
All results below are **compiled-program tests** unless stated otherwise.

## Finding F1 — zero-collateral position: settle errors, model closes

**Statement.** For a stored position with `collateral == 0`, a
`settle_position` call inside the settlement window whose oracle sample
is valid makes the compiled program **error**, while the model **closes**
the position with zero amounts (payout 0, fees 0, position removed,
closing counted).

**Program evidence** (LiteSVM log, measured directly):

```
AnchorError thrown in programs/leveraged-prediction/src/math.rs:166.
Error Code: InvalidAmount. Error Number: 6000.
Error Message: amount must be non-zero.
```

`calculate_settlement` (math.rs:158–167) requires
`collateral > 0 && entry_price > 0 && settle_price > 0`. The Lean
ledger's `close` has no amount guard: it closes a zero-collateral
position with zero amounts. The error repeats on every settle retry
inside the window; the position is **not** stuck — the settle refund
branch (at/after expiry+10, which does not call `calculate_settlement`)
and `rescue_position` (at/after expiry+60) both close it, and both agree
with the model (directed traces D07-rescue and D07-refund-branch pass).

**Minimal reproducer** (`d07-shrunk.json`, submitted alongside this
report; the shrinker with a signature-preserving predicate confirmed no
op or placement can be removed; clean-room replay in a fresh process
reproduced it, exit code 1 measured directly, unpiped):

1. Place one position: nonce 0, collateral **0**, entry_price
   100,000,000, expires_at 1,000,010, direction Up, task_salt `09`×32;
   pool 100,000,000,000.
2. `at(1,000,011)`; set oracle sample price=101,000,000,
   publish_time=1,000,010 (fresh, in-window).
3. `settle_position(nonce=0, salt)` → program: error `InvalidAmount`;
   model: close (all amounts 0).

**Classification.** *Boundary observation — outside the admitted
envelope; not a funds-at-risk mismatch, not documented model
permissiveness.*

- The state is **unreachable through `open_position`** at the pinned
  revision: open enforces `require_collateral_bounds` with
  MIN_POSITION_COLLATERAL = 1,000,000 (math.rs:90–92; its own unit test
  is named `collateral_bounds_are_inclusive_and_reject_zero`). The
  position existed only in byte-constructed state — the established
  MB-05 pattern for reaching the settle/rescue handlers.
- No value moves under either semantics (every amount is 0), and the
  position remains closable by two other paths that agree with the
  model.
- It is nevertheless a real behavioural disagreement between the model
  as written (whose `close` is total over Nat collateral, including 0)
  and the compiled handlers, in a region the model's own open-side
  `Admitted` predicate does not exclude either. It is reported so the
  maintainer can decide whether the model's domain should state
  `collateral > 0` explicitly.

### Related analysis corner — `entry_price == 0` (analysis only, not a trace)

The same `math.rs:166` guard also requires `entry_price > 0`. Probed
one-off (not run as a pass/fail trace): a placed position with
entry_price 0 settled in-window → program errors `InvalidAmount`
identically. The Python oracle port cannot represent the model here —
the Lean magnitude form divides by `entry`, and Lean's Nat division by
zero is 0 by convention, so the Lean model would compute a zero
magnitude where the Rust formula is undefined. Entry price 0 is
likewise unreachable via open (positions record a live oracle sample,
and samples with price ≤ 0 never qualify). Recorded under limits, not
findings.

## What agreed — the negative result inside the envelope

Across the canonical dataset, model and compiled program agreed on the
class and the full post-state of every compared instruction except F1's
single directed trace, including:

- **Settlement arithmetic at the boundaries** — 320 window settles whose
  amounts were computed and compared exactly: 134 profit wins, 60
  breakevens (raw = 0 → payout = collateral), 57 partial losses, 69
  total losses (payout 0, position still closes), 67 cap-capped
  (raw > 5×collateral), 16 cap-exact (raw = 5×collateral), plus the
  directed fee ladder (gross ∈ {9, 10, 11, 49, 50, 51, 99, 100, 101,
  499, 500, 501} — fee floor and protocol-fee floor crossings) and cap
  deltas {499,999 / 500,000 / 500,001 / 2,000,000} at entry 10⁸,
  entry = 1 and entry = 2⁶² extremes, and Down-direction
  win/partial/total-loss. (The oracle's arithmetic was separately
  validated against the repo's own checker on the full 56,832-case
  grid — 56,832/56,832 agreement.)
- **Refund paths** — 4,636 refund closes (settle at/after expiry+10 and
  rescues at/after expiry+60), full collateral every time.
- **Payout destination split** — 2,397 closes paying the user account,
  2,206 paying the payout escrow (wrong-mint worlds and all rescues);
  amounts identical, only the destination differs, as modelled.
- **swap_remove list behaviour** — 2,848 closes of a position that was
  not the last entry of its owner's vec, including closes of the entry
  swapped into the vacated slot and positions spanning two markets in
  one vec: position sets, counters and balances matched after every
  step; no order dependence observed.
- **At-most-once under repetition/interleaving** — 1,991 repeat
  settle/rescue calls against already-closed positions (both orders,
  cross-user, cross-market): all no-ops, closings never exceeded 1.
- **Time gates at their exact edges** — settle at expiry−1 / expiry /
  window / expiry+10 / beyond (8,612 gate-region ops); rescue at
  expiry+59 (error `RescueTooEarly`), +60, +61 (223 / 292 / 375 hits in
  the canonical tags); oracle publish edges (before/at/in-window/
  at-refund_at/future/stale) and sample-validity mutations (confidence
  boundary at conf·10⁴ = price, exponent mismatch → error
  `OracleExponentMismatch`, posted_slot 0, partial verification).
- **Insufficient-pool surface** — 282 ops where payout+fee exceeded the
  pool: the program errors (token transfer fails, whole instruction
  fails, state unchanged) where the Lean `close` silently no-ops — same
  end state on both sides in every case, including the exact-boundary
  pair (pool = payout+fee closes and drains to 0; pool = payout+fee−1
  errors). This is a documented surface difference in accept/reject
  behaviour, not in resulting state.
- **Error reasons** — every predicted error's reason string
  (`InvalidSettlementTrigger`, `RescueTooEarly`, `insufficient funds`,
  `InvalidOraclePrice`, `OracleExponentMismatch`, `InvalidAmount`)
  appeared verbatim in the program logs.

Hard invariants (conservation, at-most-once, per-market
open_collateral/active counters) held on the model side at every step.
The `backing` invariant (6 × open collateral ≤ pool) was violated at
5,562 compared steps, **by construction**: placements bypass the
open-time `Admitted` solvency check, and one configuration deliberately
underfunds the pool. It is reported as an observation per the oracle's
own documentation, not a divergence — at every such step the program
and model projections were identical.

## Harness artifacts found and fixed during the campaign

Two candidate divergences raised by the harness were proven to be
harness artifacts, not program behaviour; the affected batches were
re-run clean after each fix:

- **A1 — empty-market projection artifact.** The model only created a
  `MarketState` for markets holding a position; the world always
  constructs both market accounts. Fix: the model pre-creates every
  configured market.
- **A2 — unwritten oracle account.** Settles in a market whose oracle
  account had never been written: LiteSVM serves a default
  system-program-owned account, the program's owner check rejects it
  (`InvalidOraclePrice`), while the model's "no sample" path predicted
  a no-op. On-chain the market's feed account always exists, so the
  state is unreachable. Fix: both world adapters initialise every
  market's oracle account with a stale baseline sample.
- **A3 — coverage-tagging bug** in the campaign runner (tagging only —
  the comparison engine was unaffected); fixed before the final runs,
  and amount comparisons re-driven (78 → 320 exact-compared settles).
- **A4 — shrinker predicate** strengthened to require a matching
  failure signature, so a shrunk trace reproduces the *same*
  divergence, not any failure.

## Exact revisions, tools, hashes

- Program under test: Lever at pin
  `18d3d8dfddd5ce41c7e147033d9b953b9cdd6132` (checkout verified clean
  at the pin after the campaign).
- Compiled program: `leveraged_prediction.so`, built via the repo's
  `run-sbf-evidence.sh` route, SHA-256
  `21d4368d2d3681c87f83d00b506da2067c2a36f156806cec623b38dc0be2ac5c`
  (715,920 bytes; hash re-verified after the campaign).
- Oracle validation grid: the repo's published checker cases,
  56,832/56,832 agreement.
- Tools: rustc 1.97.1 (8bab26f4f), cargo 1.97.1 (c980f4866),
  solana-cargo-build-sbf 3.1.8, platform-tools v1.52, Python 3.12.3,
  solders 0.29.0.
- Replay: place `d07-shrunk.json` with the campaign harness and run
  the replay command recorded in the trace header; expected result is
  program error `InvalidAmount` vs model close, exit code 1.

## Assumptions (outside every result here)

The oracle, token custody, the delegated runtime, and the scheduler
are outside every proof and test in this submission and are stated as
assumptions, per the issue. All work was offline with synthetic
accounts and values — no real wallets, keys, funds, live markets, or
deployment.

## What was not checked

- The open path on the compiled program beyond state construction
  (positions were placed in constructed state to reach the
  settle/refund/rescue handlers, per the established MB-05
  pattern).
- Share pricing.
- Per-market insufficiency interactions inside multi-market runs
  (insufficiency was proven in single-market and exact-boundary
  configurations).
- The `entry_price == 0` model convention (analysis only, §F1 corner).
- The real scheduler and rollup.

## AI assistance disclosure

This work was performed by Bob Ashford, an AI-assisted independent
operator. AI assistance was used throughout (harness implementation,
campaign execution, and this report's drafting); every load-bearing
number was measured directly from the compiled program or the oracle,
and the reproducer was confirmed in a clean-room replay. The payer
reproduces everything — this report is written to survive that.

## Sign-off

Submitted by Bob Ashford (@BobAshfordWorks) for MB-05 (Crust #422),
2026-12-25. I stand behind every figure in this report; any figure that
fails to reproduce is mine to correct.

— Bob Ashford · bobashfordworks.github.io
