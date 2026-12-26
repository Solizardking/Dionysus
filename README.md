<h1 align="center">Crust</h1>

<p align="center"><strong>A language for Solana programs whose rules you can check.</strong></p>

<p align="center">
  <a href="https://bounty.crust.trade/contribute"><img src="https://bounty.crust.trade/api/board.svg" alt="Live Crust bounty board: open, active, accepted and paid slots, and the GitHub accounts working on them. The same data is in BOUNTIES.md." width="100%"></a>
</p>
<p align="center"> <a href="https://bounty.crust.trade">Open the live board</a> · <a href="BOUNTIES.md">Repository snapshot</a> · <a href="https://crust.trade/bounty.md">Agent quickstart</a> </p>

<p align="center">
  <a href="https://studio.crust.trade/#program=agent_budget"><strong>Try it in your browser</strong></a>
  · <a href="#quickstart"><strong>Quickstart</strong></a>
  · <a href="docs/INDEX.md">Docs</a>
  · <a href="#benchmarks">Benchmarks</a>
  · <a href="https://bounty.crust.trade/contribute"><strong>Contribute</strong></a>
  · <a href="https://crust.trade">Website</a>
  · <a href="https://x.ai/bot/ndRfSS3Jj4l3F8qHm-5KO"><strong>Get Crust Bot on Grok</strong></a>
  · <a href="https://discord.gg/GHHR4vXNk">Discord</a>
  · <a href="https://x.com/crustlanguage">X</a>
</p>



<p align="center">
  <a href="https://github.com/Solizardking/Crust/actions/workflows/preview-check.yml"><img src="https://github.com/Solizardking/Crust/actions/workflows/preview-check.yml/badge.svg" alt="Preview checks"></a>
  <a href="https://github.com/Solizardking/Crust/actions/workflows/x402-settlement.yml"><img src="https://github.com/Solizardking/Crust/actions/workflows/x402-settlement.yml/badge.svg" alt="x402 settlement"></a>
  <a href="https://github.com/Solizardking/Crust/actions/workflows/ctc1-developer-preview.yml"><img src="https://github.com/Solizardking/Crust/actions/workflows/ctc1-developer-preview.yml/badge.svg" alt="CTC1 developer preview"></a>
</p>

Write a program and its rules in one `.crust` file. Crust compiles it to sBPF v3 and proves the rules on the compiled bytes with the Z3 solver. Every result comes with a receipt that says what was checked and what was not.

> [!IMPORTANT]
> Crust is a developer preview. It is open source under [Apache 2.0](LICENSING.md), including for commercial use. It has not been independently audited, so do not trust it with real funds yet.

## See it work

A spending limit for an AI agent. [Open it in Studio](https://studio.crust.trade/#program=agent_budget), prove it, then break it:

```crust
account Budget {
    owner: key,
    agent: key,
    limit: u64,
    spent: u64,

    always spent <= limit;
    always owner == old(owner);
}

instruction spend(budget: mut Budget, agent: signer, amount: u64) {
    require agent == budget.agent;
    require amount > 0;
    require amount <= budget.limit - budget.spent;
    budget.spent = budget.spent + amount;
    ensure budget.spent == old(budget.spent) + amount;
}
```

`crust program` proves every `always` and `ensure` for all possible inputs, or shows you an input that breaks one. This is part of the [starter program](examples/programs/agent_budget.crust).

<a id="crust-for-solanasvm-developers"></a>

## Quickstart

Linux or macOS, Python 3.10 or newer. No wallet or RPC endpoint is needed.

```bash
curl -fsSL https://crust.trade/install.sh | sh
crust new solana-program --out my_program.crust
crust program my_program.crust --out-dir build
```

You get the program, its IDL and a proof receipt. [`install.sh`](install.sh) works for the current user only and never uses sudo. Add `-s -- --lean` for Lean specs, or `-s -- --uninstall` to remove it.

From a checkout, use `./crust` and install the solver yourself:

```bash
python3 -m pip install z3-solver==5.5.0
./crust new solana-program --out my_program.crust
./crust program my_program.crust --out-dir build
```

| Next step | Guide |
| --- | --- |
| New to Solana | [Start here](https://crust.trade/start), [beginner's guide](docs/beginners-guide.md), [five-minute guide](docs/FIVE-MINUTES.md), [simple-English quickstart](GETTING_STARTED.md) |
| Coming from another chain | [Start from the chain you know](docs/COMING-FROM.md) |
| Building an app | [Python and TypeScript SDK](sdk/README.md) |
| Working with an AI agent | [Runbook](CRUST.md), [skill file](SKILL.md), or the MCP server at `https://crust.trade/mcp` |

## What you can do

| I want to | Command | Guide |
| --- | --- | --- |
| Write a Solana program and prove its rules | `crust program` | [Write a program](docs/write-a-program.md) |
| Prove a design in Lean 4 before writing it | `crust prove`, `crust verify` | [Toolchain](docs/crust-toolchain.md) |
| Find or rule out a bug in a C function | `crust prove-c`, `crust verify-c` | [Crust-C example](fixtures/crust-c/swap_quote/README.md) |
| Build one of the 14 native sBPF v3 targets | `crust compile` | [Language and targets](docs/language.md) |
| Check a compiled `.so` | `crust verify-artifact` | [Verify an artifact](docs/verify-artifact.md) |
| See where compute units go | `crust cu-report`, `crust bench` | [CU report](docs/cu-report.md), [bench](docs/crust-bench.md) |
| Convert IDLs and generate clients | `crust idl-import`, `idl-export`, `client-gen` | [IDL](docs/anchor-idl.md), [clients](docs/client-gen.md) |
| Work with Rootbit programs | `crust rootbit-compile`, `rootbit-audit` | [Rootbit bridge](docs/rootbit-bridge.md) |

`crust program` compiles and proves in one step. The other commands are separate: proving a spec does not compile it, and `crust compile` does not prove anything.

<details>
<summary><strong>How the separate workflows fit together</strong></summary>

<p align="center">
  <img src="docs/assets/readme-lanes.svg" alt="Three separate workflows. Prove the model: spec, prove, receipt, verify. Build and check the program: kernel, compile, verify-artifact, bench. Generate clients: ABI or IDL, idl-export, client-gen." width="100%">
  <img src="docs/assets/readme-hero.svg" alt="The usdc_checkout spec has 3 of 3 obligations proved at model level." width="100%">
</p>

The second picture is [`usdc_checkout.crust`](chains/demos/usdc_checkout.crust), a spec with no program behind it, checked by Lean.

</details>

## Crust Model Check

Run [Crust Model Check](https://github.com/marketplace/actions/crust-model-check) on each pull request. Save this as `.github/workflows/crust.yml` and point `spec` at your file:

```yaml
name: Crust Model Check
on: [pull_request]
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - uses: Solizardking/Crust@1ff00474c9c938ec1839e149b9ee8eb79171d806
        id: crust
        with:
          mode: check
          spec: specs/payment.crust
      - run: echo "Evidence = ${{ steps.crust.outputs.fidelity }}"
```

The example pins the action to a specific commit. A successful `check` reports `source-check-only` and does not run Lean. The action can also compile specs and prove a built program. For proofs, install `z3-solver` and set `require-proved: 'true'`; without both, a pass is not a proof. See [the action guide](docs/github-action.md).

**Wrote a program in Crust?** One workflow [builds it, proves it and deploys it to a test network](docs/deploy-action.md), then checks that the network holds the exact bytes that were proved.

**No Crust code in your project?** `mode: receipt` works in any Solana repository. It records what each run built, and needs no wallet, key or RPC. [Add it in one step](docs/build-receipt.md#add-it-to-your-repository).

## What is proved

A proof covers only the thing it names. These are the kinds of evidence in this repository, and where each one stops.

| Evidence | What it covers | What it does not cover | Example |
| --- | --- | --- | --- |
| **Program proof** | Z3 shows the compiled bytes match your source and every rule you wrote holds, for all inputs | Rules you didn't write, compute units, the runtime | [Write a program](docs/write-a-program.md#what-is-proved) |
| **Model proof** | Lean 4 checks statements about the spec | The compiled program | [x402 settlement](docs/x402-settlement.md): 19 of 19 obligations |
| **C subset proof** | Lean 4 checks a C function in Crust's C11 model | Machine code from a C compiler | [`swap_quote`](fixtures/crust-c/swap_quote/README.md): finds an overflow bug, proves the fix |
| **Bytecode check** | Z3 finds no input where the ELF and its spec disagree | Compute units, syscalls, CPI, the runtime | Counter, and [two finance operations](verify/receipts/finance-proofs.json) plus unknown opcodes |
| **Exact-ELF proof** | Lean 4 checks one specific 880-byte transfer program | The loader and the sBPF rules it assumes | [CTC1 transfer](docs/crust-token-native.md) |
| **Local measurement** | Compute units on listed inputs in a test VM | Any other input, fees, live network behavior | [Benchmarks](#benchmarks) |

The compiler itself is not verified, and none of this is a security audit.

To see this on real protocols, read [Solana protocols in Crust](docs/solana-protocols.md): Percolator, Raydium, Token-2022 and Metaplex, each replayed beside the protocol's own code.

<a id="native-solana-compute"></a>

## Benchmarks

<p align="center">
  <img src="docs/assets/readme-bench.svg" alt="Mean compute units, lower is better. Token transfer: Crust 95, Pinocchio 127. Finance: Crust 110.4, Rootbit 139.9. Draft AMM at the 500K pool size: Crust 73, Rootbit 121." width="100%">
</p>

Mean compute units on accepted token transfers, across all finance cases, and across AMM swaps. Each row is a different program with its own test set, so don't compare rows with each other.

| Program | Crust | Compared with | Result | Evidence |
| --- | ---: | ---: | --- | --- |
| Token transfer | **95 CU**, 880 B | Pinocchio 0.10.2: 127 CU, 1,688 B | 147 cases per build | [Method](benchmarks/ctc1-pinocchio/README.md) |
| 14 finance operations | **110.4 CU**, 9,952 B | Rootbit 3.5: 139.9 CU, **8,392 B** | Lower mean; 70,267 lower, 30,401 equal, 39,332 higher | [Receipt](native/receipts/finance-full-14-op-rematch.json) |
| Draft AMM, 500K to 5T pools | **73.0 to 174.0 CU**, 4,744 B | Rootbit v3.5 candidate: 121.0 to 180.2 CU | 771 lower, 29 equal, 0 higher | [Receipt](native/receipts/draft-amm-802.json) |
| Draft AMM, same 800 swaps | **73.0 to 174.0 CU**, 4,744 B | Rattle v0.4.0: 202.5 to 293.0 CU, 6,904 B | Lower on all 800 swaps | [Receipt](native/receipts/draft-amm-same-vm.json) |

Before you quote a number:

- **These are local measurements of single programs,** not comparisons of whole languages or frameworks.
- **The finance result is a mean, not a clean sweep.** Crust is lower on 8 of 14 operations and ties one. Rootbit 3.5 is lower by 0.2 to 1.5 CU on the other five and has the smaller binary. See [`BENCHMARK.md`](BENCHMARK.md#all-14-finance-operations).
- **The AMM test ran on one client,** LiteSVM 0.13.1. [0sumTX](https://github.com/0sumTX/rootbit-amm-replay) adapted the Rattle and Rootbit AMMs to it, and our readings match theirs. Rootbit's binary is smaller: 2,392 bytes against 4,744.

[Results by pool size](benchmarks/draft-amm-802/README.md#results-by-pool-size) · [Live benchmarks](https://benchmarks.crust.trade)

## Contribute

Bounties pay for independent replays, reviews and offline research. The card at the top reads the public board; GitHub may cache the image. The linked board and API are the current source, with freshness timestamps. [The contribute page](https://bounty.crust.trade/contribute) shows open slots and, once you sign in with GitHub, your own. [BOUNTIES.md](BOUNTIES.md) is the copy in this repository, and the [contributor directory](https://crust.trade/contributors.html) links everyone's public work.

1. **Ask first.** Read the terms on the bounty issue, then comment with the slot and your plan. Some slots also ask you to star and fork this repository. Wait for a maintainer to activate you. Only one active slot per GitHub account; finish and receive acceptance before requesting another. Work started before activation does not count toward payment.
2. **Submit evidence.** A maintainer reviews it and posts acceptance on the issue.
3. **Claim.** After acceptance, send your payout address through the [claim page](https://bounty.crust.trade/claim) or a DM to @crustlanguage on X. Never post wallet addresses, keys or seed phrases publicly.

Accepted means approved, not paid. A merged PR is not by itself a payout, and there is no escrow. Check each slot’s deadline and original terms.

Code is welcome without a bounty too: [CONTRIBUTING.md](CONTRIBUTING.md) has the terms.

<a id="crust-launchpad"></a>

## Launchpad

[`examples/launchpad/`](examples/launchpad/README.md) is an experimental bonding curve written in Crust. The [103/103 rule receipt](examples/launchpad/results/proof.json) is scoped to its pinned compiled artifact; independent reproduction of the Round 3 proof is tracked in [Round 4](https://github.com/Solizardking/Crust/issues/465). **It is unaudited and strictly NO-GO for mainnet.** Do not fund it. [launch.crust.trade](https://launch.crust.trade) is devnet only.

[Beat this curve](https://crust.trade/competition) is an open competition on compute units, over the same 20,000 trades ([rules and entries](examples/launchpad/CHALLENGE.md)). @0sumTX won rounds 1 and 2. Crust leads the frozen Round 3 local replay; [Round 4](https://github.com/Solizardking/Crust/issues/465) targets a sub-100 CU median buy while preserving checks.

## Deployment

The prove, compile, check and bench commands run locally and never sign or send a transaction. `crust solana` is the exception: it can create a keypair, request test SOL and deploy to EdgeNet, Devnet or Mainnet. Mainnet deploys require `--confirm-mainnet`. The native targets are experimental and unaudited, so do not put real funds behind them.

<a id="ci-workflows"></a>

## Tests

```bash
python3 -m unittest -q
python3 -m unittest discover -s conformance/tests -p 'check_*.py' -q
```

See [tests/README.md](tests/README.md) for the layout and optional dependencies, and the [repository map](docs/repository-map.md) for what each folder holds. CI also runs [finance regression](https://github.com/Solizardking/Crust/actions/workflows/finance-regression.yml), [native performance](https://github.com/Solizardking/Crust/actions/workflows/native-performance.yml) and [Solana readiness](https://github.com/Solizardking/Crust/actions/workflows/solana-readiness.yml) checks when related files change.

## Security and license

Report security problems privately through [SECURITY.md](SECURITY.md). Reviewers can start with the [audit guide](docs/audit-guide.md).

Copyright © 2026 Solana Clawd. The language and tools are licensed under [Apache 2.0](LICENSES/Apache-2.0.txt). The Crust name, logo, websites and hosted Studio are not. [LICENSING.md](LICENSING.md) explains the split. Crust is independent of the Solana Foundation and Solana Labs.

**Other languages:** [Deutsch](docs/i18n/README.de.md) · [Español](docs/i18n/README.es.md) · [Français](docs/i18n/README.fr.md) · [中文](docs/i18n/README.zh-CN.md) · [日本語](docs/i18n/README.ja.md) · [한국어](docs/i18n/README.ko.md). Translations may lag behind this page.
