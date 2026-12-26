"""BTC-R3 inert header representation round-trip evidence.

Synthetic records only. Compares (a) the native Crust field model in
header.crust via the repository interpreter, (b) an independent Python
structural encoder/decoder, and (c) pinned rust-bitcoin Header and
CompactSize encoding via rust-harness/. No validation or consensus
assurance; no wallet, signing, transaction construction, or network use.
"""
import hashlib
import json
import random
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from compiler.interp import call, load_module  # noqa: E402

MODULE = load_module((HERE / "header.crust").read_text())
U32 = (1 << 32) - 1


def py_encode(h):
    return struct.pack(
        "<I32s32sIII",
        h["version"], bytes.fromhex(h["prev"]), bytes.fromhex(h["merkle"]),
        h["time"], h["bits"], h["nonce"],
    )


def py_decode(b):
    if len(b) != 80:
        raise ValueError("header record must be exactly 80 bytes")
    v, prev, merkle, t, bits, nonce = struct.unpack("<I32s32sIII", b)
    return {"version": v, "prev": prev.hex(), "merkle": merkle.hex(),
            "time": t, "bits": bits, "nonce": nonce}


def py_compact(value):
    if value <= 0xFC:
        return bytes([value])
    if value <= 0xFFFF:
        return b"\xfd" + struct.pack("<H", value)
    if value <= 0xFFFFFFFF:
        return b"\xfe" + struct.pack("<I", value)
    return b"\xff" + struct.pack("<Q", value)


def fixtures():
    rng = random.Random(20261226)
    out = []
    for version in [0, 1, 2, 4, 0x20000000, 0xFFFFFFFF]:
        for time in [0, 1231006505, U32]:
            out.append({"version": version, "prev": "00" * 32,
                        "merkle": "ab" * 32, "time": time,
                        "bits": 0x1D00FFFF, "nonce": 0})
    for bits in [0, 1, 0x1D00FFFF, 0x207FFFFF, U32]:
        for nonce in [0, 1, 2083236893, U32]:
            out.append({"version": 1, "prev": "11" * 32, "merkle": "22" * 32,
                        "time": 1700000000, "bits": bits, "nonce": nonce})
    for _ in range(500):
        out.append({
            "version": rng.randrange(1 << 32),
            "prev": bytes(rng.randrange(256) for _ in range(32)).hex(),
            "merkle": bytes(rng.randrange(256) for _ in range(32)).hex(),
            "time": rng.randrange(1 << 32),
            "bits": rng.randrange(1 << 32),
            "nonce": rng.randrange(1 << 32),
        })
    return out


COMPACT_VALUES = [0, 1, 252, 253, 254, 255, 65535, 65536, 100000,
                  U32, U32 + 1, (1 << 64) - 1]


def main():
    headers = fixtures()
    # Crust model checks.
    assert call(MODULE, "header_len") == 80
    for h in headers:
        assert call(MODULE, "valid_header_fields",
                    h["version"], h["time"], h["bits"], h["nonce"]) is True
    for bad in [U32 + 1, (1 << 64) - 1]:
        assert call(MODULE, "valid_header_fields", bad, 0, 0, 0) is False
        assert call(MODULE, "valid_header_fields", 1, bad, 0, 0) is False
    assert call(MODULE, "supported_header_record_len", 80) is True
    for n in [0, 79, 81, 160]:
        assert call(MODULE, "supported_header_record_len", n) is False
    for v in COMPACT_VALUES:
        assert call(MODULE, "compact_size_len", v) == len(py_compact(v)), v

    # Python structural round-trip.
    encoded = [py_encode(h) for h in headers]
    for h, b in zip(headers, encoded):
        assert len(b) == 80 and py_decode(b) == h
    for bad_len in [79, 81]:
        try:
            py_decode(encoded[0][:79] if bad_len == 79 else encoded[0] + b"\x00")
            raise AssertionError("bad length accepted")
        except ValueError:
            pass

    # Pinned rust-bitcoin differential.
    lines = [f"H {h['version']} {h['prev']} {h['merkle']} {h['time']} "
             f"{h['bits']} {h['nonce']}" for h in headers]
    lines += [f"C {v}" for v in COMPACT_VALUES]
    lines += [f"T {encoded[0][:79].hex()}", f"T {(encoded[0] + b'0').hex()}"]
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--manifest-path",
         str(HERE / "rust-harness" / "Cargo.toml")],
        input="\n".join(lines) + "\n", capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        raise SystemExit(f"rust harness failed: {proc.returncode}")
    out = proc.stdout.strip().splitlines()
    assert len(out) == len(lines), (len(out), len(lines))
    for h, b, line in zip(headers, encoded, out):
        p = line.split()
        assert p[0] == "H" and bytes.fromhex(p[1]) == b, (h, line)
        assert [int(p[2]), p[3], p[4], int(p[5]), int(p[6]), int(p[7])] == \
            [h["version"], h["prev"], h["merkle"], h["time"], h["bits"],
             h["nonce"]]
    for v, line in zip(COMPACT_VALUES, out[len(headers):]):
        assert line.split()[1] == py_compact(v).hex(), v
    assert out[-2] == "T err" and out[-1] == "T err", out[-2:]

    digest = hashlib.sha256(b"".join(encoded)).hexdigest()
    evidence = {
        "slot": "BTC-R3",
        "issue": 553,
        "scope": "inert synthetic block-header representation + CompactSize lengths",
        "headers_checked": len(headers),
        "compact_values_checked": len(COMPACT_VALUES),
        "python_rust_byte_identical": len(headers),
        "crust_model_checks": "all passed",
        "negative_controls": "79-byte and 81-byte records refused by Python and rust-bitcoin; out-of-u32 fields refused by Crust model",
        "encoded_headers_sha256": digest,
        "pinned_rust_bitcoin": "8f7d59aeb2d8765d84d76d90d9903ecc659eaf5e",
        "result": "PASS",
    }
    (HERE / "EVIDENCE.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
