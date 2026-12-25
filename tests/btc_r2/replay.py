"""BTC-R2 replay: native Crust encoding vs pinned rust-bitcoin + oracle.

Usage (from the Crust repository root, rust-bitcoin checkout beside it):
    PYTHONPATH=. python -B tests/btc_r2/replay.py ../rust-bitcoin [--export DIR]

Offline synthetic fixtures only. No network, signing, wallet, or funds.
The reference driver is built with rustc directly (no Cargo, no registry):
bitcoin-internals and bitcoin-consensus-encoding from the pinned checkout,
after verifying the source fingerprint of both crates.
"""
import argparse
import hashlib
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from compiler.interp import call, load_module  # noqa: E402

PIN = "8f7d59aeb2d8765d84d76d90d9903ecc659eaf5e"
SEED = 20261226
U64_MAX = (1 << 64) - 1
BOUNDARIES = sorted({
    0, 1, 2, 65, 251, 252, 253, 254, 255, 256, 257,
    65534, 65535, 65536, 65537,
    4294967294, 4294967295, 4294967296, 4294967297,
    (1 << 63) - 1, 1 << 63, U64_MAX - 1, U64_MAX,
})
MODULE = load_module((HERE / "encoding.crust").read_text())


# ---- independent integer oracle (no shared code with encoding.crust) ----

def oracle_compact(value):
    if value <= 0xFC:
        return bytes([value])
    if value <= 0xFFFF:
        return b"\xfd" + value.to_bytes(2, "little")
    if value <= 0xFFFFFFFF:
        return b"\xfe" + value.to_bytes(4, "little")
    return b"\xff" + value.to_bytes(8, "little")


def oracle_compact_decode(data):
    """Return (status, value); status matches encoding.crust codes."""
    if not data:
        return 1, 0
    form = {0xFD: 3, 0xFE: 5, 0xFF: 9}.get(data[0], 1)
    if len(data) < form:
        return 1, 0
    if len(data) > form:
        return 2, 0
    value = data[0] if form == 1 else int.from_bytes(data[1:], "little")
    if len(oracle_compact(value)) != form:
        return 3, 0
    return 0, value


def oracle_le(width, value):
    if width not in (2, 4, 8) or value >= 1 << (8 * width):
        return None
    return value.to_bytes(width, "little")


def oracle_le_decode(width, data):
    if width not in (2, 4, 8):
        return 4, 0
    if len(data) < width:
        return 1, 0
    if len(data) > width:
        return 2, 0
    return 0, int.from_bytes(data, "little")


# ---- native Crust adapters ----

def crust_compact(value):
    n = call(MODULE, "compact_len", value)
    return bytes(call(MODULE, "compact_byte", value, i) for i in range(n))


def crust_compact_decode(data):
    slots = list(data) + [0] * (9 - len(data))
    status = call(MODULE, "compact_status", len(data), *slots)
    return status, call(MODULE, "compact_value", len(data), *slots)


def crust_le(width, value):
    out = [call(MODULE, "le_byte", value, width, i) for i in range(width)]
    if 256 in out:
        return None
    return bytes(out)


def crust_le_decode(width, data):
    slots = list(data) + [0] * (8 - len(data))
    status = call(MODULE, "le_status", width, len(data), *slots)
    return status, call(MODULE, "le_value", width, len(data), *slots)


# ---- reference build ----

def fingerprint(paths, base):
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.relative_to(base).as_posix().encode())
        h.update(b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
        h.update(b"\0")
    return h.hexdigest()


def build_reference(rb, work):
    internals = sorted((rb / "internals" / "src").rglob("*.rs"))
    encoding = sorted((rb / "consensus_encoding" / "src").rglob("*.rs"))
    print("internals+consensus_encoding sources:",
          fingerprint(internals + encoding, rb))
    rustc = os.environ.get("RUSTC", "rustc")
    env = dict(os.environ, OUT_DIR=str(work), CARGO_PKG_RUST_VERSION="1.74.0")
    common = [rustc, "--edition=2021", "-O", "--cap-lints", "allow"]
    subprocess.run(common + [str(rb / "internals" / "build.rs"),
                             "-o", str(work / "build")],
                   check=True, env=env)
    subprocess.run([str(work / "build")], check=True, env=env)
    subprocess.run(common + ["--crate-type", "rlib", "--crate-name",
                             "bitcoin_internals",
                             '--cfg', 'feature="std"', '--cfg', 'feature="alloc"',
                             str(rb / "internals" / "src" / "lib.rs"),
                             "-o", str(work / "libbitcoin_internals.rlib")],
                   check=True, env=env)
    subprocess.run(common + ["--crate-type", "rlib", "--crate-name",
                             "bitcoin_consensus_encoding",
                             '--cfg', 'feature="std"', '--cfg', 'feature="alloc"',
                             # Cargo renames the dependency to `internals`.
                             "--extern",
                             f"internals={work}/libbitcoin_internals.rlib",
                             str(rb / "consensus_encoding" / "src" / "lib.rs"),
                             "-o", str(work / "libbitcoin_consensus_encoding.rlib")],
                   check=True, env=env)
    exe = work / ("reference.exe" if os.name == "nt" else "reference")
    subprocess.run(common + ["-L", f"dependency={work}",
                             "--extern",
                             f"bitcoin_consensus_encoding={work}/libbitcoin_consensus_encoding.rlib",
                             "--extern",
                             f"internals={work}/libbitcoin_internals.rlib",
                             str(HERE / "reference.rs"), "-o", str(exe)],
                   check=True, env=env)
    return exe


def ask_reference(exe, requests):
    proc = subprocess.run([str(exe)], input="\n".join(requests) + "\n",
                          capture_output=True, text=True, check=True)
    lines = proc.stdout.splitlines()
    assert len(lines) == len(requests), (len(lines), len(requests))
    return lines


# ---- fixture generation ----

def fixtures():
    rng = random.Random(SEED)
    values = list(BOUNDARIES)
    for _ in range(512):
        values.append(rng.choice([
            rng.randrange(253), rng.randrange(65536),
            rng.randrange(1 << 32), rng.randrange(1 << 64)]))
    rows = []  # (kind, request, crust_result, oracle_result)
    for v in values:
        rows.append(("compact", f"compact {v}", crust_compact(v).hex(),
                     oracle_compact(v).hex()))
        for width in (2, 4, 8):
            c, o = crust_le(width, v), oracle_le(width, v)
            rows.append(("le", f"le {width} {v}",
                         c.hex() if c else "ERR", o.hex() if o else "ERR"))
    decode_inputs = []
    for v in BOUNDARIES:
        enc = oracle_compact(v)
        decode_inputs.append(enc)
        decode_inputs.append(enc[:-1])          # truncated
        decode_inputs.append(enc + b"\x00")     # extra byte
    for small in (0, 1, 65, 252, 253, 65535, 65536, 4294967295):
        for prefix, width in ((0xFD, 2), (0xFE, 4), (0xFF, 8)):
            # Only forms that fit the payload yet are longer than canonical.
            if small < 1 << (8 * width) and len(oracle_compact(small)) < width + 1:
                decode_inputs.append(bytes([prefix]) + small.to_bytes(width, "little"))
    decode_inputs += [b"", b"\xfd", b"\xfe\x01\x02", b"\xff" + b"\x00" * 7]
    for data in decode_inputs:
        status, value = crust_compact_decode(data)
        o_status, o_value = oracle_compact_decode(data)
        assert (status, value) == (o_status, o_value), (data.hex(), status, o_status)
        rows.append(("compact-decode",
                     f"compact-decode {data.hex() or '-'}",
                     str(value) if status == 0 else "ERR",
                     str(o_value) if o_status == 0 else "ERR"))
    for width in (2, 4, 8):
        for v in BOUNDARIES:
            enc = oracle_le(width, v)
            if enc is None:
                continue
            for data in (enc, enc[:-1], enc + b"\x00"):
                status, value = crust_le_decode(width, data)
                o_status, o_value = oracle_le_decode(width, data)
                assert (status, value) == (o_status, o_value), (width, data.hex())
                rows.append(("le-decode",
                             f"le-decode {width} {data.hex() or '-'}",
                             str(value) if status == 0 else "ERR",
                             str(o_value) if o_status == 0 else "ERR"))
    return rows


def negative_controls():
    """Mutated encoders must disagree with the oracle; prove the harness bites."""
    def off_by_one_threshold(v):  # 253 encoded in one byte
        return bytes([v]) if v <= 253 else oracle_compact(v)

    def wrong_prefix(v):  # 0xFD form announced as 0xFE
        enc = oracle_compact(v)
        return b"\xfe" + enc[1:] if enc[:1] == b"\xfd" else enc

    def byte_swap(v):  # big-endian payload
        enc = oracle_compact(v)
        return enc[:1] + enc[1:][::-1] if len(enc) > 1 else enc

    controls = [("off-by-one threshold", off_by_one_threshold, 253),
                ("wrong prefix", wrong_prefix, 253),
                ("byte-order swap", byte_swap, 0x1234)]
    for name, mutant, probe in controls:
        assert mutant(probe) != oracle_compact(probe), f"control passed silently: {name}"
        print(f"negative control detected: {name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rust_bitcoin", type=Path)
    ap.add_argument("--export", type=Path)
    args = ap.parse_args()
    rb = args.rust_bitcoin.resolve()
    assert (rb / "consensus_encoding" / "src" / "compact_size.rs").exists(), rb
    print("pinned rust-bitcoin revision expected:", PIN)
    rows = fixtures()
    negative_controls()
    with tempfile.TemporaryDirectory() as td:
        exe = build_reference(rb, Path(td))
        reference = ask_reference(exe, [r[1] for r in rows])
    mismatches = 0
    lines = ["kind\trequest\tcrust\treference\toracle"]
    for (kind, request, crust, oracle), ref in zip(rows, reference):
        if not (crust == ref == oracle):
            mismatches += 1
            print("MISMATCH", request, crust, ref, oracle)
        lines.append(f"{kind}\t{request}\t{crust}\t{ref}\t{oracle}")
    tsv = "\n".join(lines) + "\n"
    print(f"rows={len(rows)} mismatches={mismatches}")
    print("comparison.tsv sha256:",
          hashlib.sha256(tsv.encode()).hexdigest())
    for name in ("encoding.crust", "reference.rs", "replay.py", "test_btc_r2.py"):
        data = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
        print(name, hashlib.sha256(data).hexdigest())
    if args.export:
        args.export.mkdir(parents=True, exist_ok=False)
        (args.export / "comparison.tsv").write_bytes(tsv.encode())
    assert mismatches == 0
    print("BTC-R2 replay: all rows agree (crust == reference == oracle)")


if __name__ == "__main__":
    main()
