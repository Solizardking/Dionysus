# Build and deploy

One GitHub workflow that compiles your Crust program, proves its rules, rehearses the deployment and, when you say so,
deploys it to a test network.

**Test networks only.** Crust is unaudited. Deploy mode refuses mainnet.

This needs action release `v.3.0` or later.

## Set it up

1. Put your program at the top of your repository. No program yet? Run `crust new solana-program --out my_program.crust`.
2. Copy [`crust-program.yml`](../examples/github-action/crust-program.yml) to `.github/workflows/` and set `SOURCE` to your file.
3. Push. The run page shows the rules that were proved, and the `crust-program` download has everything that was built.

That much needs no key. Each run does two things:

| Job | What it does |
| --- | --- |
| `build` | Compiles and proves the program. If a rule can be broken, it fails and shows an input that breaks it. |
| `rehearse` | Deploys the same bytes to a validator inside the job, reads them back and compares them. |

## Deploy to devnet or EdgeNet

Make two new keys, and use them for nothing else:

```sh
crust solana keygen --out deployer.json   # pays, and can upgrade the program
crust solana keygen --out program.json    # its public key is your program's address
```

Send the deployer some test SOL. In your repository's **Settings > Environments**, create `solana-devnet` (or
`solana-edgenet`), limit it to your main branch, and add yourself as a required reviewer. Then add these secrets to it:

| Secret | Value |
| --- | --- |
| `SOLANA_DEPLOYER_KEYPAIR` | The contents of `deployer.json` |
| `CRUST_PROGRAM_KEYPAIR` | The contents of `program.json` |
| `CRUST_RPC_URL` | Optional. Your own devnet RPC URL |

Keep both files somewhere safe and out of git: without the deployer key, you can't upgrade the program.

Go to **Actions > Crust program > Run workflow** and pick the network. The run page links to the program. The
`crust-deployment` download has the deployment receipt and an IDL with the address filled in. Run it again after a change, and it
upgrades the same address. If nothing changed, it sends nothing.

## What deploy mode checks

It stops before sending anything unless all of these hold:

- The proof receipt says every rule is proved, and it is for these exact bytes.
- The bytes match `expected-sha256`, the hash from the build job.
- The program was built for that network. EdgeNet needs `network: both` or `mainnet`; devnet needs `both` or `devnet`.
- The RPC really serves that network, by its genesis hash.
- The run came from a push, a release or a manual start, never from a pull request.

Afterwards it reads the program back from the network and fails if one byte differs.

## Inputs

For `mode: program`:

| Input | Meaning |
| --- | --- |
| `spec` | Your `.crust` programs, one per line |
| `network` | `both` (default), `devnet` or `mainnet`: the [layout to build](write-a-program.md#networks) |
| `optimize` | `true` builds for [fewer compute units](write-a-program.md#fewer-compute-units) |
| `out-dir` | Where results go. Default `target/deploy` |

For `mode: deploy`, on a Linux x86-64 runner:

| Input | Meaning |
| --- | --- |
| `cluster` | `localnet` (default, no key), `edgenet` or `devnet` |
| `artifact` | The `.so` from program mode, with its `.proof.json` beside it |
| `expected-sha256` | The build job's `sha256` output. Required for devnet and EdgeNet |
| `deployer-keypair` | The key that pays. It becomes the upgrade authority |
| `program-keypair` | The key for the program's address. Works for the first deployment and for upgrades |
| `program-id` | Instead of `program-keypair`, for upgrades only. Then the program key can stay offline |
| `rpc-url` | Optional `https` RPC URL |

## If it fails

- **Insufficient funds.** Send the deployer more test SOL and run it again.
- **It stopped halfway.** Some SOL may sit in a buffer account. Get it back with
  `solana program close --buffers --url devnet --keypair deployer.json`.
- **Program was extended in this block already.** You upgraded within a second of the last deployment. Run it again.
- **No client was generated.** A few programs aren't covered yet, such as ones that read another program's accounts. The
  program is still proved.

## What it does not show

- **It is not an audit.** The proof covers the rules you wrote, under the assumptions in its receipt.
- **The program can change later.** Whoever holds the deployer key can upgrade it. The receipt describes one moment.
- **The deploy job trusts the build job.** To check a proof yourself, run
  `crust program my_program.crust --receipt NAME.proof.json`.
