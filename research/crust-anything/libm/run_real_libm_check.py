#!/usr/bin/env python3
"""Deterministic unmodified rust-lang/libm crate differential driver (CA-10).

Copies `real_libm_oracle/` into a temporary build directory (never mutating
tracked files), patches the local path dependency to `--libm-root`, compiles
offline with `CARGO_NET_OFFLINE=true cargo build --release` under
`default-features = false, features = ["force-soft-floats"]`, runs the exact
deterministic query suite for all 30 f32/f64 lowered functions, and writes
per-function outcomes and SHA-256 hashes to `real_libm_crate_receipt.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--libm-root", required=True, type=Path, help="Path to pinned rust-lang/libm checkout")
    ap.add_argument("--crust-root", default=HERE.parents[2], type=Path, help="Path to Crust repo root")
    ap.add_argument("--out", default=HERE / "real_libm_crate_receipt.json", type=Path)
    ap.add_argument("--cargo", default=shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo"))
    ap.add_argument("--rustc", default=shutil.which("rustc") or str(Path.home() / ".cargo" / "bin" / "rustc"))
    args = ap.parse_args()

    libm_root = args.libm_root.resolve()
    crust_root = args.crust_root.resolve()
    libm_crate_dir = libm_root / "libm"
    if not (libm_crate_dir / "Cargo.toml").is_file():
        raise FileNotFoundError(f"Expected libm/Cargo.toml under {libm_root}")

    sys.path.insert(0, str(crust_root))
    sys.path.insert(0, str(HERE))
    from compiler.interp import call, load_module
    import run_differential as rd

    def git_rev(repo: Path) -> str:
        try:
            return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        except Exception:
            return "unknown"

    libm_commit = git_rev(libm_root)
    crust_commit = git_rev(crust_root)
    rustc_ver = subprocess.check_output([args.rustc, "--version"], text=True).strip()
    cargo_ver = subprocess.check_output([args.cargo, "--version"], text=True).strip()
    target_triple = subprocess.check_output(
        [args.rustc, "-vV"], text=True
    )
    target = next((ln.split(": ", 1)[1].strip() for ln in target_triple.splitlines() if ln.startswith("host: ")), "unknown")

    artifact_path = HERE / "generated" / "libm_core.crust"
    artifact_src = artifact_path.read_text(encoding="utf-8")
    artifact_sha = sha256_text(artifact_src)
    mod = load_module(artifact_src)
    rec = json.loads((HERE / "generated" / "lowering_receipt.json").read_text(encoding="utf-8"))

    # Exact deterministic edge-case + seeded random sample sets
    extra32 = [
        struct.unpack("<I", struct.pack("<f", v))[0]
        for v in (
            0.1, -0.1, 0.5, -0.5, 0.9, -0.9, 1.5, -1.5, 2.5, -2.5, 3.5, -3.5,
            1.9999999, -1.9999999, float(2**23 - 1), -float(2**23 - 1),
            float(2**23), -float(2**23), 8388607.5, -8388607.5,
        )
    ]
    extra64 = [
        struct.unpack("<Q", struct.pack("<d", v))[0]
        for v in (
            0.1, -0.1, 0.5, -0.5, 0.9, -0.9, 1.5, -1.5, 2.5, -2.5, 3.5, -3.5,
            1.9999999999999998, -1.9999999999999998, float(2**52 - 1), -float(2**52 - 1),
            float(2**52), -float(2**52), 4503599627370495.5, -4503599627370495.5,
        )
    ]
    f32_s = rd.f32_samples() + extra32
    f64_s = rd.f64_samples() + extra64

    queries: list[str] = []
    meta: list[tuple[str, int, tuple[int, ...]]] = []
    for e in rec["entries"]:
        name, w, ar = e["name"], e["width"], e["arity"]
        if w not in (32, 64):
            continue
        samples = f32_s if w == 32 else f64_s
        b = samples[:22]
        cases = (
            [(x,) for x in samples]
            if ar == 1
            else [(x, y) for x in b for y in b] + [(samples[i], samples[-1 - i]) for i in range(22, len(samples))]
        )
        for tup in cases:
            queries.append(f"{name} {tup[0]}" if ar == 1 else f"{name} {tup[0]} {tup[1]}")
            meta.append((name, w, tup))

    query_blob = "\n".join(queries) + "\n"
    query_sha = sha256_text(query_blob)

    with tempfile.TemporaryDirectory(prefix="ca10-real-libm-") as td:
        tmp = Path(td)
        shutil.copytree(HERE / "real_libm_oracle", tmp / "oracle")
        cargo_toml = tmp / "oracle" / "Cargo.toml"
        cargo_toml.write_text(
            cargo_toml.read_text(encoding="utf-8").replace("<path-to-libm>/libm", str(libm_crate_dir)),
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["CARGO_NET_OFFLINE"] = "true"
        subprocess.run(
            [args.cargo, "build", "--release", "--manifest-path", str(cargo_toml)],
            env=env,
            check=True,
        )
        bin_path = tmp / "oracle" / "target" / "release" / "ca10-real-libm-oracle"
        proc = subprocess.run([str(bin_path)], input=query_blob, text=True, capture_output=True, check=True)

    rust_out_text = proc.stdout
    rust_outputs = [int(ln) for ln in rust_out_text.strip().splitlines()]
    assert len(rust_outputs) == len(meta), "Output count mismatch"

    per_fn: dict[str, dict] = {}
    per_fn_buf: dict[str, list[str]] = {}
    for (name, w, tup), rb in zip(meta, rust_outputs):
        cb = call(mod, name, *tup)
        st = per_fn.setdefault(name, {"width": w, "comparisons": 0, "exact_bit_matches": 0, "mismatches": 0})
        st["comparisons"] += 1
        if cb == rb:
            st["exact_bit_matches"] += 1
        else:
            st["mismatches"] += 1
        per_fn_buf.setdefault(name, []).append(f"{','.join(str(v) for v in tup)}:{rb}:{cb}")

    for name, st in per_fn.items():
        st["output_sha256"] = sha256_text("\n".join(per_fn_buf[name]) + "\n")

    total = len(meta)
    exact = sum(st["exact_bit_matches"] for st in per_fn.values())
    mismatches = sum(st["mismatches"] for st in per_fn.values())

    receipt = {
        "schema": "crust-anything/ca10-real-libm-crate-check/v2",
        "libm_source_repo": "https://github.com/rust-lang/libm",
        "libm_pinned_commit": libm_commit,
        "crust_commit": crust_commit,
        "crust_artifact_sha256": artifact_sha,
        "rustc_version": rustc_ver,
        "cargo_version": cargo_ver,
        "target": target,
        "cargo_features": 'default-features = false, features = ["force-soft-floats"]',
        "cargo_net_offline": True,
        "profile": "release",
        "query_count": len(queries),
        "queries_sha256": query_sha,
        "rust_outputs_sha256": sha256_text(rust_out_text),
        "functions_tested": len(per_fn),
        "widths": [32, 64],
        "comparisons": total,
        "exact_bit_matches": exact,
        "mismatches": mismatches,
        "per_function": per_fn,
        "note": (
            "Compiled directly against unmodified rust-lang/libm crate in a temp dir "
            "(zero runtime deps; build.rs audited: emits cfg flags only). "
            "Includes fractional boundaries, subnormals, signed zeros, infinities, and sNaN/qNaN payloads. "
            "The 14 feature-gated f16 candidates (#[cfg(f16_enabled)], unstable-float) are inactive on "
            "stable rustc force-soft-floats and are tested separately against a Python IEEE-754 reference."
        ),
    }
    args.out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "libm_pinned_commit": libm_commit,
        "functions_tested": len(per_fn),
        "comparisons": total,
        "exact_bit_matches": exact,
        "mismatches": mismatches,
        "queries_sha256": query_sha,
        "rust_outputs_sha256": receipt["rust_outputs_sha256"],
    }, indent=2))
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
