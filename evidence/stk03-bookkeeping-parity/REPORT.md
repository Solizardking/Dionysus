# STK-03 — Local stake bookkeeping accounting parity

Offline, synthetic, nonfinancial only. Fictional integer units; no real
stake, account access, funds, deployment, or signing. Independent Python
reference model checked against the semantics of the pinned native model
`research/crust-stake/stake_model.crust`. AI assistance disclosed: this
evidence was prepared with AI help and reviewed before submission.

## Pins

- Crust checkout HEAD at build: `79be3203626ea26ce7e49b5c08194f75b02b8ada`
- `stake_model.crust` SHA-256:
  `69c52bc3137a20bc1f7f1ae5ac92217f13857307c5e27ec6919c1ef4c7e322e4`
  (matches `source_sha256` in pinned `stake_model.proof.json`)
- Pinned compiler per research README: Crust 0.1.0, source revision
  `70cb54b6d86a9ab56465de844a9b5a422a8e7ef7`, Z3 5.5.0; pinned proof
  receipt: 10/10 rules proved, ELF 1,704 bytes, ELF SHA-256
  `a345411dfc02d1cc5db6bcab27114fe87e3085a061e05314cd90a3c7a5ffe952`
- Python 3.12.3

## Semantics mapping (stake_model.crust -> reference.py)

| Native model | Reference |
|---|---|
| `StakeRecord{owner,total,delegated}`, `delegated<=total`, owner immutable | `Record(owner,total,delegated)`, same invariants asserted |
| `open(owner,total)`, `delegated==0` | `Record(owner,total)`, `delegated=0` |
| `delegate_units`: owner-only, `units>0`, `units<=total-delegated` | `delegate`: identical guards |
| `release_units`: owner-only, `units>0`, `units<=delegated` | `release`: identical guards |
| total immutable in both instructions | total never mutated; asserted in tests |
| free is derived (`total-delegated`) | `free` property, `free+delegated=total` asserted |

Owner is modelled as an opaque ID (abstraction of the native `key` type);
wrong-owner rejection is tested explicitly.

## Results (expected = actual in every case)

- Exhaustive transitions: **8,364 cases** (totals 0..16, every reachable
  delegated value, both ops, owner + wrong owner, units 0..total+2):
  1,632 accepted, 6,732 rejected, 0 mismatches.
- Exhaustive sequences: **1,120,000 sequences** (depth 4, totals 0..6,
  units 0..4, both actors), 597,387 accepted ops, 0 mismatches.
- Seeded random sequences: 50,000 trials (seed 20261225), 61,514 accepted
  ops, 0 mismatches. Totals include 0, 1, 10^6 and u64-max.
- Rejected operations leave state unchanged in every case (asserted).

## Boundaries

| Case | Result |
|---|---|
| total=0, delegate 1 | rejected |
| units=0 delegate / release | rejected |
| exact-capacity delegate (10/10) | accepted, free=0 |
| over-delegate by 1 | rejected |
| partial release then re-delegate freed units | accepted, back to full |
| over-release by 1 | rejected |
| wrong owner delegate / release | rejected |
| u64-max total, delegate all | accepted, free=0 |
| u64-max full, delegate 1 more | rejected |
| u64-max release all | accepted, delegated=0 |
| negative units | rejected (Python-side guard) |

Overflow: a valid delegate satisfies `delegated+units<=total<=2^64-1`, so
no u64 overflow is reachable through valid operations; invalid operations
reject before arithmetic.

## Negative controls (all caught)

Broken variants compared against the independent expectation, each caught
with an exact counterexample in the output: delegate with no bound check,
release without debiting, wrong-owner allowed, zero-units allowed.

## Native model

`bookkeeping.crust` is an original model mirroring the same semantics
(holder/capacity/allocated, start/allocate/deallocate). It was compiled
and proved with the pinned compiler (revision
`70cb54b6d86a9ab56465de844a9b5a422a8e7ef7`, Crust 0.1.0, Z3 5.5.0),
run sandboxed with no network and an isolated venv:

- Gate 1 — pinned `stake_model.crust` recompiled: **10/10 rules proved**,
  ELF 1,704 bytes, ELF SHA-256
  `a345411dfc02d1cc5db6bcab27114fe87e3085a061e05314cd90a3c7a5ffe952`,
  byte-identical to the pinned `stake_model.proof.json` receipt
  (only the `seconds` field differs).
- Gate 2 — `bookkeeping.crust` compiled: **10/10 rules proved**, ELF
  1,704 bytes, ELF SHA-256
  `23671877e58f12217b2e86710c0f2bd8ad58cecff669ec48ffa434b2dae3ed2a`,
  source SHA-256
  `a8e08e50c6b23e07e604bd0fb19797d701475b892ac14a3f4959c2cc9c47e779`.
  Full receipt: `stk03_bookkeeping.proof.json` (80 byte paths,
  1,316 Z3 queries, status `proved`).

Reproduce, from a pinned compiler checkout:

    python3 -m venv .venv
    .venv/bin/pip install z3-solver==5.5.0
    .venv/bin/python crust program bookkeeping.crust --out-dir /tmp/stk03

## Reproduce

    python3 reference.py > out.json   # stderr prints output_sha256

Canonical output SHA-256:
`71433e3acf7153a50d8572a8f459378ef816999726dd0c030b8a8ed5bed7ad6e`
Clean rerun produced byte-identical output (diff empty).

## Limitations

- Parity is against the source semantics of `stake_model.crust`; both
  native models compile and prove under the pinned compiler (above),
  but no compiled program was executed on a live runtime.
- Owner/key cryptography, epochs, rewards, validator behaviour and any
  real Stake program semantics are out of scope and not modelled.
- Exhaustive ranges are bounded as stated; u64-scale behaviour is covered
  by boundary probes plus the overflow argument, not enumeration.
