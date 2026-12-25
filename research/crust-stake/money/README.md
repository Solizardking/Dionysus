# Stake money rules in Crust, checked against the deployed Stake Program

**Research only. This is a model with its own accounts, not a stake program you can use.** It is unaudited, has only run in a
local VM and must not hold real funds.

[`stake_money.crust`](stake_money.crust) states how Solana's Stake Program splits, merges, moves and withdraws SOL. From the
repository root:

```sh
pip install --only-binary=:all: -r native/requirements-replay.txt z3-solver==5.5.0
research/crust-stake/money/check.sh
```

## Results

| Check | Kind | Result |
| --- | --- | --- |
| [`proof.json`](results/proof.json) | Z3, on the compiled bytes | The program does what the source says, and 50 of 50 rules hold |
| [`compare.json`](results/compare.json) | Executed in LiteSVM, beside the program read from mainnet | 10,000 operations, 0 differences |
| Planted mistakes, in the same run | One small error in each of the five operations | 5 of 5 found |

The main rule is that an account always holds its rent plus every lamport it says is delegated. A split, merge or move never
creates or loses SOL or delegated stake.

The deployed program is `Stake11111111111111111111111111111111111111`, pinned by SHA-256 `3d2d39c5…ed64c2c`. For each
operation both programs start from the same amounts and owners. Both must accept or both refuse, and the accounts must end
with the same SOL, delegated stake, owners and validator. Error codes are not compared.

`compare.json` lists compute units for both. **Do not read them as a speed-up.** The deployed program also reads the clock, stake
history and lockups, which this model leaves out.

## What is not here

- Warmup, cooldown, rewards, vote accounts and lockups. A delegation is active at once and ends at once. The comparison uses
  accounts that the real program also treats as fully active or never delegated.
- `delegate`, `deactivate`, `initialize` and the two authority changes are proved here but not compared.
- A full split, and merging stakes with different vote credits. The model refuses both, and the comparison never tries them.
- Withdrawing to the withdrawer's own address in one step, because Crust needs every account to be different.

The rules were read from [Solizardking/stake at `2ad0a955`](https://github.com/Solizardking/stake/tree/2ad0a955a4e670fc287f32f735b6319cc09f2176),
a fork of the Solana Stake Program (Apache 2.0). No code was copied. This is independent work, not reviewed or endorsed by its
authors.
