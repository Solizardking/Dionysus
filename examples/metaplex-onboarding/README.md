# Can Pip really count words?

**Five minutes, offline · MPL-05 · [#590](https://github.com/Solizardking/Crust/issues/590)**

Pip is a fictional agent advertising a word counter. If its profile matches
a saved receipt, would you trust Pip to count the words in a book?

Start at the root of a local Crust checkout containing this example and
`compiler/`. Use Python 3.10+ (tested with 3.12.16). Substitute your Python
command for `python3` if needed, e.g. `py -3` on Windows. You can disconnect
now. No external packages are needed.

## 1. Create a profile (1 minute)

```sh
python3 -B examples/metaplex-onboarding/replay.py --name Pip
```

[profile.crust](profile.crust) chooses a fictional name and a capability.
The runner creates three snapshots in memory. Read each pair as
`name/claimed-capability`. The receipt is just a local copy of those two fields.

```text
create: profile=Pip/count-words receipt=Pip/count-words -> MATCH
edit: profile=Pip/count-lines receipt=Pip/count-words -> MISMATCH
refresh: profile=Pip/count-lines receipt=Pip/count-lines -> MATCH
```

## 2. Read the evidence (2 minutes)

Cover the results on the right. Compare the names, then the capabilities.

- **Create.** Both fields agree.
- **Edit.** Only the claim changes. The receipt still says `count-words`.
  Seeing `MISMATCH` here is the expected success case.
- **Refresh.** Copy the new claim into the receipt. Both fields agree again.
  How many words did Pip count? **None.** No text was supplied and no
  service ran. Anyone who changes both copies can make them agree.

## 3. Try a different name (1 minute)

```sh
python3 -B examples/metaplex-onboarding/replay.py --name Moss
```

Both copies now say `Moss`. The three results stay the same. If only the
profile said `Moss` and the receipt still said `Pip`, which result would you
expect? Even with identical capabilities, the names must match too.

## 4. Replay the checks (1 minute)

```sh
python3 -B -m compiler check examples/metaplex-onboarding/profile.crust
python3 -B examples/metaplex-onboarding/test_replay.py -v
```

Look for `ok` from the compiler and three passing tests (`OK`). The tests
check both transcripts and compare the Crust result with plain Python
pair equality for all 16 combinations, including the name-only change.

## What this covers

Metaplex links identity to an MPL Core asset and describes services in
discovery metadata. This exercise borrows only the idea of an advertised
service. The two labels have no registry format or endpoint. Agreement
establishes no identity, ownership, authority, freshness or execution.
There are no real assets, credentials, network calls, registrations,
delegations, signatures, broadcasts, deployments or payments.
Independent community research. No official partnership.

## Reproducibility notes

Use this example directory with the [pinned Crust checkout](https://github.com/Solizardking/Crust/tree/ff95c0e48a34893648420ecbff841d88342585fe/compiler).
The compiler receipt test checks the source and the compiler's typed
JSON representation (`ir.dumps`), both UTF-8 with LF and a final newline.
These fingerprints identify the inputs and output of this example.
They are separate from Pip's receipt.

| SHA-256 input | Expected digest |
| --- | --- |
| `profile.crust` | `3df5d59097f717f7723c51c9473cac7bfcf68729a98086158f7139c201966704` |
| Typed JSON | `535da6baa09b04e6cb21cc375bc18ae79d7d4c9b3375b395068d893eb8bd8e02` |

If a digest differs, compare the source and compiler revision before
interpreting the results. The checks cover this fixture only.

Design references · [Crust proposal #582](https://github.com/Solizardking/Crust/blob/8ea38b40c8d97bd37bab4d64dc340205f77a66a5/research/crust-metaplex-agents/README.md)
and [Metaplex Foundation registration guide](https://github.com/metaplex-foundation/developer-hub/blob/7f25b67189da19a69050956b9bc580028cdad6d9/src/pages/en/agents/register-agent.md).
Both are background reading. The example loads neither.

Original example, guide and tests under [Apache-2.0](../../LICENSES/Apache-2.0.txt).
Uses the repository's Apache-2.0 Crust compiler and Python's standard
library. No third-party code, data or assets copied. OpenAI Codex assisted
with design, writing, implementation and testing.
