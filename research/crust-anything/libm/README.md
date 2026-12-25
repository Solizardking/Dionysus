# Crust Anything — CA-10: `rust-lang/libm` Automatic Lowering & Differential Evidence

Independent research submission for **Solizardking/Crust#521 (`CA-10`)**. Not affiliated with or endorsed by `rust-lang/libm`, Blood Anything, or upstream maintainers.

## Pinned Source & Toolchain
- **Source repo:** `https://github.com/rust-lang/libm`
- **Pinned commit:** `8f7436d260f000f054042545bb6e4c0d99fe35b2` (MIT license preserved in `LICENSE-libm-MIT.txt`)
- **Host / OS:** Fedora 44, Linux `x86_64` (8 cores)
- **Python:** `3.14.7`
- **Rust:** `rustc 1.101.0 (4fe83d837 2026-12-22)` / `x86_64-unknown-linux-gnu` (`default-features = false, features = ["force-soft-floats"]`, `CARGO_NET_OFFLINE=true`)
- **Lean:** `4.36.0` (matching `lean-toolchain`)

## Static Inventory vs Stable `force-soft-floats` Build Profile

| Category | Count | Notes |
|---|---:|---|
| Files scanned (`libm/src/math/**/*.rs`) | **168** | Static scan; `33` `#[cfg(test)] mod` blocks excluded |
| Total non-test bodies inventoried | **443** | `413` in `mod.rs`-referenced files + `30` in unreferenced legacy standalone files (`inventory.json`) |
| **Lowered (template-driven, unique `.crust`)** | **44** | Driven by matched `super::generic::<helper>`, `roundeven_impl`, and `nextafter` delegations (`lower_libm.py`; not a general Rust AST compiler; zero hand-ported bodies) |
| — Active in stable `force-soft-floats` profile (`f32`/`f64`) | **30** | Compiled and checked directly against unmodified `rust-lang/libm` (`run_real_libm_check.py`: **`9,012 / 9,012`** exact, `0` mismatches) |
| — Feature-gated `#[cfg(f16_enabled)]` (`unstable-float`, **cfg-inactive on stable `rustc`**) | **14** | Retained in denominator; tested against Python IEEE-754 reference (`differential_report.json`) |
| **Type-checked** (`compiler.interp.load_module`) | **44** | Verified on fresh regeneration in `test_ca10.py` |
| **Executable** (`compiler.interp.call`) | **44** | Pure checked-`u64` arithmetic; `f16`/`f32` out-of-width inputs trap via `CrustTrap` |
| **Runtime-tested** (exact bit-for-bit) | **44** | `30` vs unmodified `rust-lang/libm` crate (`9,012 / 9,012`) + `14` `f16` vs Python IEEE-754 ref (`10,890 / 10,890` in `differential_report.json`) |
| **Standalone Lean model theorems** (Lean 4.36.0 + `Std.Tactic.BVDecide`, zero `sorry`) | **6 functions (10 theorems)** | 6 full equivalence theorems (`fabs`/`copysign` × `f16`/`f32`/`f64`) + 3 structural corollaries + 1 partial `nextafter` lemma (`CA10Proofs.lean`); **standalone model theorems, not compiled-code proofs** |
| **Blocked** (kept in denominator) | **399** | `369` in `mod.rs`-referenced files + `30` in unreferenced legacy standalone files |

### Blocked-Reason Breakdown (399 / 443)
- `support_trait_or_infra`: 151
- `native_float_transcendental_or_bit_ops`: 120
- `unreferenced_legacy_standalone_file`: 30 (files not declared via `mod` in `libm/src/math/mod.rs`)
- `imperative_loop_unsupported_in_core_crust`: 27
- `arch_specific_backend`: 24
- `generic_template_source`: 23
- `float_width_exceeds_u64_f128`: 14
- `arch_dispatch_macro_with_transcendental_or_complex_body`: 5
- `generic_function_signature`: 3
- `macro_invocation_unsupported`: 1
- `non_scalar_or_unsupported_signature`: 1

## Representation & FP Policy (Explicit)
- Crust's core layer (`compiler/typecheck.py`) supports `u64`, `bool`, and `str` only — no native `f16`/`f32`/`f64`/`f128`, bitwise ops, or loops.
- `f16` (16-bit), `f32` (32-bit), and `f64` (64-bit) values are represented as exact unsigned bit patterns inside checked `u64`, with explicit range guards (`assert(x <= MAX_BITS)`) for `f16` and `f32`.
- `f128` remains explicitly blocked because 128-bit values exceed `u64`.
- IEEE-754 `<` handles `±0.0` equality and returns `false` when either operand is NaN.
- `fmin`/`fmax`/`fminimum`/`fmaximum`/`fminimum_num`/`fmaximum_num` return the selected NaN bit pattern unchanged, matching `rustc 1.101.0 -O` on `x86_64` (`libm/src/math/generic/fmin.rs` explicitly excludes sNaN handling).
- `trunc`/`floor`/`ceil` lower exact IEEE-754 rounding via checked `u64` division/modulo by a recursive `_pow2(k)` helper (zero bitwise ops, zero loops, zero overflow/underflow paths for valid in-width inputs).

## Reproducible Commands
Run from repo root (`Solizardking/Crust` fork), with `rust-lang/libm` checked out at `8f7436d260f000f054042545bb6e4c0d99fe35b2`:

```bash
python3 -I -B research/crust-anything/libm/inventory.py <path-to-libm> research/crust-anything/libm/inventory.json
python3 -I -B research/crust-anything/libm/lower_libm.py research/crust-anything/libm/inventory.json research/crust-anything/libm/generated --crust-root .
python3 -I -B research/crust-anything/libm/run_differential.py research/crust-anything/libm/generated/lowering_receipt.json research/crust-anything/libm/differential_report.json --crust-root .
python3 -I -B research/crust-anything/libm/run_real_libm_check.py --libm-root <path-to-libm> --crust-root . --out research/crust-anything/libm/real_libm_crate_receipt.json
python3 -I -B research/crust-anything/libm/test_ca10.py -v
LEAN_NUM_THREADS=1 lean research/crust-anything/libm/CA10Proofs.lean
```

All artifact digests are recorded in `SHA256SUMS.txt` (verified by `test_ca10.py`).
Lean axiom audit (`#print axioms`): zero `sorryAx`, zero Mathlib; each theorem uses `[propext, Classical.choice, Quot.sound]` plus the generated `Std.Tactic.BVDecide` SAT certificate axiom (`*.bv_decide.ax_1_5`).

## Limitations & Scope Caveats
- Scoped subset (`44 / 413` `mod.rs`-referenced bodies = `10.7%`; `44 / 443` total inventoried non-test bodies = `9.9%`) covering pure IEEE-754 bit-level sign/magnitude/comparison/rounding/`rint`/`nextafter` functions. Transcendentals, loops, `arch/` intrinsics, `support/` traits, `fdim` (needs soft-float subtraction), `scalbn` (needs subnormal shift+round), `modf` (returns tuple), and `f128` remain blocked until Crust adds native floats, bitwise ops, tuples, loops, or wider integers.
- Differential checks use benign local synthetic boundary, fractional, and seeded random bit patterns. All `30` `f32`/`f64` functions were verified against the **unmodified `rust-lang/libm` crate** compiled offline (`build.rs` audited: emits `cfg` flags only). `f16` (`14` functions) is verified against a Python IEEE-754 reference because `f16` is feature-gated on stable `rustc`.
- Offline, local synthetic research only — no live systems, deployment, keys, signing, or transactions.

## AI Assistance Disclosure
This submission was built with AI assistance (Antigravity + DeepSeek swarm review via OrcaRouter). Every script, inventory count, lowered `.crust` artifact, `rustc 1.101.0` differential check (`9,012 / 9,012` vs unmodified `libm` crate; `10,890 / 10,890` full suite), and Lean 4.36.0 proof was executed and verified locally on the host listed above and committed with `git commit -s`.
