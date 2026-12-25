# STK-01 | Independent replay of the synthetic Crust stake model

Independent replay for issue [#547](https://github.com/Solizardking/Crust/issues/547),
activated 2026-12-25 in [this comment](https://github.com/Solizardking/Crust/issues/547#issuecomment-8076024746)
as the sole active assignment of @truckmanacompany-stack.

Rebuilds the `StakeRecord` bookkeeping example from
[PR #546](https://github.com/Solizardking/Crust/pull/546) under its pinned compiler,
reproduces the source/ELF/IDL hashes and the scoped 10/10 written-rule receipt,
and adds deterministic ordinary-arithmetic boundary fixtures plus three negative
controls. Offline synthetic evidence only. No claim about real stake, no
deployment, signing or live funds, no upstream endorsement.

AI assistance: Codex/GLM-based agent (Koro) drafted the evidence code and notes;
no maintainer or third-party data was used. Commands below were run locally and
the committed bytes are the ones checked.

## Pinned inputs

- Compiler pin: Crust source revision `70cb54b6d86a9ab56465de844a9b5a422a8e7ef7`.
  Its `compiler/` tree is `c8152a5c2c660a5be1d07236c2960c6a608246ef`, the same tree
  as current `main` at the time of writing (checked: `git rev-parse HEAD:compiler`
  equals `c8152a5c2c660a5be1d07236c2960c6a608246ef` on this checkout).
  The one hash over that tree is
  `f9ef37227143f10508c03384b0e5c53a73ae6c1fc527ba34dd3841debbf8c57e`
  (`compiler/version.py:compiler_sha256`), which is the hash the receipt names.
- Toolchain: Crust 0.1.0, Z3 5.5.0 (z3-solver 5.5.0.0), CPython 3.12.3,
  Linux x86_64. The committed receipt was made on the same toolchain.
- Model source: `research/crust-stake/stake_model.crust`
  SHA-256 `69c52bc3137a20bc1f7f1ae5ac92217f13857307c5e27ec6919c1ef4c7e322e4`.
- Committed artifacts (unchanged, from PR #546):
  `stake_model.proof.json` (schema `crust/program-proof/v1`, 10 rules, status proved)
  and `stake_model.idl.json`.

## Reproduce offline

From the root of a checkout whose `compiler/` tree is the pin, with z3-solver
installed (`python3 -m venv .venv && .venv/bin/pip install z3-solver==5.5.0.0`):

```sh
sha256sum research/crust-stake/stake_model.crust research/crust-stake/stake_model.idl.json
python3 -I -B evidence/stk01/check.py
```

`check.py` takes about 50 s on a 3-core shared VM. It

1. rebuilds the model and compares the source hash, the rebuilt ELF hash and length
   (`a345411dfc02d1cc5db6bcab27114fe87e3085a061e05314cd90a3c7a5ffe952`, 1,704 bytes)
   and the rebuilt IDL bytes against the pinned PR #546 files and the committed
   `evidence/stk01/stake_model.elf`;
2. re-proves the source and checks the 10/10 written rules and the full receipt
   with `verify.program.check_receipt` (only timing fields may differ);
3. runs 33 deterministic boundary fixtures through three independent paths:
   an integer reference in `check.py`, the source meaning
   (`verify.program.meaning`) and the compiled bytes (`verify.exact.Machine`),
   and compares the written `delegated`/`total`/`owner` fields after every
   accepted call;
4. runs three negative controls (one check removed or broken per mutant).

Expected output (observed 2026-12-25):

```text
source 69c52bc3137a ELF a345411dfc02 (1704 bytes) IDL 60f024828807 compiler f9ef37227143: matched
written rules: 10/10 proved; receipt re-check: MATCHES
boundary fixtures: 33/33 matched (integer reference, source meaning and compiled bytes agree)
negative control drop_delegate_remaining_check: not proved (refuted by the prover); failed rules: [('delegate_units', 'always delegated <= total (record: StakeRecord)', 'broken')]
negative control break_open_ensure: not proved (refuted by the prover); failed rules: [('open', 'ensure record.delegated == 1', 'broken')]
negative control drop_release_delegated_check: proved (not refuted by the prover); failed rules: none
negative control drop_release_delegated_check caught by the boundary fixture: reference/source say 6005, mutant bytes exit 2
ALL STK-01 CHECKS OK
```

The official CLI path gives the same bytes and receipt:

```sh
python3 crust program research/crust-stake/stake_model.crust --out-dir /tmp/stk01-out
# stake_model: PROVED. 10 of 10 rules, 1704 bytes
# /tmp/stk01-out/stake_model.so  SHA-256 a345411dfc02...ffe952
python3 crust program research/crust-stake/stake_model.crust \
  --receipt research/crust-stake/stake_model.proof.json
# MATCHES: proved again, 10 rules, the same 1704 bytes
```

The fresh receipt differs from the committed one only in `seconds` (11.9 s here,
1.4 s committed). `stake_model.idl.json` is byte-identical
(`60f024828807450111d6ef93e0e9fbcaae5dddc097403885327c661cdd6cdb97`).

## Boundary fixtures

`delegated` starts at 0 unless a row says otherwise; `total` is the record's total;
`arg` is the instruction argument. Expected codes are the IDL error codes
(6000 wrong owner in delegate, 6001 zero units in delegate, 6002 over remaining,
6003 wrong owner in release, 6004 zero units in release, 6005 over delegated;
1 account flag failure; 2 arithmetic wrap).

| Case | Call | Expected |
| --- | --- | --- |
| init with total 0 and total 1 | open(total=0), open(total=1) | accept, delegated 0 |
| init at u64::MAX | open(total=2^64-1) | accept, delegated 0 |
| first unit | delegate(arg=1, total=1, delegated=0) | accept, delegated 1 |
| exact remaining | delegate(arg=7, total=10, delegated=3) | accept, delegated 10 |
| remaining+1 | delegate(arg=8, total=10, delegated=3) | reject 6002 |
| zero units | delegate(arg=0) / release(arg=0) | reject 6001 / 6004 |
| u64::MAX-adjacent | delegate(arg=1, total=2^64-1, delegated=2^64-2) | accept, delegated 2^64-1 |
| u64::MAX-1 too far | delegate(arg=2, total=2^64-1, delegated=2^64-2) | reject 6002 |
| release to zero | release(arg=10, total=10, delegated=10) | accept, delegated 0 |
| release one over | release(arg=4, total=10, delegated=3) | reject 6005 |
| wrong owner | delegate/release with record.owner != signer | reject 6000 / 6003 |
| missing signer or writable | each instruction with signer=false or writable=false | reject 1 |
| corrupted record delegated > total | delegate(arg=0) -> 6001; delegate(arg=1) -> 2; release(arg=1) -> accept, delegated 5 | as listed |

The full 33-row table is `FIXTURES` in `check.py`. Every row agrees across the
integer reference, the source meaning and the compiled bytes, and rejected calls
leave the record untouched in the compiled machine (`stores` empty).

## Negative controls

| Mutant | Prover | Boundary fixture |
| --- | --- | --- |
| drop `require units <= record.total - record.delegated` | refuted: `always delegated <= total` broken | — |
| `ensure record.delegated == 1` in `open` | refuted: ensure broken | — |
| drop `require units <= record.delegated` in `release_units` | **not refuted** (no written rule bounds the subtraction) | catches it: reference and source say 6005 for release(4>3); mutant bytes wrap to error 2 |

The third row is the scoped limit of the receipt: the prover checks only the
rules written in the source. The fixture table covers what the written rules do not.

## Results and limitations

| Check | Result |
| --- | --- |
| Source hash matches pin | yes (`69c52bc3...e322e4`) |
| Rebuilt ELF hash/length matches pin | yes (`a345411d...ffe952`, 1,704 bytes) |
| IDL bytes match committed file | yes (`60f02482...cdb97`) |
| Proof: rules proved | 10/10 (same list as committed receipt) |
| Receipt re-check (`check_receipt` and `--receipt`) | MATCHES (only `seconds` differs) |
| Boundary fixtures (3 paths agree) | 33/33 |
| Negative controls | 2 refuted by the prover, 1 accepted by the prover and caught by fixtures |

Limitations: this is a replay of a synthetic bookkeeping example, not the Solana
Stake program. The proof trusts Crust's sBPF model, Z3 and the input layout; it
proves the compiled bytes against the meaning of the source and the written
rules only. The fixtures cover 33 hand-written cases, not all inputs; the
integer reference is a separate hand-written model, not a formal specification.
No Rust parity, no real stake, no cluster, no deployment, CU measurement or
validator interaction. `u64` wrap in the corrupted-record delegate case is a
consequence of the written check, reported as observed. No maintainer review
claimed; independent review is required before acceptance.
