# Crust-Stake research

Independent Solana-native research, not an official stake program or a deployable replacement. Reference fork: [Solizardking/stake at 2ad0a955](https://github.com/Solizardking/stake/tree/2ad0a955a4e670fc287f32f735b6319cc09f2176). Preserve its license and attribution. The reference README lists approximate CU costs for its existing Stake instructions; those are historical baselines, not measurements of Crust.

## First native Crust model

StakeRecord keeps a synthetic total and delegated-unit counter; three instructions initialize, delegate and release bookkeeping units. It does not transfer or hold lamports, implement the Solana Stake ABI, handle validator votes, epoch warmup/cooldown, rewards, or CPIs. It is intentionally not a stake replacement.

Pinned compiler: Crust source revision 70cb54b6d86a9ab56465de844a9b5a422a8e7ef7; Crust 0.1.0, Z3 5.5.0. Local result: 10/10 rules proved, byte correspondence in the Crust model, ELF 1,704 bytes. Receipt re-run matched the ELF hash. No deployment or CU comparison performed.

From a checkout of the pinned compiler, after obtaining the research files from this PR:

    python3 -m venv .venv
    .venv/bin/pip install z3-solver==5.5.0
    .venv/bin/python crust program /path/to/stake_model.crust --out-dir /tmp/stake-model
    .venv/bin/python crust program /path/to/stake_model.crust --receipt /path/to/stake_model.proof.json

## The money rules, compared with the real program

[`money/`](money/README.md) goes further: it moves SOL, and its split, merge, move and withdraw are run beside the deployed Stake Program.

## Proposed bounty track (not funded or open)

- STK-01 (0.25 SOL proposed): independent reproducibility of the synthetic model, exact source/ELF/receipt verification, and benign arithmetic-boundary fixtures.
- STK-02 (0.25 SOL proposed): document reference stake account lifecycle, with a standalone synthetic state-transition model and explicit epoch/reward assumptions.
- STK-03 (0.25 SOL proposed): local-only accounting parity for simple nonfinancial fixtures, with matching expected/actual results and explicit unsupported behavior.
- STK-04 (0.25 SOL proposed): matched local measurement methodology; report instruction/size/CU only for comparable semantics, provenance, and all differences.

Four proposed slots, 1 SOL total if approved. One active slot per GitHub account. No funds, live stake, deployment, production test, exploit reproduction, or automatic activation. Signed-off PRs, pinned revisions, deterministic commands and scoped receipts required.
