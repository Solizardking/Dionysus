# Build receipts

A build receipt records what a Solana repository built: the commit, lock files, tools,
program hashes and the exit codes of your checks. It works for any repository, with or
without Crust code. It needs no wallet, key or network.

## Add it to your repository

**Already build your program in GitHub Actions?** Add this after the build step:

```yaml
      - uses: Solizardking/Crust@cfdfa3b928a639d0c1dc462dd656dcd9d3a228b0
        with:
          mode: receipt
```

That records every `target/deploy/*.so`, which is where `cargo build-sbf` and `anchor build` put them. The run page
then shows each program's size and hash.

**Starting from nothing?** Save this as `.github/workflows/build-receipt.yml`. It suits a repository with a
`Cargo.lock` at its root that builds with `cargo build-sbf`:

```yaml
name: Build receipt
on: [push, pull_request]
permissions:
  contents: read
jobs:
  receipt:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
        with:
          persist-credentials: false
      - name: Install the Solana build tools
        run: |
          cd "$RUNNER_TEMP"
          curl -sSfL --retry 3 -o solana.tar.bz2 https://github.com/anza-xyz/agave/releases/download/v4.4.2/solana-release-x86_64-unknown-linux-gnu.tar.bz2
          echo "165d29fa81f8a0bce57c647124e38b3e0f1a03fedbb29c2d197df1a780467b1b  solana.tar.bz2" | sha256sum -c -
          tar -xjf solana.tar.bz2
          echo "$RUNNER_TEMP/solana-release/bin" >> "$GITHUB_PATH"
      - run: cargo build-sbf -- --locked
      - uses: Solizardking/Crust@cfdfa3b928a639d0c1dc462dd656dcd9d3a228b0
        id: receipt
        with:
          mode: receipt
      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02 # v4.6.2
        if: ${{ !cancelled() && steps.receipt.outputs.receipt != '' }}
        with:
          name: build-receipt
          path: ${{ steps.receipt.outputs.receipt }}
```

Both pin one reviewed commit, so what you run can't change under you. To move to a newer version, look at what changed and
use its full commit SHA. This prints the newest one:

```sh
git ls-remote https://github.com/Solizardking/Crust refs/heads/main
```

To record your tests too, list them. They run before the receipt is made:

```yaml
        with:
          mode: receipt
          checks: |
            cargo test --locked
```

| Input | Meaning |
| --- | --- |
| `programs` | Built `.so` files, one path per line. Leave it out for every `target/deploy/*.so`. |
| `checks` | Commands to run first, one per line. If one fails, the receipt still records it and the step fails. |
| `files` | Other files to hash. Root `Cargo.lock`, `Anchor.toml` and `rust-toolchain` files are always included. |

**Never put a secret in `checks`.** The command text is stored in the receipt.

The `digest` output is the SHA-256 of the receipt file. In a `pull_request` job, GitHub
checks out a temporary merge commit by default. Make release receipts from a pushed commit
or tag instead.

## Make or check one locally

`scripts/build_receipt.py` is one file. It needs Python 3.10+ and git; `create` also needs
Bash if you give it checks.

```sh
python3 build_receipt.py create --check "cargo test --locked" --out receipt.json

python3 build_receipt.py verify receipt.json --root path/to/checkout --digest EXPECTED_SHA256
```

To check someone's build, check out the commit in the receipt, build it yourself, then run
`verify`. A program you haven't built is reported as missing. `verify` never runs the
commands in a receipt.

To compare with a deployed program, save its bytes with `solana program dump PROGRAM_ID
onchain.so` and add `--dump onchain.so`. On-chain data can end in zero padding, so this
compares hashes with trailing zero bytes removed (`trimmed_sha256`).

## What it does not show

- **It is not signed.** Anyone can write a receipt. Get the digest from a source you trust.
- **It does not prove the program came from the commit.** Rebuild to check that. Builds can
  differ between machines, so a different hash isn't always a bad sign.
- **It does not say a program is safe, audited or deployed.**

The action publishes nothing on-chain. A [receipt registry](../examples/receipt-registry/README.md) for
devnet is in the repository, but not deployed. `authorization` is always `false`.
