# Crust SVM Notes 🦞

An independent, open-source research collection for the Solana Virtual Machine, inspired by [Anthropic's crypto-notes](https://github.com/anthropics/crypto-notes) and our [curated crypto-notes snapshot](../crypto-notes/). This is a Crust project, not an Anthropic, Solana Foundation or protocol-maintainer endorsement.

Our goal: turn small, precise claims into reproducible evidence that another developer can check offline. Mathematical models, executable comparisons, compiled-program proof receipts and network observations are distinct evidence categories. None alone constitutes a security audit.

## Start here

- [Contributing](CONTRIBUTING.md): the note and evidence format.
- [SVMN-0001: Evidence before assurance](notes/svmn-0001-evidence-before-assurance/README.md): our first index of existing proof artifacts.
- [SVMN-0002: Which post-quantum signatures fit in a Solana transaction?](notes/svmn-0002-pq-signature-sizes/README.md): a worked example with Lean theorems, checked in CI.
- [SVMN-0007 (`SVMN-B05`): Conservative rational error bounds for a synthetic two-stage fixed-point kernel](notes/svmn-0007-bounded-numerical-equivalence/README.md): Z3-checked universal bounds and witnessed negative counterexamples over a declared `u64`-safe domain (accepted 2026-12-24).
- [SVMN-0332: Can identical host objects come from different source bytes?](notes/svmn-0332-host-provenance/README.md) Two clean builds, a comment-only control and a strict JSON reader.
- [SVMN-0333: Exact fee rounding](notes/svmn-0333-exact-fee-rounding/README.md): integer conservation and a rational oracle.
- [SVMN-0335: Can a claim index keep model, compiled-program, fixture and author-reported evidence from borrowing each other's strength?](notes/svmn-0335-evidence-taxonomy/README.md): a stdlib claim-index validator over eight pinned citations and six broken controls.
- [Bounties](BOUNTIES.md): five owner-approved research slots.
- [Research wave snapshot](research-wave.json): conditional activations, public issue references and review status. MCP clients can discover `crust_svm_research_wave` after deployment. The linked issues control current status; the snapshot does not certify proofs or payouts.
- [Note template](templates/note/README.md) and [evidence template](templates/note/EVIDENCE.json).

Keep experiments synthetic and local. No live programs, private keys, signing, broadcasting or real funds. Submit source, provenance and reproducible receipts; describe limitations honestly, including disagreements and unproved statements.

Original contributions in this directory are Apache-2.0. Referenced third-party material retains its own terms. The curated upstream corpus and its licenses are documented in [SYNC_PROVENANCE.md](../docs/sync-provenance.md).
