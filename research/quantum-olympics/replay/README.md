# Devnet replay

Solana's [Quantum Readiness Challenges](https://solana.com/quantum/readiness-challenges/) are ten devnet exercises. PqAI saved
seven of builder clawd's transactions from them. This reads those seven, and seven programs, back from the chain.

```sh
pip install solders==0.29.0
python3 research/quantum-olympics/replay/replay.py
```

It needs no wallet, key or funds. It stops if the endpoint is not Solana devnet.

**For each transaction it checks** the builder's Ed25519 signature over the bytes, that the chain recorded success, and that the
slot, size, SHA-256 and compute units match [devnet-replay.json](devnet-replay.json). For each program it compares the deployed
bytes, slot and size.

**It relies on the endpoint** for the outcome, the compute units and the logs. Nothing here checks those a second way.

**It does not show** an official pass or rank. Those belong to the challenge judge, and are kept apart in [track.json](track.json).
It does not check the post-quantum signatures inside the transactions, or that a program does what its label says: the labels come
from the builder. The same team built and reran these, so it is not an independent reproduction.

- Challenges 2, 3 and 4 have no saved transaction.
- Challenge 5's transaction sets up a key. The board scored a later verify that was not saved.
- The programs can be upgraded. A difference there may be a new version, not a mistake.
- Devnet drops old history. "Not found" later does not mean it never ran.

[The key-rotation model](../Rotation.lean) is separate. Check it with Lean 4.36.0: `lean research/quantum-olympics/Rotation.lean`.

Results are shown on [crust.trade/quantum](https://crust.trade/quantum). After changing the data, run `python3 scripts/quantum_page.py`.
