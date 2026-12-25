# Revelation: a Metaplex agent with a treasury, paid jobs and its own token

**Experimental and unaudited. It has only run in a local VM. Do not fund it.** This is independent work.
Metaplex has not reviewed or endorsed it.

[`revelation.crust`](revelation.crust) is one Solana program with the rules it must keep. From the repository root:

```sh
pip install --only-binary=:all: -r native/requirements-replay.txt z3-solver==5.5.0
examples/revelation/check.sh
```

That proves the program again, compares its hash, downloads Metaplex's two deployed programs (read-only, pinned by
hash) and runs everything together. It takes a minute or two.

It is separate from the site and mainnet program at revelation.lean.trading, which share only the name and the
opening price. Nothing here says anything about that program.

## What it does

| Part | Instructions | What the rules guarantee |
| --- | --- | --- |
| Registry | `register`, `publish`, `set_operator`, `set_active` | The asset and the authority never change |
| Treasury | `spend`, `withdraw` | The operator cannot spend past its allowance |
| Jobs | `post_job`, `deliver`, `accept`, `cancel`, `refund` | A job always holds its full price. Only `accept` adds to the agent's paid work |
| Token | `launch`, `buy`, `sell`, two fee claims | One token per agent. The curve always holds enough SOL to buy back every token it sold |

## How it uses Metaplex

Every MPL Core asset has a signer address with no private key. It signs only through Core's own `execute`, which
Core allows for the asset's owner. Revelation uses that address as the agent's `authority`, so control follows the NFT when
it is sold, with no second owner record to go stale.

The program cannot derive that address itself. **Anyone can register a record that names any asset**, so a reader must
check it with [`resolve.py`](resolve.py). Only a record the asset itself signed counts as linked.

## Results

| Check | Kind | Result |
| --- | --- | --- |
| [`proof.json`](results/proof.json) | Z3, on the compiled bytes | The program does what the source says, and 104 of 104 rules hold |
| [`walk.json`](results/walk.json) | Executed in LiteSVM | 46 steps pass and 37 attacks are refused |
| Random trades, in the same file | Executed, against a separate integer model | 2,200 trades, 0 differences |

The Metaplex part of the walk runs the program bytes read from Solana mainnet, not a mock. It creates an agent NFT, registers its
identity, launches a token through `execute`, sells the NFT, and shows that the seller has lost control.

The first draft was not proved: 102 of 104 rules held. A job or curve opened slightly short of its rent could owe
more SOL than it could pay. Two `require` lines fix that, and the walk tries the job case.

## Known gaps

- **After a sale, the old operator can spend what is left of its allowance** until the buyer calls `set_operator`. The walk
  shows this. A seller can also raise the allowance or empty the treasury just before selling. Buyers should check both.
- **Metaplex's own agent token field stays empty.** `SetAgentTokenV1` accepts only a mint launched through Metaplex
  Genesis. [`UPSTREAM.md`](UPSTREAM.md) is a draft question about that.
- `jobs_paid` and `earned` are not a reputation score. An owner can hire their own agent.
- `evidence` and `result` are hashes. Nothing on chain checks what they point to.
- Jobs have no deadline or arbiter. If a client ignores delivered work, the SOL stays locked until the client accepts or the
  agent refunds.
- The curve does not graduate to a pool, so trading stays on it. The launcher picks the protocol fee wallet.
- Only classic SPL Token is supported. Bonding-curve tokens are high risk, and a proof says nothing about their value.
- The proof does not cover Metaplex's programs, SPL Token, the Solana runtime or a rule nobody wrote.
