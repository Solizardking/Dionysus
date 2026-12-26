# Crust Model Check for GitHub Actions

The action needs Python 3.10+ and Bash. Check and compile use no prover,
service token, wallet, or network. Only deploy mode takes a key, and only
for a test network. Gate additionally requires Lean 4.36.0
preinstalled on the runner; it only runs the frozen corpus bundled with
the action, never Lean text supplied by the caller's workspace.

For the first internal test, check out the Crust preview in GitHub
Actions and use the local action. The sample repository workflow does
this and checks the compile artifacts. Consumers should pin the public
action to a reviewed full commit SHA once distribution is approved.

```yaml
- uses: ./
  id: crust
  with:
    mode: compile
    spec: chains/examples/solana_transfer.crust
    chain: solana
```

Check mode parses and type-checks a Crust file. Compile emits a Lean model,
proof obligations and compact source into the path in the package-dir
output. Neither claims a proof was checked. Gate verifies the bundled
model-only corpus locally. None of those modes verifies native or deployed
bytecode.

`verify-artifact` is opt-in. It checks a workspace-relative sBPF `.so` or
ELF against an ABI profile and writes a receipt. See
[verify-artifact.md](verify-artifact.md). The fidelity output is
`artifact-proved-model`, `artifact-replay-only`, or `artifact-unknown`.
Those labels are not an on-chain verification claim.

```yaml
- uses: ./
  with:
    mode: verify-artifact
    artifact: dist/program.so
    abi: abi.json
```

`receipt` records what any Solana repository built, whether or not it uses
Crust. See [build-receipt.md](build-receipt.md).

Use an ordinary pull_request job with minimal permissions and no secrets. The
one exception is the separate deploy job in [Build and deploy](deploy-action.md).

**To build, prove and deploy your own Solana program, start with [Build and deploy](deploy-action.md).**

## Modes

| Mode | What to supply | What success means |
| --- | --- | --- |
| `program` | One or more `.crust` programs in `spec` | Every rule in every program was proved. The program, IDL, clients and receipts are in `package-dir`. See [Build and deploy](deploy-action.md). |
| `deploy` | A program from `program` mode in `artifact`, and a test network in `cluster` | The network holds exactly the bytes that were proved. |
| `check` (default) | A workspace-relative `.crust` path in `spec` | The source passed validation. |
| `compile` | `spec` and `chain` from `solana`, `bitcoin`, `ethereum`, `zcash` or `cardano` | A model package is available at `steps.crust.outputs.package-dir`. Proofs are still pending. |
| `gate` | Install Lean 4.36.0 first. Omit `spec` and `chain`. | The action's bundled examples passed. This does not check your project's specs. |
| `receipt` | Nothing, once your program is built. Works for any Solana repository. | The build was recorded and your `checks` passed. See [build receipts](build-receipt.md). |
| `verify-artifact` | An sBPF ELF path in `artifact` and a profile name or layout JSON path in `abi` | Read the JSON at `steps.crust.outputs.receipt` for the exact scope. |

## Prove a Solana program

`verify-artifact` proves an sBPF program against the ABI and specification you declare. **Install `z3-solver` first and set `require-proved: 'true'`.** Without both, the step can pass with `artifact-unknown` or `artifact-replay-only`, which is not a proof. After the checkout and Python steps in the [README workflow](../README.md#crust-model-check), add:

```yaml
      - run: python -m pip install z3-solver==5.5.0
      - uses: Solizardking/Crust@1ff00474c9c938ec1839e149b9ee8eb79171d806
        id: artifact
        with:
          mode: verify-artifact
          artifact: dist/counter.so
          abi: counter
          require-proved: 'true'
      - run: cat "${{ steps.artifact.outputs.receipt }}"
```

Replace `dist/counter.so` with a program your job has built. `counter` is a built-in profile, so for your own program pass a layout JSON path in `abi`. Optional inputs include `spec`, `vectors` and `opcode`. A proof covers only the declared ABI and specification under Crust's model. It is not an audit or an on-chain check. See [verify-artifact.md](verify-artifact.md), and save the receipt before the job ends if you need it for review.

## Marketplace release

After the PR and CI are reviewed, use GitHub's release form and its
Marketplace option. The root action.yml declares the name, branding,
inputs and outputs. Confirm the Marketplace name, the copyright holder's
distribution terms and any terms that require acceptance
before publishing. No release, tag, or listing is created by this code.
