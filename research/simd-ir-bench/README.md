# Crust Step 1: Typed Host-IR Reduction -> Direct LLVM IR SIMD

Replaces the PR #677 AST-gated C-intrinsic template prototype with a real
typed reduction IR operation (`crust/reduction-ir/v1`) extracted from
`crust/ir/v1` and lowered directly to LLVM IR SIMD (no C SIMD template).

This is **Step 1** (compiler IR + direct LLVM IR backend + local tests and
benchmark). It does **not** claim formal machine-code equivalence proofs
(Step 2), Apple Silicon NEON execution (Step 3), or Crust Query integration
(Step 4). No Solana CU or production deployment claim.

## What changed

- `compiler/reduction_ir.py`: typed `crust/reduction-ir/v1` representation,
  IR analyzer operating on `crust/ir/v1` (arbitrary function names, `u8` /
  `u16` / `u32` / `u64`, `assert` upper/lower bounds, commutative
  `acc + x` / `x + acc`, `let` aliases, `return`), strict validator
  (rejects semantic mutations, oversized tiles such as `65538`, invalid
  strategies, mismatched `max_safe_len`), exact-integer obligation checker,
  and SMT-LIB2 obligation exporter.
- `compiler/codegen_llvm.py`: direct opaque-pointer LLVM IR emitter
  (compatible with LLVM 22) for `split_u16_lanes`, `widen_u64`, and
  `checked_scalar` across `x86_64-avx2`, `x86_64-avx512`,
  `aarch64-neon`, and `scalar-fallback`, with both fast exact-contract
  and `_checked` safe host ABI (null checks + `n > max_safe_len` branch to
  checked `llvm.uadd.with.overflow.i64` scalar fallback).
- `compiler/ir.py`: optional `include_reductions=False` parameter on
  `lower_module()` (default output stays byte-identical).
- `compiler/__main__.py`: `--target reduction-ir` and `--target llvm-ir`
  plus `--reduce-fn`, `--simd-target`, `--simd-strategy`, `--tile-iters`,
  `--unroll`, and `--emit-smt2`.
- `tests/test_host_ir_simd_reduction.py`: unit, refusal, determinism,
  SMT-LIB2 export, CLI, LLVM `llvm-as`/`opt`/`llc` verification, and
  native differential execution tests (including unaligned pointers, null
  checks, tile boundaries, and checked `u64` overflow fallbacks).

## Reproduction

From repository root (using `llvm-as`, `opt`, `llc`, and `clang` from
Solana platform-tools LLVM 22.1.2-rust-dev, plus GCC 14.2.0):

```sh
python3 -m unittest -v tests/test_host_ir_simd_reduction.py tests/test_compiler.py
python3 research/simd-ir-bench/run_bench.py
```

## Local timing receipt

Intel Xeon (Emerald Rapids, AVX2 + AVX-512), `clang 22.1.2-rust-dev` /
LLVM `22.1.2-rust-dev` (`opt -O3` + `llc -O3`), `gcc 14.2.0 -O3`.
Median CPU microseconds per 4,194,304 total `u32` elements across 21
shuffled rounds per size (`raw.csv`, `receipt.json`). Every round verified
exact checksum parity across all 15 implementations (85 correctness cases).

| Length | IR split AVX2 (u1/u2) | IR widen AVX2 (u1/u2) | Clang widen AVX2 (u1/u2) | Clang auto AVX2 | GCC widen AVX2 | IR split AVX-512 (u1/u2) | Clang widen AVX-512 | Clang auto AVX-512 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,024 | 256.84 / 267.02 | 385.20 / 339.75 | 338.79 / 337.52 | 339.77 | 508.87 | 193.08 / 197.61 | 201.90 | 203.26 |
| 65,536 | 294.41 / 284.24 | 385.09 / 340.27 | 340.44 / 340.47 | 340.32 | 507.76 | 186.95 / 177.65 | 196.61 | 197.01 |
| 1,048,576 | 482.68 / 482.30 | 511.45 / 491.21 | 493.41 / 492.23 | 489.92 | 551.45 | 514.60 / 516.29 | 515.97 | 523.71 |
| 4,194,304 | 614.82 / 619.75 | 671.07 / 647.95 | 643.93 / 639.67 | 639.07 | 687.92 | 590.65 / 591.38 | 603.20 | 602.65 |

Honest notes:
- Compute-bound sizes (1,024 and 65,536) show clear wins from compiler-emitted
  LLVM IR `split_u16_lanes` over same-LLVM-22-backend Clang 22 widening
  (**1.32x** AVX2 at 1K, **1.20x** AVX2 u2 at 65K, **1.11x** AVX-512 u2 at
  65K).
- Memory-bound 1M (4 MB) shows AVX-512 tying `clang_widen_avx512`
  (**0.999x** for u2) and **losing** to AVX2 (`514.60 us` vs `482.30 us`,
  **0.937x**). At 4M (16 MB) gains narrow to **1.02x–1.05x**.
- GCC 14.2.0 `widen_avx2` emits `vmovdqu` + `vextracti128` per iteration
  without 2x unrolling, whereas Clang 22 fuses `vpmovzxdq` memory loads and
  unrolls 2x; compare LLVM-emitted IR primarily against Clang 22 for an
  apples-to-apples LLVM backend comparison.
- AArch64 NEON (`usra v*.4s`, `uaddlv d*, v*.4s`) was verified via
  `llvm-as`/`opt`/`llc` assembly emission only; no AArch64 hardware run.
- `z3` is not installed on this box; SMT-LIB2 obligations are exported via
  `--emit-smt2` for Step 2 verification.
