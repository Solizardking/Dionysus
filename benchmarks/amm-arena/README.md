# AMM Arena — the matched five-way AMM benchmark

A fair, independently reproducible benchmark of virtual-reserve AMM
arithmetic in native Crust, Rattle, Pinocchio, standard Solana Rust and
Anchor, frozen against the upstream Rattle benchmark at a pinned
revision. Offline synthetic research: no deployment, no signing, no
real accounts or funds.

This lane implements the Arena proposed in
[PR #632](https://github.com/Solizardking/Crust/pull/632) and belongs to
the continuous AMM performance research lane of
[PR #638](https://github.com/Solizardking/Crust/pull/638)
(`research/amm-performance`). PR #637's launchpad profiling is a
separate workload and is not Arena evidence.

## The frozen comparison

Upstream: `RattleSolana/rattlec` @ `35110d3c13d1686f3be198c75ee42656a5c41c5f`
(v0.4.0, Apache-2.0). The specification is `examples/amm.rt`: a 24-byte
pool (initialized flag, reserve x, reserve y), three-u64 instructions,
error codes 1–8 with a fixed entrypoint check order, a 0.3% fee with an
exact decomposition, u128 `mul_div` pricing with an abort contract, and
a two-syscall logging contract per successful call. The corpus is 105
AMM calls (swap before init; init at 1e12/5e12; init twice; a zero swap;
a slippage rejection; then 100 xorshift64-seed-42 swaps, all of which
must succeed). The protocol is LiteSVM 0.18.4 with mainnet features,
full signed transactions, CU from transaction metadata, and the
runner's log-accounting rule (100 per `sol_log_64_` line; max(100, len)
per message line). Everything is pinned in
[`manifest.json`](manifest.json).

## Published baselines (upstream-reported, not reproduced here)

From `benchmarks/results.json` at the pinned revision. This machine has
no Rust toolchain, so none of the four could be rebuilt or re-run; the
cells are carried as reported.

| Implementation | ELF bytes | Swap CU (mean of 100) | Without log syscalls | Init CU | Swap range |
|---|---:|---:|---:|---:|---:|
| Rattle (rattle-svm) | 7,992 | 545 | 345 | 271 | 537–560 |
| Rust (pinocchio, no_std) | 12,104 | 743 | 543 | 272 | 672–760 |
| Rust (solana-program) | 19,344 | 1,111 | 911 | 634 | 1,040–1,128 |
| Anchor | 102,616 | 2,100 | 1,800 | 2,224 | 2,030–2,118 |

**Discrepancy, carried openly:** the Arena handoff cites a later
upstream headline for Rattle of **512 CU / 7,480 bytes / 312 without log
syscalls** (range 504–527). That row does not match `results.json` at
the pinned revision (545 / 7,992 / 345, above). The manifest carries
both rows, labelled by source; neither is treated as reproduced. The
other three implementations agree between the two sources.

## The Crust candidate

* Source: [`native/examples/arena_amm.crust`](../../native/examples/arena_amm.crust)
  — kernels written from the published specification (not copied).
* Backend: [`compiler/sbpf_arena_amm.py`](../../compiler/sbpf_arena_amm.py)
  — a fixed ABI adapter in the style of `sbpf_draft_amm.py`: it owns the
  entrypoint check order (including the spec's own instruction-address
  formula, so pools with more than 24 data bytes parse correctly), the
  logging syscalls and the `mul_div` abort.
* Build: `./crust build native/examples/arena_amm.crust --target sbpf-arena-amm --out arena_amm.so`
  (deterministic: repeated builds are byte-identical).
* Size: **5,424 bytes**, sha256
  `052fec90400b4fe094b243e0648cbe7b62e322a4a53f45b44354639ce4fd922f`.

One documented adapter note: the kernels compute the fee as
`amount - muldiv(amount, 3, 1000)`. With `amount = 1000q + r`, the
spec's decomposition `3q + (3r)/1000` and `floor(3·amount/1000)` are the
same function on every u64 input; the oracle below uses the
decomposition verbatim and checks the identity on boundary and
pseudo-random probes. Arithmetic faults route to a single abort block
that logs the `mul_div` message before aborting; upstream aborts on the
same fault classes with its own panic text (the `mul_div` abort itself
is unreachable through this entrypoint — see the manifest).

## Correctness gate (passed)

[`oracle.py`](oracle.py) is an independent integer oracle written from
the spec. [`replay.py`](replay.py) runs the candidate over the frozen
corpus plus 19 boundary fixtures (check order, wrong owner, read-only
pool, short/long instructions and pool data, 25- and 32-byte pools,
unknown tags, boundary `min_out`, the u64-max abort) and compares
success/failure, error code, the `sol_log_64` numbers line and the full
post-state on every call:

**corpus 105/105, fixtures 19/19 — full agreement.**

## Local measurement (different runtime — read the label)

Measured with the VM available on this machine — LiteSVM as bundled
with solders 0.29.0 (the repo's pinned replay dependency), mainnet
features. This is **not** the frozen LiteSVM 0.18.4, and the upstream
programs were not run here, so this is not a head-to-head result.

| Implementation | Runtime | ELF bytes | Swap CU mean (min–max) | Without log syscalls | Init CU |
|---|---|---:|---:|---:|---:|
| Crust (native, sbpf-arena-amm) | LiteSVM via solders 0.29.0 | 5,424 | 401.84 (384–414) | 201.84 | 261 |

Full per-call records: [`results/crust-local-vm.json`](results/crust-local-vm.json).

The local figures sit below both published Rattle rows and the ELF is
smaller than both Rattle sizes; treat that as evidence the candidate is
competitive, pending the matched-runtime run — not as a win. The
matched LiteSVM 0.18.4 cell for Crust stays **pending** until the
frozen runner can execute here (it needs the Rust toolchain this
machine lacks).

Targets, stated as targets: beat 512 CU and 7,480 bytes on the matched
benchmark. Sub-100 was set as an owner target for the accounting figure
only — a spec-conforming swap makes two log syscalls (200 CU), so
sub-100 is arithmetically impossible for the logged figure. The local
accounting mean is 201.84: sub-100 is **not** reached. Profiling shows
the generic 128-bit `mul_div` lowering is about half the non-log cost
(early-exit calls cost 41–45 CU; a small-quote slippage call 94 non-log;
full swaps ~202 non-log); a quotient-bounded specialized divider is the
identified next step and was not attempted here, because the lowering is
shared compiler machinery and even an optimistic divider leaves the
entrypoint, guards and logging tail near 100.

## Reproduce

```console
python3 -m venv /tmp/arena-venv
/tmp/arena-venv/bin/pip install solders==0.29.0
PYTHONPATH=. /tmp/arena-venv/bin/python benchmarks/amm-arena/oracle.py
PYTHONPATH=. /tmp/arena-venv/bin/python benchmarks/amm-arena/replay.py \
    --receipt benchmarks/amm-arena/results/crust-local-vm.json
```

## Not this table

Two neighbouring results use different corpora and interfaces and must
not be mixed with the Arena numbers:

* **802 synthetic swaps, same VM** (LiteSVM 0.13.1 peer runner, Anchor
  discriminator interface): Crust 109.09 mean CU / 4,744 B —
  [`benchmarks/draft-amm-802`](../draft-amm-802),
  `native/receipts/draft-amm-same-vm.json`.
* **CTC1 transfer** (147 cases): Crust 95 CU / 880 B —
  [`benchmarks/ctc1-pinocchio`](../ctc1-pinocchio).

## Limitations

Upstream baselines are upstream-reported, not reproduced. The candidate
was measured in a different VM version than the frozen protocol.
Correctness is oracle-gated over the frozen corpus and fixtures, not
proven and not checked against the upstream binaries themselves.
Independent reproduction in the frozen runtime is required before any
public performance claim.

Build faster. Prove more. Trust less.
