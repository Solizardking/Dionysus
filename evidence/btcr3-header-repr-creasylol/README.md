# BTC-R3 — inert Bitcoin header representation and round-trip evidence

Slot: BTC-R3 (#553), activated for creasylol. Offline synthetic research only.

## What this is

A bounded native Crust representation (`header.crust`) of selected public
block-header fields — version (raw 32-bit pattern), time, bits, nonce, the
80-byte record length, and CompactSize encoded lengths — checked three ways:

1. The Crust model itself, run through the repository interpreter
   (`compiler.interp`): field-range predicates, record-length support, and
   CompactSize lengths.
2. An independent Python structural encoder/decoder
   (`struct` little-endian: version, prev-hash 32 B, merkle-root 32 B, time,
   bits, nonce = 80 bytes) with exact round-trip identity.
3. Pinned rust-bitcoin (`rust-harness/`, `bitcoin-primitives` +
   `bitcoin-consensus-encoding` at rev
   `8f7d59aeb2d8765d84d76d90d9903ecc659eaf5e`, the pin recorded in
   `research/crust-bitcoin/README.md`): `Header` consensus encode/decode and
   `CompactSizeEncoder` bytes compared byte-for-byte with the Python model.

## Results (this run)

- 538 synthetic headers (boundary versions incl. `0x20000000` and
  `0xFFFFFFFF`, boundary times/bits/nonces, plus 500 seeded records,
  seed 20261226): Python and rust-bitcoin encodings byte-identical on all
  538; decoded fields identical; Crust predicates accept all 538.
- 12 CompactSize values (0 … 2^64−1, every length boundary): Crust length,
  Python bytes, and rust-bitcoin bytes agree on all 12.
- Negative controls: 79-byte and 81-byte records refused by both the Python
  decoder and rust-bitcoin `decode_from_slice::<Header>`; out-of-u32 field
  values refused by the Crust model; non-80 record lengths unsupported.
- Two consecutive runs produced identical `EVIDENCE.json`;
  concatenated encoded headers SHA-256
  `24f672cd74e7dcf2c169f0b932457217dc920e4fde75f8d6c53d117fc59e1a26`.

## Reproduce

From the Crust checkout (needs Python 3 and a Rust toolchain; first cargo
run fetches the pinned rust-bitcoin rev):

    python3 evidence/btcr3-header-repr-creasylol/run_evidence.py

Environment used here: Linux x86_64, Python 3.12.3, rustc/cargo 1.100.1,
Crust main `63113fa5ec2fe6f726839971c442e29ecec1617c`.
File SHA-256: `header.crust`
`40c57903c15a52d2a21c513be57beab7a8004348a269d4f8d151699396d4ed41`,
`run_evidence.py`
`3ab0177916ae7d2a8cae8cbf7dd15dfc7b484dd7579736b988ecc5fd0d4c74c7`,
`rust-harness/src/main.rs`
`2bcafbbd0b970241a8be98e116fa6b13159742b38f6ceec95528cd7f885b8b6c`.

## Limitations / unsupported

- Structural representation only: no header validation, proof-of-work or
  target checking, timestamp rules, merkle computation, or consensus
  assurance of any kind. rust-bitcoin itself does not guarantee consensus
  equivalence (per `research/crust-bitcoin/README.md`).
- Hash fields are opaque 32-byte synthetic patterns; display-order
  (reversed-hex) conversion is out of scope.
- No transaction representation, scripts, witness/SegWit formats, signing,
  wallet, broadcast, or network behaviour. CompactSize is checked for
  encoding/length only, not non-canonical decoding.
- The Crust model carries fields as u64 raw patterns; it does not itself
  serialise bytes (the Python/Rust harnesses do).

AI assistance disclosure: prepared with Muse (agent); all commands above
were run locally and results recorded as observed.
