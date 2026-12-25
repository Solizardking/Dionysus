# Crust AMM Arena — reproducible five-way benchmark guide

Status: research plan, December 25, 2026. Existing receipts below are measurements; the new arena has NOT been run. No new bounty or reward is implied.

## 1. The target

Compare native Crust, Rattle, Pinocchio, solana-program Rust and Anchor on the same synthetic AMM workload. Measure execution cost and artifact size without changing semantics, removing validation or hiding logging. This is a local virtual-reserve accounting experiment, not a real token AMM or deployable financial product.

## 2. Existing evidence (do not combine the tables into one leaderboard)

### A. Crust's matched 802-swap draft AMM experiment

| Implementation | Mean CU | Max CU | ELF bytes |
|---|---:|---:|---:|
| Crust | 109.09 | 185 | 4,744 |
| Rootbit v3.5 candidate | 142.54 | 189 | 2,392 |
| Rattle v0.4.0 | 235.24 | 308 | 6,904 |

Crust uses fewer CU in 802/802 swaps versus Rattle and 773/802 versus Rootbit (29 ties, zero higher). These are distinct from the upstream Rattle benchmark. Source: [same-VM receipt](../../native/receipts/draft-amm-same-vm.json), [reproduction guide](../draft-amm-802/README.md). LiteSVM 0.13.1 in the peer runner, 802 swaps, Rattle was the reference implementation. All rebuilt rival ELF hashes matched the published hashes.

### B. Rattle's published 100-swap experiment (not independently reproduced here)

| Implementation | Mean CU with logging | CU excluding log syscalls | ELF bytes |
|---|---:|---:|---:|
| Rattle | 512 | 312 | 7,480 |
| Pinocchio 0.11.2 | 743 | 543 | 12,104 |
| solana-program 3.0 | 1,111 | 911 | 19,344 |
| Anchor 1.2.2 | 2,100 | 1,800 | 102,616 |
| Crust | pending | pending | pending |

Reference: [Rattle upstream benchmark README](https://github.com/RattleSolana/rattlec/blob/main/benchmarks/README.md), compiler revision reported as 35110d3, version v0.4.0, LiteSVM 0.18.4 and sBPF v3. Preserve a full revision and exact artifact hashes before running. Published CU-minus-logging is an accounting subtraction, not a second independently timed workload. Anchor includes its default instruction-name log.

### C. Separate matched CTC1 transfer experiment

| Implementation | Successful transfer CU | ELF bytes |
|---|---:|---:|
| Crust | 95 | 880 |
| Pinocchio 0.10.2, O3 | 127 | 1,688 |

147 total cases, 65 accepts and 82 rejects. [Receipt and reproduction](../ctc1-pinocchio/README.md). This is a transfer, not an AMM swap.

## 3. Reproduce the existing Crust receipts first

From the Crust root at a pinned revision in a clean checkout, use isolated Python tooling and the documented native replay dependencies:

```sh
python3 -m pip install --only-binary=:all: -r native/requirements-replay.txt
python3 benchmarks/draft-amm-802/replay.py /tmp/draft-amm-802
python3 benchmarks/draft-amm-802/rivals.py /tmp/draft-amm-802
```

The second command verifies against a pinned peer CSV; it does not execute rival ELFs. For the true same-VM reproduction, follow the peer rebuild procedure in [the guide](../draft-amm-802/README.md#all-three-binaries-on-one-vm) and run `same_vm.py` with that runner and artifacts. For the CTC1 experiment use the documented platform-tools v1.54 archive, pinned digest and `benchmarks/ctc1-pinocchio/ci-replay.sh`.

## 4. Freeze the new arena specification

- Pin the upstream Rattle source, fixture corpus, runner, its license, the full compiler revisions, dependency locks, Solana platform tools and sBPF version. Preserve provenance; do not copy code without a compatible license.
- Use the upstream 100 seeded bidirectional swaps and initialization/outcome checks as the first lane. Record deterministic input ordering and initial synthetic state. Use a second fresh seeded corpus and the existing 802-pool workload as separate lanes.
- Implement a native Crust version matching the reference operation, checked integer arithmetic and rounding, account ownership/writability policy, initialization, output constraints, and outcome behavior. Keep the reference ABI and adapter mappings documented. Framework-specific discriminators and error codes may differ; document mappings instead of silently dropping checks.
- Record logged idiomatic versions and a matched-log mode. Include every call's actual program CU. If reporting a subtraction for log syscalls, publish the actual logged measurements and subtraction separately.
- The fixture set must cover ordinary accepted and refused calls. Check final synthetic state, outputs and expected refusal outcomes against a separate integer model before comparing cost; preserve unchanged state on refusal. Use controlled dummy accounts only. No real wallet, RPC, assets, signing, broadcasting or deployment.
- Do not infer proof of whole programs or runtime safety from a model check. State every rule and assumption, proof method and proof scope.

## 5. Implementation and review lanes

| Lane | Deliverable | Acceptance |
|---|---|---|
| A | Locked corpus and common runner | All input and runner hashes recorded; reproducible baseline |
| B | Native Crust parity implementation | All matched outcomes and post-state checks pass |
| C | Rattle, Pinocchio, Rust and Anchor baselines | Rebuilt artifact hashes, pinned configs and equivalent measured behavior |
| D | Performance optimization | Same fixtures and checks, no weakening; report regressions as well |
| E | Independent replay | Fresh checkout, exact environment and raw receipts; second reviewer |
| F | Publication | Tables and charts rendered from verified JSON, limits and failed runs visible |

No funded slots are created by this document. A future bounty requires owner approval and a separate ledger commitment.

## 6. Evidence format and ranking rules

Each run must include source revisions and SHA-256 hashes, OS/architecture/runtime and feature set, compiler flags and lock files, artifact sizes and digests, per-case input ID, verdict and expected/observed state digest, CU from local VM metadata, summary min/median/mean/p95/max and sample counts, and separately labeled scoped proof receipt IDs. Store build logs and reproducible commands. Preserve failures rather than cherry-picking. A missing build or failed parity check is **not ranked**. Keep every benchmark lane distinct. Publish two clean rebuilds and independently reproduced results before claiming a leaderboard win. Do not claim CI passed when jobs did not start.

## 7. Goals (targets, not measured results)

First achieve full parity. Then aim to beat the published Rattle 512 CU / 7,480-byte baseline under that identical workload, both with logging included and with matched logging. Track Anchor and Pinocchio cost without conflating framework ergonomics or differences in idiomatic validation. Do not announce victory until the common runner measures it.

Build faster. Prove more. Trust less.
