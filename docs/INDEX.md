# Crust documentation index

This index maps the developer preview. It does not add claims. Each linked
page keeps its own scope: fixture replay, Lean model proofs, and local
LiteSVM measurements are separate from bytecode proofs, audits, and
deployments. No page here claims a live deployment. `crust solana` is the
one command that can deploy; see the [README](../README.md#deployment).

Start with the [README](../README.md) and the
[quickstart](../README.md#quickstart).
The same README links a [German translation](i18n/README.de.md), a
[simple-English quickstart](../GETTING_STARTED.md), and localized pages for
[Español](i18n/README.es.md), [Français](i18n/README.fr.md),
[简体中文](i18n/README.zh-CN.md), [日本語](i18n/README.ja.md), and
[한국어](i18n/README.ko.md).
Agents onboarding to this preview should fetch [CRUST.md](../CRUST.md)
(`https://crust.trade/CRUST.md`).

## First program and adoption

- [Beginner's guide to Crust](beginners-guide.md): plain English, for people who have never written a Solana program. One click in Studio.
- [Your first checked program, in five minutes](FIVE-MINUTES.md): compile it, prove its rules, break one and keep the receipt.
- [SDK](../sdk/README.md): Python and TypeScript, with examples for payments, token accounting and agent policy.
- [Evidence catalog](../evidence/catalog/README.md): every recorded result, who checked it, and how to add one.
- [Evidence sets](evidence-set.md): a draft format that keeps a model proof and a program proof in one file, and apart.
- [Release checklist](../RELEASE-CHECKLIST.md): what must pass before v0.1, and how it is published.

- [Your first Crust program](FIRST-PROGRAM.md): a small offline counter and scoped evidence.
- [Developer adoption roadmap](DEVELOPER-ADOPTION.md): proposed first-run, interoperability and review gates.

- [Crust-native SDK research preview](../sdk/crust-native/README.md): standalone checked arithmetic and evidence format scope.

- [Crust-C independent backend roadmap](crust-c-backend-roadmap.md): research and parity acceptance criteria.
- [CTC1 SDK compatibility note](crust-native-ctc1-compatibility.md): draft layout compared with the existing ABI.

## Collaboration and conformance

- [Crust Swarm supervision concept](crust-swarm.md): manually operated research roles and evidence accountability.

- [Conformance Hub](../conformance/README.md): pinned fixtures, evidence scopes and proposed participation tracks.
- [Machine-readable catalog](../conformance/catalog.json): versioned reference paths and Git blob identities.
- [SVM notes](../svm-notes/README.md): Crust's own research notes, and how to write one.
- [Contribute an SVM crypto note](CONTRIBUTING-SVM.md): pinned research collection and submission checklist.

## Language, compiler, and CLI

| Document | What it covers |
| --- | --- |
| [../tests/README.md](../tests/README.md) | Test layout and local test commands |
| [../SKILL.md](../SKILL.md) | Agent skill: MCP tools, CLI commands and how to report results |
| [../install.sh](../install.sh) | One-line installer, served at `https://crust.trade/install.sh` |
| [sites.md](sites.md) | How crust.trade, Studio, live benchmarks, the installer and MCP are served and deployed |
| [../BOUNTIES.md](../BOUNTIES.md) | Living Crust bounty board ([bounty.crust.trade](https://bounty.crust.trade)) and payout ledger |
| [magicblock-bounties.md](magicblock-bounties.md) | Bounty round on a program that runs on a MagicBlock rollup: scope, rules and slots |
| [../CRUST.md](../CRUST.md) | Agent onboarding runbook: pinned CTC1 pipeline, language/CLI quick reference, operating rules, required report |
| [../GETTING_STARTED.md](../GETTING_STARTED.md) | Simple-English quickstart: install, prove, verify, build and check, clients, bench |
| [i18n/README.de.md](i18n/README.de.md) | German translation of the README |
| [i18n/README.ja.md](i18n/README.ja.md) | Japanese translation of the README, with the [quickstart](i18n/GETTING_STARTED.ja.md) and [five-minute guide](i18n/FIVE-MINUTES.ja.md) |
| [../research/lab/README.md](../research/lab/README.md) | Research Lab: `crust lab` replays every Lean proof and compares reports; how to record an independent reproduction |
| [language.md](language.md) | Crust grammar, checked `u64` arithmetic, IR/Python backends, and the 14 native sBPF v3 targets |
| [write-a-program.md](write-a-program.md) | `crust program`: write your own Solana program and prove its rules. No Lean needed |
| [negative-tests.md](negative-tests.md) | `tools/negative_tests.py`: the good program must prove and every broken variant must be refused -- negative tests declared as data in `tools/negative-tests.json` |
| [program-proofs.md](program-proofs.md) | How the program prover works, and proofs of six programs on Solana devnet |
| [crust-toolchain.md](crust-toolchain.md) | Chain specs, fidelity labels, `crust prove` / `verify` / `gate` |
| [anchor-idl.md](anchor-idl.md) | `crust idl-import` / `idl-export`: Anchor IDL ↔ `abi.json`, Codama, and `rootbit-abi-1` |
| [client-gen.md](client-gen.md) | `crust client-gen`: Rust, `no_std` CPI, and TypeScript clients from `abi.json` or `rootbit-abi-1` |
| [crust-bench.md](crust-bench.md) | `crust bench`: same-ABI LiteSVM comparison receipts |
| [verify-artifact.md](verify-artifact.md) | `crust verify-artifact`: offline sBPF ELF replay and symbolic check |
| [cu-report.md](cu-report.md) | `crust cu-report`: static sBPF ELF size, path CU bounds, spills, and calls |
| [linker.md](linker.md) | `crust link`: link Crust modules into one native program, with a proof and receipt for the final bytes (prototype) |
| [size-gate.md](size-gate.md) | `tools/size_gate.py`: CI size-regression gate over the example programs and chain specs |
| [rootbit-bridge.md](rootbit-bridge.md) | Rootbit source/IR to Crust sBPF, audit, peephole, frozen LiteSVM compare, gzip pack |
| [../fixtures/rootbit-abi-1/v1/ABI-SUBSET.md](../fixtures/rootbit-abi-1/v1/ABI-SUBSET.md) | `rootbit-abi-1` adapter subset and the hand-written v1 fixture |
| [../fixtures/rootbit-abi-1/v2/README.md](../fixtures/rootbit-abi-1/v2/README.md) | v2 fixture exported by the Rootbit compiler |
| [crust-c.md](crust-c.md) | Crust-C support matrix, differential runner, and what each result means |
| [../fixtures/crust-c/swap_quote/README.md](../fixtures/crust-c/swap_quote/README.md) | `crust check-c` / `prove-c` / `verify-c`: C11 subset analyzer and Lean prover |
| [../fixtures/crust-c/capped_debit/README.md](../fixtures/crust-c/capped_debit/README.md) | Capped debit proof: exact post-balance, unchanged on refusal, and two refuted mistakes |
| [../fixtures/crust-c/fee_split/README.md](../fixtures/crust-c/fee_split/README.md) | Saturating fee split proof: two outputs that sum exactly to the input, and one refuted rounding mistake |
| [COMING-FROM.md](COMING-FROM.md) | Ten-minute paths from Solana, Bitcoin, Ethereum, and Zcash |
| [PUBLIC-QUICKSTART.md](PUBLIC-QUICKSTART.md) | Local Studio policy lab |
| [crust-workbench.md](crust-workbench.md) | Compact source and model coverage while editing |
| [verification-workflow.md](verification-workflow.md) | Older compile → fixture → prove client path |
| [receipt-conformance.md](receipt-conformance.md) | Receipt reconstruction and proof-request boundaries |
| [pq-conformance.md](pq-conformance.md) | ML-DSA / SLH-DSA / Falcon signature conformance against pinned NIST vectors |
| [release-preview.md](release-preview.md) | Preview CLI packages and the VS Code extension |
| [github-action.md](github-action.md) | Local GitHub Action for check / compile / gate / verify-artifact / receipt |
| [build-receipt.md](build-receipt.md) | Record and compare a program build in any Solana repository, with no wallet |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | How to contribute, under Apache 2.0 with a sign-off |
| [notebook.md](notebook.md) | Guided tour of the language, proofs, and Pinocchio comparison |

CLI entry points from the repository root:

```sh
python3 -m crustcli templates
python3 -m crustcli new solana-token --out token.crust
python3 -m crustcli build --list-targets
python3 -m crustcli build stdlib/token.crust --target sbpf --kernel token --out /tmp/token.so
python3 -m crustcli compile stdlib/token.crust --target sbpf-token --out /tmp/token.so
python3 -m crustcli idl-import fixtures/anchor/draft_amm.idl.json --check
python3 -m crustcli idl-export fixtures/anchor/draft_amm.idl.json --format anchor
python3 -m crustcli bench draft-amm
python3 -m crustcli bench schedule-b
python3 -m crustcli compile native/examples/counter.crust --target sbpf-counter --out /tmp/counter.so
python3 -m crustcli verify-artifact /tmp/counter.so --abi counter --json
python3 -m crustcli cu-report /tmp/token.so
python3 -m crustcli ctc1-preview --out-dir /tmp/ctc1-preview
python3 -m crustcli rootbit-compile examples/rootbit-bridge/vault_coverage.root --out-dir /tmp/rb-vault
python3 -m crustcli rootbit-audit /tmp/rb-vault/vault_coverage.so
```

`crust compile --target sbpf-*` remains the backwards-compatible native
path. `crust build` is the unified sBPF front end over the same 14 targets.
`idl-import` and `anchor-skeleton` recover an Anchor wire ABI; they do not
emit sBPF. `idl-export` writes Anchor or Codama JSON from that ABI.
`client-gen` emits typed clients. `bench` replays same-ABI ELFs in LiteSVM.
`verify-artifact` checks a compiled ELF against a declared ABI.
`cu-report` profiles static instruction CU of a compiled ELF; it is not a
LiteSVM receipt.

## Native Solana / SVM evidence

All of these runs are local fixtures. They do not deploy, fund, or sign
live transactions.

| Document | Scope |
| --- | --- |
| [../native/README.md](../native/README.md) | Checked-debit canary |
| [../native/BENCHMARK.md](../native/BENCHMARK.md) | Canary size and CU notes |
| [../native/PERFORMANCE.md](../native/PERFORMANCE.md) | Hello, counter, and related native demos |
| [crust-token-native.md](crust-token-native.md) | CTC1 mint, burn, and transfer replay |
| [ctc1-refinement-plan.md](ctc1-refinement-plan.md) | Exact-ELF refinement plan for the 880-byte transfer |
| [../native/CTC1-LIFECYCLE.md](../native/CTC1-LIFECYCLE.md) | Offline CTC1 lifecycle |
| [../native/CTC1-VAULT.md](../native/CTC1-VAULT.md) | PDA-signed payout vault and parameterized candidate |
| [../native/PAYMENT.md](../native/PAYMENT.md) | Local payment-vault fixture |
| [../native/PDA-CPI.md](../native/PDA-CPI.md) | Fixed PDA + CPI probe |
| [../native/FINANCE-PORT.md](../native/FINANCE-PORT.md) | Earlier six-op finance port |
| [../native/FINANCE-WIDE.md](../native/FINANCE-WIDE.md) | Wide muldiv, Claim, and Wallet |
| [../native/FINANCE-FULL.md](../native/FINANCE-FULL.md) | All 14 finance workloads in one ELF |
| [../native/WIDE-EXPRESSIONS.md](../native/WIDE-EXPRESSIONS.md) | Source-driven `sbpf-wide-expr` |
| [dot-product-cu.md](dot-product-cu.md) | Checked 5-term dot product at the instruction floor |
| [../native/DRAFT-AMM.md](../native/DRAFT-AMM.md) | 0tx draft-AMM local replay and in-repo Anchor-client encoding; independent 0sumTX harness still pending |
| [anchor-idl.md](anchor-idl.md) | Anchor IDL import and draft-AMM client harness |
| [anton-crust.md](anton-crust.md) | Anton accounting predicate |
| [anton-byte-model.md](anton-byte-model.md) | Anton byte-model notes |
| [../native/AGAVE.md](../native/AGAVE.md) | Local Agave replay notes |
| [../native/WALLET-ARTIFACT.md](../native/WALLET-ARTIFACT.md) | Wallet artifact checks |
| [ctc1-rust-quickstart.md](ctc1-rust-quickstart.md) | Under-10-minute CTC1 Rust client, LiteSVM fixtures, and receipt |
| [../examples/solana-practice/README.md](../examples/solana-practice/README.md) | Offline Solana developer practice lab |
| [EDGENET-PQ-ROADMAP.md](EDGENET-PQ-ROADMAP.md) | What is tested today versus what still needs rehearsal |

Receipts live under [`native/receipts/`](../native/receipts/). Read the
matching document before quoting a CU or size figure.

## Proofs, models, and verification

- [From Sub-100 Compute to Reproducible Post-Quantum Evidence](sub100-pq-research-report.md): December 22 research report with benchmark scope, program-language preview and SVM notes.

| Document | Scope |
| --- | --- |
| [P0.md](P0.md) | Original policy receipt and protection models |
| [P1.md](P1.md) | Portable policy core |
| [../DESIGN.md](../DESIGN.md) | Language and product design notes |
| [../INTEROP.md](../INTEROP.md) | Adapter and protection boundaries |
| [crust-token.md](crust-token.md) | Compact token balance-cell preview |
| [omnichain-messaging.md](omnichain-messaging.md) | Offline Crustacean routing between chain models |
| [solana-zcash-research.md](solana-zcash-research.md) | Solana–Zcash interoperability evidence gates |
| [solana-zcash-bridge-model.md](solana-zcash-bridge-model.md) | Solana–Zcash bridge via CLAWD Chain: model proof only |
| [solana-zcash-bridge-model-v2.md](solana-zcash-bridge-model-v2.md) | The bridge model under failure: reorgs, stalled relayers and refunds; model proof only |
| [pq-crust.md](pq-crust.md) | Detached ML-DSA-44 / hybrid verification, and a research-only signer-state model |
| [pq-artifact.md](pq-artifact.md) | Offline publisher attestations |
| [svm-crypto-research.md](svm-crypto-research.md) | Offline SVM cryptography research profile and evidence manifest |
| [crypto-notes.md](crypto-notes.md) | `crust note`: crypto-notes-style SVM research notes in the `crust-svm-research/v1` evidence profile |
| [Launchpad](../examples/launchpad/README.md) | A bonding curve in Crust, replayed against the live lean.trading program, with a post-quantum lock on creator fees |
| [svm-000003](../examples/pq-registry-gate/README.md) | Local PQ authorization from the CLAWD registry's own records, with an on-chain ML-DSA-44 verifier |
| [pq-stack-review.md](pq-stack-review.md) | Questions for an independent reviewer of the PQ stack |
| [crypto-notes-catalog.md](crypto-notes-catalog.md) | Pinned independent Solana crypto-notes branches and research integration map |
| [aristotle-integration.md](aristotle-integration.md) | Optional Aristotle intake caveats |
| [../chains/starter/README.md](../chains/starter/README.md) | Four chain-spec starters |
| [x402-release.md](x402-release.md) | `crust x402-preview`: the escrow release as a program, with a proof of the exact binary, Rust and TypeScript clients, and local replay |
| [studio-safety.md](studio-safety.md) | How Studio handles keys, mainnet, build limits, network checks and the evidence panel |
| [solana-protocols.md](solana-protocols.md) | Percolator, Raydium, Token-2022 and Metaplex side by side: commands, what is proved, what is tested, and the limits |
| [agent-permit.md](agent-permit.md) | May this delegate act for this Metaplex agent now? A read-only program with an expiry, beside Metaplex's own code |
| [token-2022-payout.md](token-2022-payout.md) | A three-way payout: Crust math and an on-chain check, Rust Token-2022 transfers, all or nothing |
| [raydium-quote.md](raydium-quote.md) | Raydium's exact-in quote as a Crust program: compared with Raydium's own code, with proofs of the source and the bytes |
| [web3-experimental-compat.md](web3-experimental-compat.md) | Crust as a typed-codec layer beside `@solana/web3.js` v4 experimental `TransactionV2`: adapter, live EdgeNet check and Studio client download |
| [reproduce-web3-v4.md](reproduce-web3-v4.md) | Reproduce the web3.js v4 wire size, SDK size, encoding speed and program CU with one command, and report your numbers |
| [rise-margin.md](rise-margin.md) | Phoenix perp margin, order and leverage checks, compared with the Rust math in its Rise SDK |
| [swap-route.md](swap-route.md) | Meteora DLMM quotes, a Raydium-to-Meteora round trip that refuses to lose, and a settlement check for any route, Jupiter included. Quotes compared with Meteora's published client, not its on-chain program |
| [x402-settlement.md](x402-settlement.md) | Model-level x402 A2A escrow spec, Lean proofs, IDL, and generated clients |
| [../verify/receipts/finance-proofs.json](../verify/receipts/finance-proofs.json) | Shipped-byte proofs for Block Capacity, Vault Coverage, and unknown opcodes only |
| [verify-artifact.md](verify-artifact.md) | Configurable ABI checks for Crust-built or other sBPF ELFs; missing solvers stay `unknown` |

A Lean theorem about a model is not a proof of the emitted ELF unless a
page says an exact-ELF refinement was checked. Most native targets do not
carry that proof.

## Benchmarks

| Document | Scope |
| --- | --- |
| [../benchmarks/README.md](../benchmarks/README.md) | Replay recipes for native Solana compute |
| [../benchmarks/ctc1-pinocchio/README.md](../benchmarks/ctc1-pinocchio/README.md) | CTC1 transfer against Pinocchio 0.10.2 |
| [../benchmarks/rootbit-vault-coverage/README.md](../benchmarks/rootbit-vault-coverage/README.md) | Rootbit vault-coverage comparison artifacts |
| [../benchmarks/draft-amm-802/README.md](../benchmarks/draft-amm-802/README.md) | Draft AMM 802-swap comparison with Rootbit 3.5 |
| [../benchmarks/graphics/README.md](../benchmarks/graphics/README.md) | Benchmark graphics |
| [../ml/README.md](../ml/README.md) | Lane-checked binary64 ML kernels |
| [../alpha/README.md](../alpha/README.md) | Alpha linear-model preview |

These are local development measurements on pinned toolchains and
synthetic inputs. They are not leaderboard results, audits, or live-fee
statements.

## Tools, SDKs, and preview surfaces

| Path | Role |
| --- | --- |
| [`crustcli/`](../crustcli/) | User-facing CLI: check, compile, build, prove, verify-artifact, cu-report, rootbit-compile/audit/compare/peep/pack, ctc1-preview, idl-import, idl-export, client-gen, bench, templates, new |
| [`compiler/`](../compiler/) | Parser, type checker, IR/Python backends, sBPF emitters, Anchor IDL import |
| [`bitcoin/`](../bitcoin/README.md) | Prototype: spending policies compiled to proved Bitcoin scripts, test network only |
| [`studio/`](../studio/) | Local Studio preview |
| [`sdk/ctc1/`](../sdk/ctc1/README.md) | Generated TypeScript client for the CTC1 transfer |
| [`sdk/ctc1-rs/`](../sdk/ctc1-rs/README.md) | Typed Rust CTC1 client and LiteSVM fixture runner |
| [`tools/token-lab/`](../tools/token-lab/README.md) | Compact token lab |
| [`tools/light-preview/`](../tools/light-preview/README.md) | Compressed token planner, with no dependencies |
| [`tools/solana-demos/`](../tools/solana-demos/run.py) | Offline Solana demo runner |
| [`editors/vscode/`](../editors/vscode/README.md) | VS Code language support |
| [`e2b_runtime/`](../e2b_runtime/README.md) | Optional E2B sandbox runtime |
| [`../DEVELOPER-PREVIEW.md`](../DEVELOPER-PREVIEW.md) | Preview setup, Studio, and Shield |

## Repository and research notes

| Document | Scope |
| --- | --- |
| [repository-map.md](repository-map.md) | What each top-level folder holds |
| [sync-provenance.md](sync-provenance.md) | Pinned commits and licenses of the imported folders |
| [audit-guide.md](audit-guide.md) | Scope and build steps for an independent reviewer |
| [bitcoin-script-target.md](bitcoin-script-target.md) | Bitcoin Script target |
| [devnet-program-catalog.md](devnet-program-catalog.md) | Devnet program catalog |
| [mcp-portal-design.md](mcp-portal-design.md) | MCP portal design |
| [pqai-privacy-comparison.md](pqai-privacy-comparison.md) | PqAI privacy comparison |
| [vm-evaluation.md](vm-evaluation.md) | VM evaluation |
| [web3-performance-acceptance.md](web3-performance-acceptance.md) | web3 performance acceptance |
| [../alpha/BOROS-BENCH.md](../alpha/BOROS-BENCH.md) | Boros bench |
| [../native/LAUNCHPAD.md](../native/LAUNCHPAD.md) | Native launchpad notes |
| [../chains/starter/COMPRESSED-TOKENS.md](../chains/starter/COMPRESSED-TOKENS.md) | Compressed token starter |
| [../examples/launchpad/DEVNET.md](../examples/launchpad/DEVNET.md) | The launchpad on Devnet: what is ready and the owner's steps |
| [../examples/launchpad/RAYDIUM-GRADUATION-DESIGN.md](../examples/launchpad/RAYDIUM-GRADUATION-DESIGN.md) | Raydium graduation design |
| [archive/](archive/) | Inactive drafts: two unfunded bounties and the first protocol challenge |

## Workflows

GitHub Actions badges and the main checks are in the
[README](../README.md#ci-workflows). Path-filtered workflows stay
idle until a matching change lands. Dispatch-only workflows do not run on
every pull request.
