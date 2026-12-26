**Write a Solana program in Crust, prove it and deploy it to a test network, in one workflow.**

## Build, prove, deploy

- **`mode: program`** compiles your `.crust` programs and proves the rules you wrote, for every input. You get the program, an IDL, TypeScript and Rust clients, a proof receipt and a build receipt. If a rule can be broken, the run fails and shows the input that breaks it. The action installs its own pinned solver.
- **`mode: deploy`** sends one proved program to devnet or EdgeNet, then reads the bytes back from the network and compares them. It upgrades the same address each time, and sends nothing if the network already has those bytes.
- **`cluster: localnet`** rehearses the deployment on a throwaway validator. It needs no key, so it can run on every pull request.

[Copy the workflow](https://github.com/Solizardking/Crust/blob/v.3.0/examples/github-action/crust-program.yml) or [read the guide](https://github.com/Solizardking/Crust/blob/v.3.0/docs/deploy-action.md).

Deploy mode only accepts bytes that match their proof and the hash from the build job. It refuses pull requests, and it refuses mainnet.

## Also new since v.2.0

- **`mode: receipt`** records what any Solana repository built, with no wallet, key or RPC.
- The Crust program language itself, with `once` rules against replays, SOL and token transfers, and `--optimize` for fewer compute units.
- `verify-artifact` receipts now say where their specification came from.
- **Fixed:** if your `verify-artifact` specification file had the same name as a built-in one, such as `counter`, v.2.0 could use the built-in and ignore yours. If that fits you, prove it again.

## Bounties

<!-- bounties -->

## Upgrading from v.2.0

`check`, `compile`, `gate` and `verify-artifact` take the same inputs. Pin the full commit SHA of this release, above all in a job that holds a key:

```sh
git ls-remote https://github.com/Solizardking/Crust refs/tags/v.3.0 'refs/tags/v.3.0^{}'
```

## Limits

Crust is a developer preview. It is unaudited and not for real funds. A proof covers the rules written in a program, under the assumptions in its receipt. The compiler itself is not verified.
