# Receipt registry

A Solana program, written in Crust, that records the digest of a [build receipt](../../docs/build-receipt.md)
under the wallet that signed. **It is meant for devnet and is not deployed.** Making and checking receipts doesn't need it.

| Instruction | Who signs | What it does |
| --- | --- | --- |
| `publish` | The publisher and a new record account | Stores the publisher's address and the digest |
| `revoke` | The same publisher | Marks the record as revoked, for good. It stays readable |

Nothing can change a record's publisher or digest, undo a revocation or delete a record. Crust proves these rules on
the compiled bytes:

```sh
python3 -m pip install z3-solver==5.5.0
./crust program examples/receipt-registry/receipt_registry.crust --out-dir build
```

## Use it

The client never holds a key, signs or sends. `prepare` prints two unsigned instructions for your own wallet to send in
one transaction. `find` reads devnet.

```sh
crust python examples/receipt-registry/registry.py prepare receipt.json --program ID --record NEW --publisher WALLET
crust python examples/receipt-registry/registry.py find receipt.json --program ID --publisher WALLET
```

A record is 80 bytes and keeps 1,447,680 lamports (about 0.0014 SOL), which can't be recovered.

## What a record shows

It shows that a wallet published this digest. The publishing transaction shows when.

- **It does not show that the receipt is true.** Anyone can publish any digest, more than once. Always pass
  `--publisher` with an address you got from the project itself.
- **It does not link a wallet to a GitHub account.**
- **It holds only the digest.** Keep the receipt file. Without it, the digest tells you nothing.
- **An upgradeable program can change its rules.** Check who can upgrade a deployment before you rely on it.
- `find` trusts the RPC server not to leave records out.

If a trusted publisher has revoked any copy of a digest, `find` treats that digest as revoked.
