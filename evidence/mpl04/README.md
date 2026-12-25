# MPL-04 | Which results survive a smaller representation?

The same sample owner appears in two negative cases. Updating the URI
returns Core's `notUpdateAuthority`, while an initial identity request
returns Registry's `notAuthority`. Repeating the latter against an existing
row instead returns `duplicateIdentity`. The comparison retains those
distinctions rather than flattening every rejection to false.

## Reproduce locally

Two existing Git checkouts are required, with all referenced blobs available
locally. No package installation, Lake build, external service or account is
used by the replay. Use a local Lean 4.36.0 binary on PATH and CPython 3.14.4.
Run from the submitted Crust checkout. The last two commands assume a POSIX
shell and LF files.

    git rev-parse HEAD:compiler
    python -I -B evidence/mpl04/replay.py ../lean-solana-client
    python -I -B evidence/mpl04/replay.py ../lean-solana-client --emit > replay.csv
    cmp replay.csv evidence/mpl04/observed.csv
    (cd evidence/mpl04 && sha256sum -c SHA256SUMS)

The compiler tree must be `c8152a5c2c660a5be1d07236c2960c6a608246ef`.
If it changed, place this folder under `evidence/` in a clean checkout
of [Crust 5eb1c869](https://github.com/Solizardking/Crust/tree/5eb1c8698d3daa60d10dc33009c689aafca3f6e8).
The harness reads three pinned Git blobs from the second checkout, hashes
them to stderr, and builds temporary Lean modules without using its working
tree or running its build scripts.

Observed on Windows x86_64 with Lean commit
`611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9`. An initial minimal toolchain
extraction lacked Init.ir and stopped before evaluation. Restoring the
official release's IR files fixed setup. Use the complete distribution.
The successful run prints these SHA-256 values for the reference Git blobs:

    0194ac55fb0a9e58616ce5644de6c6efac4572040101edaaacb0706062373686 Metaplex/Core.lean
    be472a12773e0f8aea34460733b87645c971738137ed4eb07c33a82e58e05b1c Metaplex/Registry.lean
    3dbf01fe961d7e1f87c58c343a4df55a5e2ea3024f33b7c0416ca39c4e2d5fec Metaplex/Smoke.lean

## Evidence and correspondence

1. **Selected Lean checks.** From [Smoke.lean](https://github.com/Solizardking/lean-solana-client/blob/01de75c4e38da754983e1436c971552eda28b238/Metaplex/Smoke.lean#L26-L53)
   the harness keeps lines 1–3, 14–21 and 26–53, closing the namespace.
   This checks seven original concrete examples in Lean. It does not run
   the complete smoke suite. Unrelated modules are excluded. The reduced
   import environment may differ in available instances and elaboration.
   A pass here says nothing about the build of the whole upstream file.
2. **Observed values.** [Replay.lean](Replay.lean) calls the pinned
   definitions on the sample values and controlled variations. A successful
   URI update must equal the original structure with only the URI replaced.
   An initial registration must yield one identity with the expected asset,
   owner, URI and empty token. Unexpected shapes or errors produce 99 and fail.
3. **Finite projection.** [slice.crust](slice.crust) is original Crust
   source. The tree interpreter parses, type-checks and evaluates it directly.
   Crust gets only small tags and booleans, never Lean results. It does not
   construct records. [observed.csv](observed.csv) joins on family and input
   (keep leading zeros). A blank smoke line means a new case, not an upstream
   example. Codes are local to a family, not ABI values.

| Family | Input digits, left to right | Result codes | Original lines |
| --- | --- | --- | --- |
| royalty | asset plugin, collection plugin, listed program | 0 rejected, 1 ok | 27, 29 |
| metadata | immutable, matching collection, collection authority rather than owner | 1 URI changed, 2 immutable, 3 notUpdateAuthority | 33, 35 |
| identity | already registered, matching collection, authority rather than owner, empty URI | 1 expected row, 2 duplicateIdentity, 3 collectionMismatch, 4 notAuthority, 5 emptyUri | 44, 45, 51 |

The full Cartesian products give 4×4×2 = 32 royalty cases, 2×2×2 = 8
metadata cases and 2×2×2×2 = 16 identity cases. Removing the 2, 2 and 3
originals leaves 30 + 6 + 13 = 49 additions. The CSV is a reproducibility
receipt, not an independent oracle.

Plugin digits: 0 absent, 1 sample, 2 empty allow-list, 3 empty creator list.
Other digits are flags. Compare royalty 121 with 211 to see precedence:
the asset plugin wins even if the collection would give the opposite
answer. Compare identity 1001, 0001, 0101 and 0111: removing one earlier
failure at a time exposes the next check. Mismatched collection cases
call `registerIdentityV1` directly because `mintAndRegister` constructs a
matching asset. All URI text is inert.

## Limits and attribution

Only the finite decisions are compared. Crust is given the blank flag,
not a URI parser. Structure preservation and the empty token are checked
on the Lean side alone. The original update examples test
success flags; the exact result checks are additional observations. No
equivalence theorem, exhaustive address or string coverage, binary or runtime
parity, actual permissions, ownership changes or operational integration.
No live registration, credential use, signing, deployment or payment.
Independent teaching exercise without affiliation or endorsement.

Reference: [lean-solana-client](https://github.com/Solizardking/lean-solana-client/tree/01de75c4e38da754983e1436c971552eda28b238/Metaplex),
MIT, copyright 2026 @0rdlibrary and lean-solana-client contributors.
The upstream modules and examples remain in that checkout. New files follow
the Crust repository's Apache-2.0 terms. Codex assisted with code, checks
and documentation. Gemini reviewed the evidence design.
