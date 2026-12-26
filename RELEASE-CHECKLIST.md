# Crust v0.1: release checklist

v0.1.0 is a developer preview: a tagged source release of the open source language and tools that the installer can hold to one commit. It is not audited and not for real funds.

The version is written once, in [`compiler/version.py`](compiler/version.py). `crust --version` prints it, and every proof receipt records it with the compiler hash and the Z3 version.

## 1. Acceptance checks

One command runs every check below and prints one line for each. CI runs the same command, in [`release-readiness.yml`](.github/workflows/release-readiness.yml).

```bash
python3 -m venv /tmp/crust-check
/tmp/crust-check/bin/python -m pip install --only-binary=:all: --require-hashes -r native/requirements-install.lock
/tmp/crust-check/bin/python -m pip install --only-binary=:all: -r requirements-pq.txt
/tmp/crust-check/bin/python scripts/acceptance.py --strict
```

| Check | What must be true |
| --- | --- |
| `version` | Every file that names the version agrees, and the installer names either no release or a tag with a full commit |
| `pins` | Every install command in the docs, CI and the hosted Studio uses one Z3 version, and the lock files carry hashes |
| `five-minutes` | A new starter program is compiled, proved and checked against its receipt, and a broken one is refused, in under a minute |
| `sdk-python` | The payments, token accounting and agent policy examples run in the local Solana VM and match the vectors |
| `sdk-typescript` | The TypeScript SDK builds the same bytes |
| `installer` | The two copies are the same, and the script refuses bad options |
| `contributors` | Every page tells contributors the same thing, Apache 2.0 with a sign-off, and the pull request form matches `CONTRIBUTING.md` |
| `archive` | Two builds of the release archive are the same bytes |
| `evidence` | Evidence records match their files |
| `conformance` | Receipt and prover-intake conformance |
| `unit` | The whole test suite. Skipped tests are counted and shown |

A check that could not run is reported as `NOT RUN`, never as passed. `--strict` turns it into a failure.

Before a release, also confirm:

- [ ] Every GitHub workflow is green on the release commit. A job that never started is not green.
- [ ] The [Installer](.github/workflows/installer.yml) workflow passed on Linux and macOS.
- [ ] Someone who has not used Crust followed [the five-minute guide](docs/FIVE-MINUTES.md) without help.
- [ ] Studio's four steps work on a desktop and a phone, on the deployed site.

## 2. Publish

Only the owner publishes a release.

1. Merge, then run the acceptance checks on the exact `main` commit you will tag.
2. Build the archive from that commit. This writes the archive, its manifest and `SHA256SUMS` to `release-out/`, and publishes nothing:

   ```bash
   python3 scripts/make_release.py
   ```

3. Tag that commit `v0.1.0` and create a GitHub prerelease with those three files. Do not move the tag afterwards. The older `v.1.0` and `v.2.0` tags are releases of the GitHub Action, not of the compiler, and so is `v.3.0`: see [Action releases](#4-action-releases).
4. In a follow-up pull request, set `RELEASE="v0.1.0"` and `RELEASE_COMMIT="<the full commit>"` in `install.sh`, and copy it to `site/install.sh`. From then on the installer gives everyone that exact commit instead of `main`.
5. Run the installer on a clean machine and check that `crust --version` prints the version and the commit.

## 3. Not part of v0.1

- **Packages on PyPI and npm.** The SDK runs from an install or a checkout.
- **Single-file binaries and the VS Code package.** They have [their own gate and license](release/PUBLISH.md).
- **Mainnet or real funds.** That waits for an [independent review](docs/audit-guide.md). A proof covers the rules written in a program, under the assumptions in its receipt.

## 4. Action releases

The action has its own tags (`v.1.0`, `v.2.0`, `v.3.0`). For `v.3.0`:

1. Wait for the [Crust program](.github/workflows/crust-program.yml) and [action smoke](.github/workflows/action-smoke.yml) workflows to pass on the exact `main` commit. A job that never started is not a pass.
2. Start **Crust program** by hand with `devnet`, once with a new address and once more, and check that the second run reports `unchanged`.
3. Write the notes from that commit, so the bounty lists are current: `python3 scripts/release_notes.py v.3.0 --out notes.md`
4. Tag the commit, publish the release with those notes, and tick the Marketplace option. Do not move the tag afterwards.
5. In a follow-up pull request, pin that commit in `README.md`, `docs/` and `examples/github-action/crust-program.yml`.
