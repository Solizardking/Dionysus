# BTC-R2: canonical encoding utilities for inert numeric fixtures

Offline synthetic research for issue #552. Native Crust utilities for two
narrow deterministic formats — Bitcoin CompactSize and fixed-width
little-endian `u16`/`u32`/`u64` — compared byte-for-byte against a pinned
rust-bitcoin reference and an independent integer oracle. No transactions,
signing, wallet, deployment, network client, or consensus claims.

## What is implemented

`encoding.crust` is original native Crust source. The fn layer has no byte
arrays, so encoders expose length + byte-at-index and decoders take an input
length plus up to nine byte slots (slots past the stated length are ignored).

- `compact_len` / `compact_byte`: 1-byte form up to 252, then 253/254/255
  prefixes with 2/4/8-byte little-endian payloads.
- `compact_status` / `compact_value`: exact-consumption decoding with
  distinct refusal statuses — 1 truncated, 2 extra trailing bytes,
  3 non-canonical (longer than needed), 4 invalid byte slot above 255.
  A value is meaningful only at status 0; refusals return value 0.
- `le_byte` / `le_status` / `le_value`: widths 2/4/8 only. Encoding a value
  too wide for the width, an unsupported width, or an out-of-range index
  returns the sentinel 256, outside the byte range.
- Unsupported, by design: signed integers, floats, big-endian, CompactSize
  as a length prefix with an allocation limit (the reference comparison uses
  the raw-u64 decoder), and every other serialization format.

Note on exact consumption: rust-bitcoin's streaming decoder leaves trailing
bytes unconsumed for the caller; this fixture instead refuses them (status 2),
and the reference driver uses `decode_from_slice_with_decoder`, which also
errors on unconsumed bytes. The two are compared on that exact-consumption
basis, not on streaming behaviour.

## Reproduce

* Crust base: `5eb1c8698d3daa60d10dc33009c689aafca3f6e8` plus this directory.
* External comparison: [rust-bitcoin](https://github.com/rust-bitcoin/rust-bitcoin)
  at `8f7d59aeb2d8765d84d76d90d9903ecc659eaf5e` (same pin as BTC-R1). Use a
  clean, separately obtained checkout. No third-party sources or binaries are
  vendored; the external crates are CC0-1.0.
* Author environment: Linux x86_64, CPython 3.12.3,
  `rustc 1.100.1 (20ddd0171 2026-11-25)`, host `x86_64-unknown-linux-gnu`.
  Python 3.10+ and a working Rust compiler/linker on PATH are required.
  No pip packages or Cargo.

From the Crust root with the pinned rust-bitcoin directory at `../rust-bitcoin`:

```sh
rustc -vV
python3 -V
PYTHONPATH=. python3 -B tests/btc_r2/test_btc_r2.py -v
PYTHONPATH=. python3 -B tests/btc_r2/replay.py ../rust-bitcoin --export ../btc-r2-results
```

`replay.py` fingerprints the `bitcoin-internals` and
`bitcoin-consensus-encoding` sources before building them with rustc directly
(no registry or online dependency resolution), then compares every fixture
three ways: native Crust, the reference driver (`reference.rs`), and an
independent Python integer oracle. `--export` is optional and requires a new
output directory; `comparison.tsv` contains every request and all three
results. CompactSize encode/decode in the driver comes from
`bitcoin-consensus-encoding`; fixed-width little-endian bytes come from std
`to_le_bytes`/`from_le_bytes`, stated here so the provenance is exact.

## Fixtures

- Boundary values: 0, 1, 2, 65, and ±1 neighbours of every width transition
  (252/253, 65535/65536, 4294967295/4294967296), 2^63-1, 2^63, u64::MAX-1,
  u64::MAX — each encoded as CompactSize and as LE 2/4/8 (too-wide LE
  encodings must refuse in all three columns).
- 512 seeded random u64 values (seed 20261226, mixed magnitudes) through the
  same encoders.
- Decoding: every boundary encoding, its truncation by one byte, and itself
  plus one extra byte; every prefix form (253/254/255) carrying small values
  that do not need it (non-canonical refusals); empty and short inputs.
- Negative controls: three mutated encoders (off-by-one width threshold,
  wrong prefix, byte-order swap) must each disagree with the oracle on a
  probe value; a control that passed silently would fail the replay.

| Example | Encoding | Decode |
| --- | --- | --- |
| CompactSize 252 | `fc` | ok, 252 |
| CompactSize 253 | `fdfd00` | ok, 253 |
| CompactSize 65536 | `fe00000100` | ok, 65536 |
| CompactSize u64::MAX | `ffffffffffffffffff` | ok, u64::MAX |
| `fd4200` | — | refused, non-canonical |
| `0100` as CompactSize | — | refused, extra byte |
| LE u32 0x12345678 | `78563412` | ok |
| LE u16 65536 | refused (too wide) | — |

## Receipt

SHA-256 of the submitted sources (LF-normalized). The replay prints the
row count, mismatch count, `comparison.tsv` hash, and the source fingerprint
of the pinned reference crates on every run, so the receipt is regenerated
rather than trusted from this page.

```text
encoding.crust 09118d4d07402f35862527143390a462aa239ff1f62ad8642324d0ece8e56eae
reference.rs   36b3dbe23091a558cb61fbc14e63da03552143f5340c340a0b9e8b29241d9563
replay.py      234de292e275030f5ca548f867b9c89a6e241297d25fd849a62eb75541462be0
test_btc_r2.py d52db9411934a37640386cf07b6e3d81c55541154bf1005210cae393b7ded53d
```

Finite observations only. No formal proof, compiled chain artifact, consensus
equivalence, streaming-decoder equivalence, or error-message equivalence.
This is an independent fixture, not an endorsement by rust-bitcoin.
AI assistance was used for implementation, testing, and documentation;
results were reviewed before submission.
