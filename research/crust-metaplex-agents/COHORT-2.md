# Crust × Metaplex: second bounty cohort

**Status: proposed, not funded and not open.** Nobody should start paid work from this page. Each slot needs the owner's approval,
its own issue and an explicit activation first. This is independent research. Metaplex has not reviewed or endorsed it.

The first cohort (MPL-01 to MPL-05) covers registration data and teaching material. This one covers money and permission rules. For
each program, a contributor writes one small set of rules in Crust, proves it, and compares it with the program Metaplex has deployed.

| Slot | Program | What to model | What to prove | Proposed reward |
| --- | --- | --- | --- | ---: |
| MPL-06 | [MPL-Hybrid](https://github.com/metaplex-foundation/mpl-hybrid/tree/8ed3cce6c50fb55fe32fc495171896d6902e2041) | The token side of swapping an NFT for tokens and back, with its fees | Each swap moves exactly the set amount and fees, and one round trip costs exactly the fees | 0.25 SOL |
| MPL-07 | [MPL Core](https://github.com/metaplex-foundation/mpl-core/tree/c85a8f2749db92dba69111b79916df1cf523fded) | Who may transfer an asset: its owner, a transfer delegate, or nobody while it is frozen | A frozen asset never moves, and a stranger is always refused | 0.25 SOL |
| MPL-08 | [Core Candy Machine](https://github.com/metaplex-foundation/mpl-core-candy-machine/tree/f3df373339a16ee647a4cbb6cf79ef6815e81283) | The `mintLimit` and `solPayment` guards | No wallet mints past its limit, and every accepted mint pays the full price to the set wallet | 0.25 SOL |
| MPL-09 | [Bubblegum](https://github.com/metaplex-foundation/mpl-bubblegum/tree/5f9a94763eb2aab88d7cfdbbad326f9a24968ba0) | A tree's mint counter, its capacity and who may mint | The counter never passes capacity, and only the creator or delegate can mint to a private tree | 0.25 SOL |

Four slots, 1 SOL in total. MPL-09 leaves out hashing and Merkle proofs, because Crust programs have no loops or hash functions yet.

## Definition of done

1. One `.crust` file that `./crust program` proves, with its saved receipt.
2. A comparison with the deployed Metaplex program in a local VM. Both start from the same state, and both must accept or refuse with
   the same result. List every case left out.
3. At least one planted mistake per rule, each caught by the comparison.
4. One command that reruns everything, with the deployed program pinned by SHA-256.
5. A short README that says what is not covered.

[Revelation (#596)](https://github.com/Solizardking/Crust/pull/596) and
[the stake comparison (#599)](https://github.com/Solizardking/Crust/pull/599) show the format. Both are drafts and may change.

## Rules

- **Write original code. Do not translate Metaplex's source.** Its
  [license](https://github.com/metaplex-foundation/mpl-core/blob/c85a8f2749db92dba69111b79916df1cf523fded/LICENSE) has conditions on
  derivative works and forbids derivatives that are a "Competitive Product". Work from public documentation and from how the deployed
  program behaves. This is not legal advice.
- The only network use allowed is a read-only download of the deployed program. No real wallets, funds, signing or deployment.
- If a comparison seems to show a security problem in a live program, stop and tell the maintainer privately. Do not publish it.
- One active slot per GitHub account across Crust. Disclose AI assistance and sign off each commit.
- Payout claims open when Crust reaches 100 accepted bounties, and then go through
  [crust.trade/claim](https://crust.trade/claim). Never post a wallet address on an issue.

## Before opening these

- MPL-01 to MPL-05 are open and unclaimed.
- The owner still needs to approve the 1 SOL and set a deadline.
