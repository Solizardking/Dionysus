#!/usr/bin/env python3
"""Automatic scoped lowering of rust-lang/libm IEEE-754 bit-level functions to Crust core.

Emits pure checked-u64 `.crust` source programmatically from `inventory.json`
(no hand-ported bodies counted as automatic). Every emitted function is parsed
and type-checked by Crust's real `compiler.interp.load_module()`.

IEEE-754 representation policy:
- f16 (16-bit), f32 (32-bit), f64 (64-bit) values are represented as exact
  unsigned bit patterns in `u64` (range-guarded with `assert(x <= MAX_BITS)` for
  f16 and f32).
- f128 (128-bit) exceeds Crust's `u64` scalar type and stays explicitly blocked.
- Arithmetic uses checked `u64` ops (`+`, `-`, `*`, `/`, `%`, `<`, `<=`, `>`, `>=`)
  with zero overflow/underflow paths for valid in-width bit patterns.
- `fmin`/`fmax`/`fminimum`/`fmaximum`/`fminimum_num`/`fmaximum_num` return the
  selected NaN bit pattern unchanged (matching `rustc 1.101.0 -O` on `x86_64`,
  where `res * 1.0` preserves input NaN payloads/quiet bits; `libm` explicitly
  excludes sNaN handling).
- `trunc`/`floor`/`ceil` lower exact IEEE-754 bit rounding using pure checked
  `u64` division/modulo by a recursive `pow2(k)` helper (zero bitwise ops, zero
  loops, zero overflow/underflow paths for valid in-width bit patterns).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

IEEE_PARAMS = {
    16: {"exp_bits": 5, "mant_bits": 10, "bias": 15, "max_exp": 31, "one_bits": 0x3C00, "neg_one_bits": 0xBC00},
    32: {"exp_bits": 8, "mant_bits": 23, "bias": 127, "max_exp": 255, "one_bits": 0x3F800000, "neg_one_bits": 0xBF800000},
    64: {"exp_bits": 11, "mant_bits": 52, "bias": 1023, "max_exp": 2047, "one_bits": 0x3FF0000000000000, "neg_one_bits": 0xBFF0000000000000},
}


def ieee_consts(width: int) -> dict[str, int]:
    p = IEEE_PARAMS[width]
    exp_bits, mant_bits = p["exp_bits"], p["mant_bits"]
    max_bits = (1 << width) - 1
    sign_mask = 1 << (width - 1)
    exp_mask = ((1 << exp_bits) - 1) << mant_bits
    mant_mod = 1 << mant_bits
    quiet_bit = 1 << (mant_bits - 1)
    quiet_mod = 1 << mant_bits
    return {
        "max_bits": max_bits,
        "sign_mask": sign_mask,
        "exp_mask": exp_mask,
        "exp_bits": exp_bits,
        "mant_bits": mant_bits,
        "mant_mod": mant_mod,
        "bias": p["bias"],
        "max_exp": p["max_exp"],
        "one_bits": p["one_bits"],
        "neg_one_bits": p["neg_one_bits"],
        "quiet_bit": quiet_bit,
        "quiet_mod": quiet_mod,
    }


def _emit_helpers_for_width(width: int) -> str:
    c = ieee_consts(width)
    guard_x = f"    assert(x <= {c['max_bits']});\n" if width < 64 else ""
    return f"""fn _f{width}_mag(x: u64) -> u64 {{
{guard_x}    if x >= {c['sign_mask']} {{ x - {c['sign_mask']} }} else {{ x }}
}}

fn _f{width}_is_nan(x: u64) -> bool {{
    _f{width}_mag(x) > {c['exp_mask']}
}}

fn _f{width}_is_neg(x: u64) -> bool {{
{guard_x}    x >= {c['sign_mask']}
}}

fn _f{width}_canon(x: u64) -> u64 {{
    // Matches rustc -O on x86-64 where `res * 1.0` preserves input NaN payload/quiet bit;
    // libm/src/math/generic/fmin.rs explicitly excludes sNaN handling.
    x
}}

fn _f{width}_lt(x: u64, y: u64) -> bool {{
    let mx: u64 = _f{width}_mag(x);
    let my: u64 = _f{width}_mag(y);
    if mx > {c['exp_mask']} || my > {c['exp_mask']} {{
        false
    }} else if mx == 0 && my == 0 {{
        false
    }} else if x >= {c['sign_mask']} && y < {c['sign_mask']} {{
        true
    }} else if x < {c['sign_mask']} && y >= {c['sign_mask']} {{
        false
    }} else if x < {c['sign_mask']} {{
        x < y
    }} else {{
        x > y
    }}
}}

fn _f{width}_gt(x: u64, y: u64) -> bool {{
    _f{width}_lt(y, x)
}}"""


def lower_function(name: str, helper: str, width: int) -> str:
    c = ieee_consts(width)
    guard_xy = f"    assert(x <= {c['max_bits']});\n    assert(y <= {c['max_bits']});\n" if width < 64 else ""

    if helper == "fabs":
        return (
            f"fn {name}(x: u64) -> u64 {{\n"
            f"    _f{width}_mag(x)\n"
            f"}}"
        )
    guard_y = f"    assert(y <= {c['max_bits']});\n" if width < 64 else ""
    if helper == "copysign":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"{guard_y}"
            f"    let mag: u64 = _f{width}_mag(x);\n"
            f"    if y >= {c['sign_mask']} {{ mag + {c['sign_mask']} }} else {{ mag }}\n"
            f"}}"
        )
    if helper == "fmin":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"{guard_xy}"
            f"    if _f{width}_is_nan(y) {{\n"
            f"        _f{width}_canon(x)\n"
            f"    }} else if _f{width}_is_nan(x) {{\n"
            f"        _f{width}_canon(y)\n"
            f"    }} else if _f{width}_lt(x, y) {{\n"
            f"        x\n"
            f"    }} else {{\n"
            f"        y\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "fmax":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"{guard_xy}"
            f"    if _f{width}_is_nan(x) {{\n"
            f"        _f{width}_canon(y)\n"
            f"    }} else if _f{width}_is_nan(y) {{\n"
            f"        _f{width}_canon(x)\n"
            f"    }} else if _f{width}_lt(x, y) {{\n"
            f"        y\n"
            f"    }} else {{\n"
            f"        x\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "fminimum":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"{guard_xy}"
            f"    if _f{width}_is_nan(x) {{\n"
            f"        _f{width}_canon(x)\n"
            f"    }} else if _f{width}_is_nan(y) {{\n"
            f"        _f{width}_canon(y)\n"
            f"    }} else if _f{width}_lt(x, y) || (x == {c['sign_mask']} && y < {c['sign_mask']}) {{\n"
            f"        x\n"
            f"    }} else {{\n"
            f"        y\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "fmaximum":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"{guard_xy}"
            f"    if _f{width}_is_nan(x) {{\n"
            f"        _f{width}_canon(x)\n"
            f"    }} else if _f{width}_is_nan(y) {{\n"
            f"        _f{width}_canon(y)\n"
            f"    }} else if _f{width}_gt(x, y) || (y == {c['sign_mask']} && x < {c['sign_mask']}) {{\n"
            f"        x\n"
            f"    }} else {{\n"
            f"        y\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "fminimum_num":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"{guard_xy}"
            f"    if _f{width}_is_nan(y) {{\n"
            f"        _f{width}_canon(x)\n"
            f"    }} else if _f{width}_is_nan(x) {{\n"
            f"        _f{width}_canon(y)\n"
            f"    }} else if _f{width}_lt(x, y) || (x == {c['sign_mask']} && y < {c['sign_mask']}) {{\n"
            f"        x\n"
            f"    }} else {{\n"
            f"        y\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "fmaximum_num":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"{guard_xy}"
            f"    if _f{width}_is_nan(x) || _f{width}_lt(x, y) || (x == {c['sign_mask']} && y < {c['sign_mask']}) {{\n"
            f"        _f{width}_canon(y)\n"
            f"    }} else {{\n"
            f"        _f{width}_canon(x)\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "trunc":
        return (
            f"fn {name}(x: u64) -> u64 {{\n"
            f"    let mag: u64 = _f{width}_mag(x);\n"
            f"    let exp_f: u64 = mag / {c['mant_mod']};\n"
            f"    if exp_f >= {c['bias'] + c['mant_bits']} {{\n"
            f"        x\n"
            f"    }} else if exp_f < {c['bias']} {{\n"
            f"        if x >= {c['sign_mask']} {{ {c['sign_mask']} }} else {{ 0 }}\n"
            f"    }} else {{\n"
            f"        let e: u64 = exp_f - {c['bias']};\n"
            f"        let step: u64 = _pow2({c['mant_bits']} - e);\n"
            f"        x - (x % step)\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "floor":
        return (
            f"fn {name}(x: u64) -> u64 {{\n"
            f"    let mag: u64 = _f{width}_mag(x);\n"
            f"    let exp_f: u64 = mag / {c['mant_mod']};\n"
            f"    if exp_f >= {c['bias'] + c['mant_bits']} {{\n"
            f"        x\n"
            f"    }} else if exp_f < {c['bias']} {{\n"
            f"        if x < {c['sign_mask']} {{\n"
            f"            0\n"
            f"        }} else if mag == 0 {{\n"
            f"            {c['sign_mask']}\n"
            f"        }} else {{\n"
            f"            {c['neg_one_bits']}\n"
            f"        }}\n"
            f"    }} else {{\n"
            f"        let e: u64 = exp_f - {c['bias']};\n"
            f"        let step: u64 = _pow2({c['mant_bits']} - e);\n"
            f"        let frac: u64 = x % step;\n"
            f"        if frac == 0 {{\n"
            f"            x\n"
            f"        }} else if x >= {c['sign_mask']} {{\n"
            f"            (x - frac) + step\n"
            f"        }} else {{\n"
            f"            x - frac\n"
            f"        }}\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "ceil":
        return (
            f"fn {name}(x: u64) -> u64 {{\n"
            f"    let mag: u64 = _f{width}_mag(x);\n"
            f"    let exp_f: u64 = mag / {c['mant_mod']};\n"
            f"    if exp_f >= {c['bias'] + c['mant_bits']} {{\n"
            f"        x\n"
            f"    }} else if exp_f < {c['bias']} {{\n"
            f"        if x >= {c['sign_mask']} {{\n"
            f"            {c['sign_mask']}\n"
            f"        }} else if mag == 0 {{\n"
            f"            0\n"
            f"        }} else {{\n"
            f"            {c['one_bits']}\n"
            f"        }}\n"
            f"    }} else {{\n"
            f"        let e: u64 = exp_f - {c['bias']};\n"
            f"        let step: u64 = _pow2({c['mant_bits']} - e);\n"
            f"        let frac: u64 = x % step;\n"
            f"        if frac == 0 {{\n"
            f"            x\n"
            f"        }} else if x < {c['sign_mask']} {{\n"
            f"            (x - frac) + step\n"
            f"        }} else {{\n"
            f"            x - frac\n"
            f"        }}\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "round":
        return (
            f"fn {name}(x: u64) -> u64 {{\n"
            f"    let mag: u64 = _f{width}_mag(x);\n"
            f"    if mag > {c['exp_mask']} {{\n"
            f"        if (x % {c['quiet_mod']}) < {c['quiet_bit']} {{ x + {c['quiet_bit']} }} else {{ x }}\n"
            f"    }} else {{\n"
            f"        let exp_f: u64 = mag / {c['mant_mod']};\n"
            f"        if exp_f >= {c['bias'] + c['mant_bits']} {{\n"
            f"            x\n"
            f"        }} else if exp_f < {c['bias'] - 1} {{\n"
            f"            if x >= {c['sign_mask']} {{ {c['sign_mask']} }} else {{ 0 }}\n"
            f"        }} else if exp_f == {c['bias'] - 1} {{\n"
            f"            if x >= {c['sign_mask']} {{ {c['neg_one_bits']} }} else {{ {c['one_bits']} }}\n"
            f"        }} else {{\n"
            f"            let e: u64 = exp_f - {c['bias']};\n"
            f"            let step: u64 = _pow2({c['mant_bits']} - e);\n"
            f"            let half: u64 = step / 2;\n"
            f"            let frac: u64 = x % step;\n"
            f"            if frac >= half {{\n"
            f"                (x - frac) + step\n"
            f"            }} else {{\n"
            f"                x - frac\n"
            f"            }}\n"
            f"        }}\n"
            f"    }}\n"
            f"}}"
        )
    if helper in ("roundeven", "rint", "rint_round"):
        half_one = (c["bias"] - 1) * c["mant_mod"]
        return (
            f"fn {name}(x: u64) -> u64 {{\n"
            f"    let mag: u64 = _f{width}_mag(x);\n"
            f"    let exp_f: u64 = mag / {c['mant_mod']};\n"
            f"    if exp_f >= {c['bias'] + c['mant_bits']} {{\n"
            f"        x\n"
            f"    }} else if exp_f < {c['bias'] - 1} {{\n"
            f"        if x >= {c['sign_mask']} {{ {c['sign_mask']} }} else {{ 0 }}\n"
            f"    }} else if exp_f == {c['bias'] - 1} {{\n"
            f"        if mag == {half_one} {{\n"
            f"            if x >= {c['sign_mask']} {{ {c['sign_mask']} }} else {{ 0 }}\n"
            f"        }} else {{\n"
            f"            if x >= {c['sign_mask']} {{ {c['neg_one_bits']} }} else {{ {c['one_bits']} }}\n"
            f"        }}\n"
            f"    }} else {{\n"
            f"        let e: u64 = exp_f - {c['bias']};\n"
            f"        let step: u64 = _pow2({c['mant_bits']} - e);\n"
            f"        let half: u64 = step / 2;\n"
            f"        let frac: u64 = x % step;\n"
            f"        let trunc_x: u64 = x - frac;\n"
            f"        let q: u64 = trunc_x / step;\n"
            f"        if frac > half || (frac == half && (q % 2) == 1) {{\n"
            f"            trunc_x + step\n"
            f"        }} else {{\n"
            f"            trunc_x\n"
            f"        }}\n"
            f"    }}\n"
            f"}}"
        )
    if helper == "nextafter":
        return (
            f"fn {name}(x: u64, y: u64) -> u64 {{\n"
            f"    let ax: u64 = _f{width}_mag(x);\n"
            f"    let ay: u64 = _f{width}_mag(y);\n"
            f"    if ax > {c['exp_mask']} {{\n"
            f"        if (x % {c['quiet_mod']}) < {c['quiet_bit']} {{ x + {c['quiet_bit']} }} else {{ x }}\n"
            f"    }} else if ay > {c['exp_mask']} {{\n"
            f"        if (y % {c['quiet_mod']}) < {c['quiet_bit']} {{ y + {c['quiet_bit']} }} else {{ y }}\n"
            f"    }} else if x == y {{\n"
            f"        y\n"
            f"    }} else if ax == 0 {{\n"
            f"        if ay == 0 {{\n"
            f"            y\n"
            f"        }} else if y >= {c['sign_mask']} {{\n"
            f"            {c['sign_mask'] + 1}\n"
            f"        }} else {{\n"
            f"            1\n"
            f"        }}\n"
            f"    }} else if ax > ay || ((x >= {c['sign_mask']}) != (y >= {c['sign_mask']})) {{\n"
            f"        x - 1\n"
            f"    }} else {{\n"
            f"        x + 1\n"
            f"    }}\n"
            f"}}"
        )
    raise ValueError(f"Unsupported helper: {helper}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("inventory_json", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--crust-root", type=Path, default=Path("."))
    args = ap.parse_args()

    sys.path.insert(0, str(args.crust_root.resolve()))
    from compiler.interp import load_module

    inv = json.loads(args.inventory_json.read_text(encoding="utf-8"))
    candidates = [r for r in inv["records"] if r["status"] == "lowerable_ieee754_bits"]
    widths_used = sorted({r["lowering_meta"]["width"] for r in candidates})

    sections = [
        "// Auto-generated by research/crust-anything/libm/lower_libm.py",
        f"// Source: rust-lang/libm @ {inv['pinned_commit']} (License: MIT)",
        "// Representation: exact IEEE-754 bit patterns encoded in checked u64.",
        "// Do NOT hand-edit; regenerate from inventory.json.",
        """fn _pow2(k: u64) -> u64 {
    assert(k <= 63);
    if k == 0 {
        1
    } else if (k % 2) == 0 {
        let h: u64 = _pow2(k / 2);
        h * h
    } else {
        2 * _pow2(k - 1)
    }
}""",
    ]
    for w in widths_used:
        sections.append(_emit_helpers_for_width(w))

    emitted_entries = []
    seen_names = set()
    for r in candidates:
        name = r["name"]
        if name in seen_names:
            continue
        seen_names.add(name)
        meta = r["lowering_meta"]
        code = lower_function(name, meta["helper"], meta["width"])
        sections.append(code)
        emitted_entries.append({
            "id": r["id"],
            "name": name,
            "file": r["file"],
            "line": r["line"],
            "helper": meta["helper"],
            "float_type": meta["float_type"],
            "width": meta["width"],
            "arity": meta["arity"],
            "source_body_sha256": r["body_sha256"],
            "crust_fn_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
            "type_checked": False,
        })

    module_src = "\n\n".join(sections) + "\n"
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_crust = args.out_dir / "libm_core.crust"
    out_crust.write_text(module_src, encoding="utf-8")

    # Parse & type-check the ENTIRE generated module with Crust's real frontend!
    load_module(module_src)
    for e in emitted_entries:
        e["type_checked"] = True

    receipt = {
        "schema": "crust-anything/ca10-lowering/v1",
        "source_repo": inv["source_repo"],
        "pinned_commit": inv["pinned_commit"],
        "license": inv["license"],
        "inventory_total_active_bodies": inv["total_active_bodies"],
        "generated_count": len(emitted_entries),
        "type_checked_count": len(emitted_entries),
        "blocked_count": inv["total_active_bodies"] - len(emitted_entries),
        "hand_ported_counted_as_automatic": 0,
        "artifact_path": str(out_crust),
        "artifact_sha256": hashlib.sha256(module_src.encode("utf-8")).hexdigest(),
        "widths_emitted": widths_used,
        "entries": emitted_entries,
    }
    out_receipt = args.out_dir / "lowering_receipt.json"
    out_receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "generated_count": receipt["generated_count"],
        "type_checked_count": receipt["type_checked_count"],
        "blocked_count": receipt["blocked_count"],
        "total_active_bodies": receipt["inventory_total_active_bodies"],
        "artifact_sha256": receipt["artifact_sha256"],
        "names": [e["name"] for e in emitted_entries],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
