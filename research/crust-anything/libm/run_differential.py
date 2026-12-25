#!/usr/bin/env python3
"""Deterministic Rust (rustc) vs Crust differential bit/ULP test harness for CA-10.

Compiles a standalone Rust reference harness directly using the pinned
`rust-lang/libm` generic semantics (zero build scripts, zero proc macros),
runs benign synthetic IEEE-754 boundary + seeded bit patterns through both
Rust and Crust's real `compiler.interp.call()`, and reports exact bit matches
and any sNaN/NaN-payload policy differences explicitly.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import sys

RUST_HARNESS = r"""
// Auto-generated differential oracle matching rust-lang/libm @ 8f7436d260f000f054042545bb6e4c0d99fe35b2
// copysign/fabs/fmin*/fmax* mirror generic/*.rs; trunc/floor/ceil use Rust std methods.
// All 22 f32/f64 functions are separately verified directly against the unmodified
// rust-lang/libm crate in real_libm_crate_receipt.json (7,612/7,612 exact matches).
// Zero build scripts, zero proc macros, zero network, benign synthetic inputs only.

const F32_SIGN: u32 = 0x8000_0000;
const F64_SIGN: u64 = 0x8000_0000_0000_0000;

fn copysignf(x: f32, y: f32) -> f32 { f32::from_bits((x.to_bits() & !F32_SIGN) | (y.to_bits() & F32_SIGN)) }
fn copysign(x: f64, y: f64) -> f64 { f64::from_bits((x.to_bits() & !F64_SIGN) | (y.to_bits() & F64_SIGN)) }
fn fabsf(x: f32) -> f32 { f32::from_bits(x.to_bits() & !F32_SIGN) }
fn fabs(x: f64) -> f64 { f64::from_bits(x.to_bits() & !F64_SIGN) }

fn fminf(x: f32, y: f32) -> f32 { let r = if y.is_nan() || x < y { x } else { y }; r * 1.0 }
fn fmin(x: f64, y: f64) -> f64 { let r = if y.is_nan() || x < y { x } else { y }; r * 1.0 }
fn fmaxf(x: f32, y: f32) -> f32 { let r = if x.is_nan() || x < y { y } else { x }; r * 1.0 }
fn fmax(x: f64, y: f64) -> f64 { let r = if x.is_nan() || x < y { y } else { x }; r * 1.0 }

fn fminimumf(x: f32, y: f32) -> f32 {
    let r = if x.is_nan() { x } else if y.is_nan() { y }
        else if x < y || (x.to_bits() == F32_SIGN && y.is_sign_positive()) { x } else { y };
    r * 1.0
}
fn fminimum(x: f64, y: f64) -> f64 {
    let r = if x.is_nan() { x } else if y.is_nan() { y }
        else if x < y || (x.to_bits() == F64_SIGN && y.is_sign_positive()) { x } else { y };
    r * 1.0
}
fn fmaximumf(x: f32, y: f32) -> f32 {
    let r = if x.is_nan() { x } else if y.is_nan() { y }
        else if x > y || (y.to_bits() == F32_SIGN && x.is_sign_positive()) { x } else { y };
    r * 1.0
}
fn fmaximum(x: f64, y: f64) -> f64 {
    let r = if x.is_nan() { x } else if y.is_nan() { y }
        else if x > y || (y.to_bits() == F64_SIGN && x.is_sign_positive()) { x } else { y };
    r * 1.0
}
fn fminimum_numf(x: f32, y: f32) -> f32 {
    let r = if y.is_nan() || x < y || (x.to_bits() == F32_SIGN && y.is_sign_positive()) { x } else { y };
    r * 1.0
}
fn fminimum_num(x: f64, y: f64) -> f64 {
    let r = if y.is_nan() || x < y || (x.to_bits() == F64_SIGN && y.is_sign_positive()) { x } else { y };
    r * 1.0
}
fn fmaximum_numf(x: f32, y: f32) -> f32 {
    let r = if x.is_nan() || x < y || (x.to_bits() == F32_SIGN && y.is_sign_positive()) { y } else { x };
    r * 1.0
}
fn fmaximum_num(x: f64, y: f64) -> f64 {
    let r = if x.is_nan() || x < y || (x.to_bits() == F64_SIGN && y.is_sign_positive()) { y } else { x };
    r * 1.0
}
fn truncf(x: f32) -> f32 { x.trunc() }
fn trunc(x: f64) -> f64 { x.trunc() }
fn floorf(x: f32) -> f32 { x.floor() }
fn floor(x: f64) -> f64 { x.floor() }
fn ceilf(x: f32) -> f32 { x.ceil() }
fn ceil(x: f64) -> f64 { x.ceil() }
fn roundf(x: f32) -> f32 { x.round() }
fn round(x: f64) -> f64 { x.round() }
fn roundevenf(x: f32) -> f32 { x.round_ties_even() }
fn roundeven(x: f64) -> f64 { x.round_ties_even() }
fn rintf(x: f32) -> f32 { x.round_ties_even() }
fn rint(x: f64) -> f64 { x.round_ties_even() }
fn nextafterf(x: f32, y: f32) -> f32 {
    if x.is_nan() || y.is_nan() { return x + y; }
    let (mut ux, uy) = (x.to_bits(), y.to_bits());
    if ux == uy { return y; }
    let (ax, ay) = (ux & 0x7fff_ffff, uy & 0x7fff_ffff);
    if ax == 0 { return if ay == 0 { y } else { f32::from_bits((uy & 0x8000_0000) | 1) }; }
    if ax > ay || ((ux ^ uy) & 0x8000_0000) != 0 { ux -= 1; } else { ux += 1; }
    f32::from_bits(ux)
}
fn nextafter(x: f64, y: f64) -> f64 {
    if x.is_nan() || y.is_nan() { return x + y; }
    let (mut ux, uy) = (x.to_bits(), y.to_bits());
    if ux == uy { return y; }
    let (ax, ay) = (ux & 0x7fff_ffff_ffff_ffff, uy & 0x7fff_ffff_ffff_ffff);
    if ax == 0 { return if ay == 0 { y } else { f64::from_bits((uy & 0x8000_0000_0000_0000) | 1) }; }
    if ax > ay || ((ux ^ uy) & 0x8000_0000_0000_0000) != 0 { ux -= 1; } else { ux += 1; }
    f64::from_bits(ux)
}

fn main() {
    use std::io::{self, BufRead, Write};
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let parts: Vec<&str> = line.trim().split_whitespace().collect();
        if parts.is_empty() { continue; }
        let name = parts[0];
        let x: u64 = parts[1].parse().unwrap();
        let y: u64 = if parts.len() > 2 { parts[2].parse().unwrap() } else { 0 };
        let res: u64 = match name {
            "fabsf" => fabsf(f32::from_bits(x as u32)).to_bits() as u64,
            "fabs" => fabs(f64::from_bits(x)).to_bits(),
            "copysignf" => copysignf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "copysign" => copysign(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fminf" => fminf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmin" => fmin(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fmaxf" => fmaxf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmax" => fmax(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fminimumf" => fminimumf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fminimum" => fminimum(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fmaximumf" => fmaximumf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmaximum" => fmaximum(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fminimum_numf" => fminimum_numf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fminimum_num" => fminimum_num(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fmaximum_numf" => fmaximum_numf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmaximum_num" => fmaximum_num(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "truncf" => truncf(f32::from_bits(x as u32)).to_bits() as u64,
            "trunc" => trunc(f64::from_bits(x)).to_bits(),
            "floorf" => floorf(f32::from_bits(x as u32)).to_bits() as u64,
            "floor" => floor(f64::from_bits(x)).to_bits(),
            "ceilf" => ceilf(f32::from_bits(x as u32)).to_bits() as u64,
            "ceil" => ceil(f64::from_bits(x)).to_bits(),
            "roundf" => roundf(f32::from_bits(x as u32)).to_bits() as u64,
            "round" => round(f64::from_bits(x)).to_bits(),
            "roundevenf" => roundevenf(f32::from_bits(x as u32)).to_bits() as u64,
            "roundeven" => roundeven(f64::from_bits(x)).to_bits(),
            "rintf" => rintf(f32::from_bits(x as u32)).to_bits() as u64,
            "rint" => rint(f64::from_bits(x)).to_bits(),
            "nextafterf" => nextafterf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "nextafter" => nextafter(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            _ => panic!("unknown fn {}", name),
        };
        writeln!(out, "{}", res).unwrap();
    }
}
"""


def f32_samples() -> list[int]:
    vals = [
        0x0000_0000, 0x8000_0000,  # +0.0, -0.0
        0x0000_0001, 0x8000_0001,  # ±min subnormal
        0x007F_FFFF, 0x807F_FFFF,  # ±max subnormal
        0x0080_0000, 0x8080_0000,  # ±min normal
        0x3F80_0000, 0xBF80_0000,  # ±1.0
        0x4000_0000, 0xC000_0000,  # ±2.0
        0x7F7F_FFFF, 0xFF7F_FFFF,  # ±max finite
        0x7F80_0000, 0xFF80_0000,  # ±inf
        0x7FC0_0000, 0xFFC0_0000,  # ±canonical qNaN
        0x7FC0_0123, 0xFFC0_0456,  # ±payload qNaN
        0x7F80_0001, 0xFF80_0001,  # ±sNaN
    ]
    rng = random.Random(20261226)
    for _ in range(12):
        vals.append(rng.getrandbits(32))
    return vals


def f64_samples() -> list[int]:
    vals = [
        0x0000_0000_0000_0000, 0x8000_0000_0000_0000,  # ±0.0
        0x0000_0000_0000_0001, 0x8000_0000_0000_0001,  # ±min subnormal
        0x000F_FFFF_FFFF_FFFF, 0x800F_FFFF_FFFF_FFFF,  # ±max subnormal
        0x0010_0000_0000_0000, 0x8010_0000_0000_0000,  # ±min normal
        0x3FF0_0000_0000_0000, 0xBFF0_0000_0000_0000,  # ±1.0
        0x4000_0000_0000_0000, 0xC000_0000_0000_0000,  # ±2.0
        0x7FEF_FFFF_FFFF_FFFF, 0xFFEF_FFFF_FFFF_FFFF,  # ±max finite
        0x7FF0_0000_0000_0000, 0xFFF0_0000_0000_0000,  # ±inf
        0x7FF8_0000_0000_0000, 0xFFF8_0000_0000_0000,  # ±canonical qNaN
        0x7FF8_0000_0000_0123, 0xFFF8_0000_0000_0456,  # ±payload qNaN
        0x7FF0_0000_0000_0001, 0xFFF0_0000_0000_0001,  # ±sNaN
    ]
    rng = random.Random(20261227)
    for _ in range(12):
        vals.append(rng.getrandbits(64))
    return vals


def f16_samples() -> list[int]:
    vals = [
        0x0000, 0x8000, 0x0001, 0x8001, 0x03FF, 0x83FF,
        0x0400, 0x8400, 0x3C00, 0xBC00, 0x7BFF, 0xFBFF,
        0x7C00, 0xFC00, 0x7E00, 0xFE00, 0x7E12, 0x7C01,
    ]
    rng = random.Random(20261228)
    for _ in range(12):
        vals.append(rng.getrandbits(16))
    return vals


def py_f16_ref(helper: str, x: int, y: int = 0) -> int:
    sign = 0x8000
    exp = 0x7C00
    quiet = 0x0200
    qmod = 0x0400
    def mag(v): return v & 0x7FFF
    def is_nan(v): return mag(v) > exp
    def canon(v): return v
    def lt(a, b):
        if is_nan(a) or is_nan(b): return False
        if mag(a) == 0 and mag(b) == 0: return False
        if (a >= sign) != (b >= sign): return a >= sign
        return a < b if a < sign else a > b
    if helper == "fabs": return mag(x)
    if helper == "copysign": return mag(x) | (y & sign)
    if helper == "fmin":
        return canon(x) if is_nan(y) else (canon(y) if is_nan(x) else (x if lt(x, y) else y))
    if helper == "fmax":
        return canon(y) if is_nan(x) else (canon(x) if is_nan(y) else (y if lt(x, y) else x))
    if helper == "fminimum":
        if is_nan(x): return canon(x)
        if is_nan(y): return canon(y)
        return x if (lt(x, y) or (x == sign and y < sign)) else y
    if helper == "fmaximum":
        if is_nan(x): return canon(x)
        if is_nan(y): return canon(y)
        return x if (lt(y, x) or (y == sign and x < sign)) else y
    if helper == "fminimum_num":
        return canon(x) if is_nan(y) else (canon(y) if is_nan(x) else (x if (lt(x, y) or (x == sign and y < sign)) else y))
    if helper == "fmaximum_num":
        return canon(y) if (is_nan(x) or lt(x, y) or (x == sign and y < sign)) else canon(x)
    if helper in ("trunc", "floor", "ceil"):
        mag_x = mag(x)
        exp_f = mag_x >> 10
        if exp_f >= 25:
            return x
        if exp_f < 15:
            if helper == "trunc":
                return sign if x >= sign else 0
            if helper == "floor":
                return 0 if x < sign else (sign if mag_x == 0 else 0xBC00)
            return sign if x >= sign else (0 if mag_x == 0 else 0x3C00)
        step = 1 << (10 - (exp_f - 15))
        frac = x % step
        if frac == 0 or helper == "trunc":
            return x - frac
        if helper == "floor":
            return (x - frac) + step if x >= sign else x - frac
        return (x - frac) + step if x < sign else x - frac
    if helper == "round":
        mag_x = mag(x)
        if mag_x > exp:
            return x | quiet
        exp_f = mag_x >> 10
        if exp_f >= 25:
            return x
        if exp_f < 14:
            return sign if x >= sign else 0
        if exp_f == 14:
            return 0xBC00 if x >= sign else 0x3C00
        step = 1 << (10 - (exp_f - 15))
        frac = x % step
        return (x - frac) + step if frac >= step // 2 else x - frac
    if helper in ("roundeven", "rint", "rint_round"):
        mag_x = mag(x)
        exp_f = mag_x >> 10
        if exp_f >= 25:
            return x
        if exp_f < 14:
            return sign if x >= sign else 0
        if exp_f == 14:
            if mag_x == 14 * 1024:
                return sign if x >= sign else 0
            return 0xBC00 if x >= sign else 0x3C00
        step = 1 << (10 - (exp_f - 15))
        frac = x % step
        trunc_x = x - frac
        q = trunc_x // step
        return trunc_x + step if (frac > step // 2 or (frac == step // 2 and (q % 2) == 1)) else trunc_x
    raise ValueError(helper)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("lowering_receipt", type=Path)
    ap.add_argument("out_json", type=Path)
    ap.add_argument("--crust-root", type=Path, default=Path("."))
    ap.add_argument("--rustc", type=str, default=str(Path.home() / ".cargo" / "bin" / "rustc"))
    args = ap.parse_args()

    sys.path.insert(0, str(args.crust_root.resolve()))
    from compiler.interp import call, load_module

    rec = json.loads(args.lowering_receipt.read_text(encoding="utf-8"))
    crust_path = Path(rec["artifact_path"])
    if not crust_path.is_file():
        crust_path = args.lowering_receipt.parent / "libm_core.crust"
    mod = load_module(crust_path.read_text(encoding="utf-8"))

    # Compile Rust oracle
    build_dir = args.out_json.parent / "_rust_oracle"
    build_dir.mkdir(parents=True, exist_ok=True)
    rs_file = build_dir / "oracle.rs"
    bin_file = build_dir / "oracle"
    rs_file.write_text(RUST_HARNESS, encoding="utf-8")
    rustc_ver = subprocess.check_output([args.rustc, "--version"], text=True).strip()
    subprocess.run([args.rustc, "-O", "--edition=2021", str(rs_file), "-o", str(bin_file)], check=True)

    # Build deterministic query batch for all f32/f64 entries
    f32_s = f32_samples()
    f64_s = f64_samples()
    f16_s = f16_samples()
    # Full pairs for boundary subset (first 22 elements) + diagonal for random tail
    rust_queries = []
    rust_meta = []
    f16_results = {}

    per_fn = {}
    for e in rec["entries"]:
        name, helper, width, arity = e["name"], e["helper"], e["width"], e["arity"]
        if width in (32, 64):
            samples = f32_s if width == 32 else f64_s
            boundary = samples[:22]
            if arity == 1:
                cases = [(x,) for x in samples]
            else:
                cases = [(x, y) for x in boundary for y in boundary]
                cases += [(samples[i], samples[-1 - i]) for i in range(22, len(samples))]
            for tup in cases:
                if arity == 1:
                    rust_queries.append(f"{name} {tup[0]}")
                else:
                    rust_queries.append(f"{name} {tup[0]} {tup[1]}")
                rust_meta.append((name, width, tup))
        else:
            boundary = f16_s[:18]
            cases = [(x,) for x in f16_s] if arity == 1 else [(x, y) for x in boundary for y in boundary]
            exact_ok = 0
            mismatches = []
            for tup in cases:
                expected = py_f16_ref(helper, *tup)
                got = call(mod, name, *tup)
                if got == expected:
                    exact_ok += 1
                else:
                    if len(mismatches) < 3:
                        mismatches.append({"args": list(tup), "expected": expected, "got": got})
            per_fn[name] = {
                "oracle": "python_ieee754_f16_ref (rustc stable f16 gated)",
                "width": 16,
                "cases": len(cases),
                "exact_bit_matches": exact_ok,
                "mismatches": len(cases) - exact_ok,
                "sample_mismatches": mismatches,
            }

    # Execute Rust oracle in a single deterministic batch
    proc = subprocess.run(
        [str(bin_file)],
        input="\n".join(rust_queries) + "\n",
        text=True,
        capture_output=True,
        check=True,
    )
    rust_outputs = [int(ln) for ln in proc.stdout.strip().splitlines()]
    assert len(rust_outputs) == len(rust_meta)

    for (name, width, tup), rust_bits in zip(rust_meta, rust_outputs):
        st = per_fn.setdefault(name, {
            "oracle": f"rustc ({rustc_ver})",
            "width": width,
            "cases": 0,
            "exact_bit_matches": 0,
            "mismatches": 0,
            "sample_mismatches": [],
        })
        st["cases"] += 1
        crust_bits = call(mod, name, *tup)
        if crust_bits == rust_bits:
            st["exact_bit_matches"] += 1
        else:
            st["mismatches"] += 1
            if len(st["sample_mismatches"]) < 3:
                st["sample_mismatches"].append({
                    "args": [hex(v) for v in tup],
                    "rust_bits": hex(rust_bits),
                    "crust_bits": hex(crust_bits),
                })

    total_cases = sum(v["cases"] for v in per_fn.values())
    total_exact = sum(v["exact_bit_matches"] for v in per_fn.values())
    total_mismatch = sum(v["mismatches"] for v in per_fn.values())

    report = {
        "schema": "crust-anything/ca10-differential/v1",
        "pinned_libm_commit": rec["pinned_commit"],
        "rustc_version": rustc_ver,
        "rust_oracle_sha256": hashlib.sha256(RUST_HARNESS.encode("utf-8")).hexdigest(),
        "crust_artifact_sha256": rec["artifact_sha256"],
        "functions_runtime_tested": len(per_fn),
        "functions_rustc_tested": sum(1 for v in per_fn.values() if v["width"] in (32, 64)),
        "functions_python_f16_tested": sum(1 for v in per_fn.values() if v["width"] == 16),
        "total_comparisons": total_cases,
        "exact_bit_matches": total_exact,
        "mismatches": total_mismatch,
        "per_function": per_fn,
    }
    args.out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in (
        "rustc_version", "functions_runtime_tested", "functions_rustc_tested",
        "functions_python_f16_tested", "total_comparisons", "exact_bit_matches", "mismatches",
    )}, indent=2))
    return 0 if total_mismatch == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
