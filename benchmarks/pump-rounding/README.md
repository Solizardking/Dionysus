# PUMP-01 · Where a quote changes by one unit

For [issue #648](https://github.com/Solizardking/Crust/issues/648), this study
compares three Pump quote helpers. [quote.crust](quote.crust) reproduces
their arithmetic on independent fictional snapshots. No accounts, state
changes, network services or trades enter the experiment.

**An exact target buy can cost an extra unit even when the division is exact.**
Take 12 virtual tokens, 8 virtual quote units, 8 tokens remaining and no
fees. The three adjacent requests below are in [results.csv](results.csv).

| Target | Numerator / divisor | Floor | Remainder | SDK 4.1.0 | Crust |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 24 / 9 | 2 | 6 | 3 | 3 |
| 4 | 32 / 8 | 4 | 0 | 5 | 5 |
| 5 | 40 / 7 | 5 | 5 | 6 | 6 |

A ceiling would return 4 in the middle row. With one basis point each
for protocol and creator, the two fees on 5 each round up to 1, so the
answer becomes **7**. Combining the rates before rounding would give 6.

## Reproduce from the repository root

The default replay uses Python's standard library and this repository.
It verifies the CSV bytes and all [receipt](receipt.json) fields except the
extended sweep. The full run verifies both files byte for byte.
Run the commands with the benchmark directory present at the compiler
revision below, or at this contribution's commit.

```sh
python -B -m compiler check benchmarks/pump-rounding/quote.crust
python -B benchmarks/pump-rounding/replay.py
python -B benchmarks/pump-rounding/test_rounding.py -v
```

For the full comparison, put the three unmodified npm tarballs listed
below in a local directory named `refs` beside the repo.
No install or package scripts are needed. With Node, rustc and Lean on PATH, run

```sh
python -B benchmarks/pump-rounding/replay.py --sdk-dir ../refs --compiled --full
```

The flags work separately. `--full` adds the sweep, `--compiled` runs
the two generated targets and `--sdk-dir` adds the SDKs. Only deliberate
regeneration needs `--write`, which requires all three flags. The Rust
driver invokes `rustc --edition=2021 -O -Dwarnings`. Lean runs the generated checked
model with `lean --run`. Both read the same seven decimal fields per line.

## What was measured

| Offline evidence | Rows | Observations |
| --- | ---: | --- |
| Crust interpreter, generated Python, compiled host Rust, evaluated Lean model | 96 each | 79 numeric agreements (27 budget, 27 target, 25 sell), 8 checked traps, 9 domain refusals |
| Selected SDK arithmetic vs unbounded reference | 87 per version | 87 equal, including the 8 outside checked arithmetic |
| Extended sweep, all four checked paths plus both SDKs | 66,750 | 62,210 numeric matches, 4,540 expected traps, both SDKs agreed with all unbounded answers |
| In-memory edits to the Crust source | 10 | Every edit changed at least one observed outcome |

Counts describe this run. Traps and domain refusals are excluded from the
79 numeric matches. The separate sweep includes 64,350
small cases and 2,400 wide samples from Python Random with seed 648.
It may overlap the CSV. The sweep stores input and result digests in
generator order. The SDK stream omits domain refusals.
The Lean run evaluates examples. No universal proof, chain bytecode test,
compute measurement, production compatibility or partnership is claimed.

[corpus.py](corpus.py) holds the exact product `K = t*q` fixed and uses
Python fractions to compute the change in a virtual reserve. For example,
a target buy uses `K/(t-a) - q`. The Crust path computes the quotient of
`a*q` by `t-a` directly. For numeric matches the CSV gives both quotients, the reference
remainder and a residual derived from the observed quotient with unbounded
integers. Both intermediate stages are checked even when a cap masks a difference.

[replay.py](replay.py) checks every enabled output against that row. The
`exact_model` column is also the expected raw SDK output on non-domain
rows. The `interpreter` column gives the expected host Rust and Lean outputs.
Blank stage cells indicate an omitted comparison. Receipt hashes use UTF-8
with LF, one space-delimited input row or one output per line, in CSV order.
Generated source hashes exclude the test drivers. The receipt pins the
loaded compiler files, typed IR, harness, inputs and expected streams.

## Rounding and boundaries

Each tuple is `(side, t, q, r, x, p, c)`. The virtual reserves `t` and `q`
set the price, while `r` is the remaining real-token inventory in the
fictional snapshot. All amounts are unsigned base units. Rates `p` and
`c` are effective protocol and creator basis points. Let
`F(v) = ceil(v*p/10000) + ceil(v*c/10000)`. A zero request returns zero
after admission. For a positive request the rules are

| Side | Input to curve `a` | Integer quotient `z` | Returned amount |
| --- | --- | --- | --- |
| 0 · quote budget | floor((x−1)·10000/(10000+p+c)) | floor(a·t/(q+a)) | min(z,r) tokens |
| 1 · token target | min(x,r) | floor(a·q/(t−a)) | z+1+F(z+1) quote units |
| 2 · tokens sold | x | floor(a·q/(t+a)) | z−F(z) quote units |

- **Two floors.** With `t=300, q=200, r=200, p=75, c=25`, budgets 101,
  102, 103 and 104 yield adjusted inputs 99, 100, 100 and 101. The outputs
  are 99, 100, 100 and 100. The first plateau occurs before curve division.
  The next occurs in the division itself.
- **Inventory.** In `cap/0/25`, 24 adjusted units would yield 9 tokens.
  Only 8 remain. Target buys instead cap the request before pricing. The
  [public lifecycle description](https://github.com/pump-fun/pump-public-docs/blob/e244b35ba70864c029411e81ed1bbd4dee4d2926/docs/PUMP_PROGRAM_README.md#L145-L158)
  links completion to inventory reaching zero. These are separate snapshots,
  with no simulated settlement, migration or subsequent order.
- **Separate ceilings.** In `fee/20004` and `fee/20005` the gross quote
  increases from 10000 to 10001. Each fee increases from 1 to 2. The net
  result drops from 9998 to 9997.

The harness requires seven u64 inputs, calls `admitted` first and calls
`quote` only on success. Require a known side, `0 < r < t`, positive `q`
and `p+c <= 10000`. This is a chosen domain. The SDK can return zero for
some states excluded here. With widened multiplication, checked u64
arithmetic still refuses two divisor sums, one quotient, one increment,
one fee sum, one final addition and two negative payouts. The reason in
the CSV identifies the first out-of-range stage in the reference. The
checked targets signal a trap without distinguishing reasons.

## Pins and limits

- Crust [6e7068d](https://github.com/Solizardking/Crust/tree/6e7068db9862c57ecee50b96dd6b78a6b672e5bb/compiler),
  compiler tree `c8152a5c2c660a5be1d07236c2960c6a608246ef`, Apache-2.0.
  Windows x86-64, Python 3.11.9, Node 24.14.1, Rust 1.101.0
  (`4fe83d837`, GNU target), Lean 4.36.0 (`611c117bf`).
- The [pinned documentation](https://github.com/pump-fun/pump-public-docs/blob/e244b35ba70864c029411e81ed1bbd4dee4d2926/README.md#L165)
  identifies 4.1.0. Cited only, no license file found at that revision.
  The arithmetic reference is the published SDK. 4.3.2 is an additional
  comparison. The npm packages below declare MIT. No vendor code is included.

| npm archive | Registry gitHead |
| --- | --- |
| [pump-sdk-4.1.0.tgz](https://registry.npmjs.org/@pump-fun/pump-sdk/-/pump-sdk-4.1.0.tgz) | `b1a02a5ca87b4a7f3715a3cb921e503e1c2b3a66` |
| [pump-sdk-4.3.2.tgz](https://registry.npmjs.org/@pump-fun/pump-sdk/-/pump-sdk-4.3.2.tgz) | `cd1906134e479866d76e46e54bff9db5584a202f` |
| [bn.js-5.2.2.tgz](https://registry.npmjs.org/bn.js/-/bn.js-5.2.2.tgz) | `6db7c3818569423b94ebcf2bdff90fcfb9c47f6d` |

[sdk.py](sdk.py) verifies archive SHA-256 before selecting the exact source
ranges listed there. It runs only the three classic helpers and dependencies
in a temporary Node process, with a marker for a present creator, an existing
curve, fixed global rates, null fee config and no transfer fees. No address
or RPC client is needed. Excluded are rate discovery, token decimals,
creator overrides, tax and transfer schedules, signed reserves, v3 routing,
graduation and pool behavior. Model and host checks are author-reported.

**Review note.** The most useful upstream regression cases would be an exact
target division and the split-fee boundary. Each distinguishes two plausible
implementations with a single unit. No upstream outreach has been made.

OpenAI Codex assisted with source, fixtures, comparison, tests and reporting.
