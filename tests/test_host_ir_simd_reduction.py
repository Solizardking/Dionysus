"""Unit, verifier, CLI, and native differential tests for typed host-IR SIMD reductions."""
from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler import interp
from compiler.codegen_llvm import emit_llvm_ir
from compiler.errors import CompileError
from compiler.ir import dumps, lower_module
from compiler.parser import parse_source
from compiler.reduction_ir import (
    REDUCTION_SCHEMA,
    SIMD_TARGETS,
    U16_MAX,
    U32_MAX,
    U8_MAX,
    analyze_fn_ir,
    build_reduction_ir,
    export_smtlib2,
    extract_reductions,
    safe_max_len,
    validate_reduction_ir,
)
from compiler.typecheck import U64_MAX, check_module

REPO_ROOT = Path(__file__).resolve().parent.parent

SPLIT_SRC = """
fn add_u32(acc: u64, x: u64) -> u64 {
    assert(x <= 4294967295);
    acc + x
}
"""

MULTI_SRC = """
fn custom_u32_sum(total: u64, item: u64) -> u64 {
    assert(item < 4294967296);
    item + total
}

fn tight_u16_sum(acc: u64, x: u64) -> u64 {
    assert(x >= 0);
    assert(x <= 65535);
    let out = acc + x;
    return out;
}

fn small_u8_sum(acc: u64, x: u64) -> u64 {
    let hi = 255;
    assert(x <= hi);
    acc + x
}

fn unguarded_u64_sum(acc: u64, x: u64) -> u64 {
    acc + x
}

fn barely_over_u32(acc: u64, x: u64) -> u64 {
    assert(x <= 4294967296);
    acc + x
}

fn multi_guard_tight(acc: u64, x: u64) -> u64 {
    assert(x <= 4294967295 && x <= 1000);
    acc + x
}

fn zero_only(acc: u64, x: u64) -> u64 {
    assert(x <= 0);
    acc + x
}
"""


def _load_ir(source: str, *, include_reductions: bool = False) -> dict:
    mod = parse_source(source)
    prots = check_module(mod)
    return lower_module(mod, prots, include_reductions=include_reductions)


def _find_llvm_tool(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidates = [
        Path.home() / ".cache/solana/v1.58/platform-tools/rust/lib/rustlib/x86_64-unknown-linux-gnu/bin" / name,
        Path.home() / ".cache/solana/v1.57/platform-tools/rust/lib/rustlib/x86_64-unknown-linux-gnu/bin" / name,
    ]
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    return None


class TypedReductionIRTests(unittest.TestCase):
    def test_default_ir_v1_unchanged(self):
        ir = _load_ir(SPLIT_SRC)
        self.assertEqual(ir["schema"], "crust/ir/v1")
        self.assertNotIn("reductions", ir)
        ir2 = _load_ir(SPLIT_SRC, include_reductions=True)
        self.assertEqual(len(ir2["reductions"]), 1)
        self.assertEqual(ir2["reductions"][0]["schema"], REDUCTION_SCHEMA)

    def test_extracts_arbitrary_names_and_widths(self):
        ir = _load_ir(MULTI_SRC)
        reds = {r["name"]: r for r in extract_reductions(ir, target="x86_64-avx2")}
        self.assertEqual(reds["custom_u32_sum"]["elem_type"], "u32")
        self.assertEqual(reds["custom_u32_sum"]["elem_max"], U32_MAX)
        self.assertEqual(reds["custom_u32_sum"]["strategy"], "split_u16_lanes")
        self.assertEqual(reds["custom_u32_sum"]["vector_lanes"], 8)
        self.assertEqual(reds["custom_u32_sum"]["overflow_guard"]["max_safe_len"], (1 << 32) + 1)

        self.assertEqual(reds["tight_u16_sum"]["elem_type"], "u16")
        self.assertEqual(reds["tight_u16_sum"]["strategy"], "widen_u64")
        self.assertEqual(reds["tight_u16_sum"]["elem_max"], U16_MAX)

        self.assertEqual(reds["small_u8_sum"]["elem_type"], "u8")
        self.assertEqual(reds["small_u8_sum"]["strategy"], "widen_u64")
        self.assertEqual(reds["small_u8_sum"]["elem_max"], U8_MAX)

        self.assertEqual(reds["unguarded_u64_sum"]["elem_type"], "u64")
        self.assertEqual(reds["unguarded_u64_sum"]["strategy"], "checked_scalar")
        self.assertEqual(reds["unguarded_u64_sum"]["overflow_guard"]["max_safe_len"], 1)

        # 2^32 exceeds U32_MAX: must NOT lower to split_u16_lanes or widen_u64
        self.assertEqual(reds["barely_over_u32"]["elem_type"], "u64")
        self.assertEqual(reds["barely_over_u32"]["strategy"], "checked_scalar")

        self.assertEqual(reds["multi_guard_tight"]["elem_type"], "u16")
        self.assertEqual(reds["multi_guard_tight"]["elem_max"], 1000)

        self.assertEqual(reds["zero_only"]["elem_type"], "u8")
        self.assertEqual(reds["zero_only"]["elem_max"], 0)
        self.assertEqual(reds["zero_only"]["overflow_guard"]["max_safe_len"], U64_MAX)

        for r in reds.values():
            self.assertTrue(r["obligations"]["all_passed"], r["name"])

    def test_semantic_mutations_rejected(self):
        bad_sources = [
            "fn bad_sub(acc: u64, x: u64) -> u64 { assert(x <= 4294967295); acc - x }",
            "fn bad_mul(acc: u64, x: u64) -> u64 { assert(x <= 4294967295); acc * x }",
            "fn bad_off(acc: u64, x: u64) -> u64 { assert(x <= 4294967295); acc + x + 1 }",
            "fn bad_arity(acc: u64) -> u64 { acc }",
            "fn bad_type(acc: u64, x: bool) -> u64 { acc }",
            "fn bad_ret(acc: u64, x: u64) -> bool { acc == x }",
            "fn bad_guard(acc: u64, x: u64) -> u64 { assert(x != 5); acc + x }",
            "fn bad_acc_guard(acc: u64, x: u64) -> u64 { assert(acc <= 10); acc + x }",
            "fn bad_contra(acc: u64, x: u64) -> u64 { assert(x <= 10); assert(x >= 20); acc + x }",
            "fn bad_neg(acc: u64, x: u64) -> u64 { assert(x < 0); acc + x }",
            "fn bad_alias(acc: u64, x: u64) -> u64 { assert(x <= 4294967295); let a = acc + 1; a + x }",
        ]
        for src in bad_sources:
            ir = _load_ir(src)
            fn_ir = ir["functions"][0]
            analysis = analyze_fn_ir(fn_ir)
            self.assertFalse(analysis["eligible"], f"should reject: {src}")
            self.assertTrue(analysis["reason"])

    def test_tile_bound_and_strategy_validation(self):
        ir = _load_ir(SPLIT_SRC)
        analysis = analyze_fn_ir(ir["functions"][0])

        # Exact max provable tile_iters for lo_max=65535 is 65537 (65537*65535 = 4,294,901,760 + 65535 = 4,294,967,295 == U32_MAX).
        r_max = build_reduction_ir(analysis, target="x86_64-avx2", strategy="split_u16_lanes", tile_iters=65537)
        self.assertTrue(r_max["obligations"]["all_passed"])

        # 65538 overflows a 32-bit lane: must be rejected!
        with self.assertRaises(CompileError):
            build_reduction_ir(analysis, target="x86_64-avx2", strategy="split_u16_lanes", tile_iters=65538)

        # Oversized element bound must reject SIMD strategies.
        over_ir = _load_ir("fn f(acc: u64, x: u64) -> u64 { assert(x <= 4294967296); acc + x }")
        over_a = analyze_fn_ir(over_ir["functions"][0])
        for bad_strat in ("split_u16_lanes", "widen_u64"):
            with self.assertRaises(CompileError):
                build_reduction_ir(over_a, target="x86_64-avx2", strategy=bad_strat)

        # Mismatched max_safe_len must fail validation.
        r_bad = dict(r_max)
        r_bad["overflow_guard"] = dict(r_max["overflow_guard"], max_safe_len=safe_max_len(U32_MAX) + 1)
        with self.assertRaises(CompileError):
            validate_reduction_ir(r_bad)

        # split_u16_lanes on scalar-fallback must fail.
        with self.assertRaises(CompileError):
            build_reduction_ir(analysis, target="scalar-fallback", strategy="split_u16_lanes")

    def test_determinism_and_smtlib_export(self):
        ir = _load_ir(SPLIT_SRC)
        a = analyze_fn_ir(ir["functions"][0])
        r1 = build_reduction_ir(a, target="x86_64-avx2", strategy="split_u16_lanes")
        r2 = build_reduction_ir(a, target="x86_64-avx2", strategy="split_u16_lanes")
        self.assertEqual(dumps(r1), dumps(r2))
        self.assertEqual(emit_llvm_ir(r1), emit_llvm_ir(r2))
        smt = export_smtlib2(r1)
        self.assertEqual(smt, export_smtlib2(r2))
        self.assertIn("u32_decomposition", smt)
        self.assertIn("oversized tile", smt)
        self.assertEqual(smt.count("(check-sat)"), 6)

    def test_cli_targets_and_rejections(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "r.crust"
            src.write_text(SPLIT_SRC, encoding="utf-8")
            out_ir = Path(td) / "r.red.json"
            out_ll = Path(td) / "r.ll"
            out_smt = Path(td) / "r.smt2"

            cp = subprocess.run(
                [sys.executable, "-m", "compiler", "compile", str(src),
                 "--target", "reduction-ir", "--simd-target", "x86_64-avx512",
                 "--out", str(out_ir), "--emit-smt2", str(out_smt)],
                cwd=REPO_ROOT, capture_output=True, text=True,
            )
            self.assertEqual(cp.returncode, 0, cp.stderr)
            self.assertIn('"crust/reduction-ir/v1"', out_ir.read_text(encoding="utf-8"))
            self.assertIn("(check-sat)", out_smt.read_text(encoding="utf-8"))

            cp2 = subprocess.run(
                [sys.executable, "-m", "compiler", "compile", str(src),
                 "--target", "llvm-ir", "--simd-target", "aarch64-neon",
                 "--simd-strategy", "split_u16_lanes", "--out", str(out_ll)],
                cwd=REPO_ROOT, capture_output=True, text=True,
            )
            self.assertEqual(cp2.returncode, 0, cp2.stderr)
            self.assertIn("<4 x i32>", out_ll.read_text(encoding="utf-8"))

            # Oversized tile must exit 1 with diagnostic on stderr.
            cp3 = subprocess.run(
                [sys.executable, "-m", "compiler", "compile", str(src),
                 "--target", "llvm-ir", "--tile-iters", "65538",
                 "--out", str(Path(td) / "bad.ll")],
                cwd=REPO_ROOT, capture_output=True, text=True,
            )
            self.assertEqual(cp3.returncode, 1)
            self.assertIn("overflow", cp3.stderr.lower())


class LlvmVerifyAndDifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.llvm_as = _find_llvm_tool("llvm-as")
        cls.opt = _find_llvm_tool("opt")
        cls.llc = _find_llvm_tool("llc")
        cls.gcc = shutil.which("gcc")

    def _require_llvm(self):
        if not (self.llvm_as and self.opt and self.llc):
            self.skipTest("llvm-as/opt/llc not available")

    def test_verify_all_targets_and_strategies(self):
        self._require_llvm()
        ir = _load_ir(MULTI_SRC)
        analyses = {f["name"]: analyze_fn_ir(f) for f in ir["functions"]}
        cases = [
            ("custom_u32_sum", "x86_64-avx2", "split_u16_lanes", 1, r"vpaddd.*%ymm"),
            ("custom_u32_sum", "x86_64-avx2", "split_u16_lanes", 2, r"vpaddd.*%ymm"),
            ("custom_u32_sum", "x86_64-avx2", "widen_u64", 1, r"vpaddq.*%ymm"),
            ("custom_u32_sum", "x86_64-avx512", "split_u16_lanes", 1, r"%zmm"),
            ("custom_u32_sum", "x86_64-avx512", "widen_u64", 1, r"%zmm"),
            ("custom_u32_sum", "aarch64-neon", "split_u16_lanes", 1, r".4s"),
            ("custom_u32_sum", "aarch64-neon", "widen_u64", 1, r".2d"),
            ("tight_u16_sum", "x86_64-avx2", "widen_u64", 1, r"%ymm"),
            ("small_u8_sum", "x86_64-avx2", "widen_u64", 1, r"%ymm"),
            ("unguarded_u64_sum", "scalar-fallback", "checked_scalar", 1, r"ud2"),
        ]
        with tempfile.TemporaryDirectory() as td:
            for fn, tgt, strat, unroll, pattern in cases:
                red = build_reduction_ir(analyses[fn], target=tgt, strategy=strat, unroll=unroll)
                ll_text = emit_llvm_ir(red)
                ll_path = Path(td) / f"{fn}_{tgt}_{strat}_u{unroll}.ll"
                bc_path = ll_path.with_suffix(".bc")
                opt_path = ll_path.with_suffix(".opt.bc")
                s_path = ll_path.with_suffix(".s")
                ll_path.write_text(ll_text, encoding="utf-8")
                subprocess.run([self.llvm_as, str(ll_path), "-o", str(bc_path)], check=True)
                subprocess.run([self.opt, "-passes=verify", "-disable-output", str(bc_path)], check=True)
                subprocess.run([self.opt, "-O3", str(bc_path), "-o", str(opt_path)], check=True)
                subprocess.run([self.llc, "-O3", str(opt_path), "-o", str(s_path)], check=True)
                asm = s_path.read_text(encoding="utf-8")
                self.assertRegex(asm, pattern, f"{fn}/{tgt}/{strat}/u{unroll} missing {pattern}")

    def test_native_differential_and_fallbacks(self):
        self._require_llvm()
        if not self.gcc:
            self.skipTest("gcc not available")
        # Check CPU flags before executing AVX-512 code.
        cpu_flags = Path("/proc/cpuinfo").read_text(encoding="utf-8")
        has_avx2 = " avx2 " in f" {cpu_flags} "
        has_avx512 = all(f" {f} " in f" {cpu_flags} " for f in ("avx512f", "avx512dq", "avx512bw", "avx512vl"))
        if not has_avx2:
            self.skipTest("host CPU lacks AVX2")

        ir = _load_ir(MULTI_SRC)
        analyses = {f["name"]: analyze_fn_ir(f) for f in ir["functions"]}
        interp_mod = interp.load_module(MULTI_SRC)

        # Confirm Crust interpreter matches exact integer sum on boundary scalar inputs.
        for x in (0, 1, 255, 65535, 65536, U32_MAX):
            self.assertEqual(interp.call(interp_mod, "custom_u32_sum", 12345, x), 12345 + x)

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            objs = []
            # Compile small-tile split_u16_lanes (tile_iters=4 -> tile_elems=32/64) to exercise multi-tile folds cheaply.
            configs = [
                ("u32_split_avx2_t4", "custom_u32_sum", "x86_64-avx2", "split_u16_lanes", 4, 1),
                ("u32_split_avx2_u2_t5", "custom_u32_sum", "x86_64-avx2", "split_u16_lanes", 5, 2),
                ("u32_split_avx2_full", "custom_u32_sum", "x86_64-avx2", "split_u16_lanes", 65536, 1),
                ("u32_widen_avx2_u1", "custom_u32_sum", "x86_64-avx2", "widen_u64", None, 1),
                ("u32_widen_avx2_u2", "custom_u32_sum", "x86_64-avx2", "widen_u64", None, 2),
                ("u16_widen_avx2", "tight_u16_sum", "x86_64-avx2", "widen_u64", None, 1),
                ("u8_widen_avx2", "small_u8_sum", "x86_64-avx2", "widen_u64", None, 1),
                ("u64_checked", "unguarded_u64_sum", "scalar-fallback", "checked_scalar", None, 1),
            ]
            if has_avx512:
                configs += [
                    ("u32_split_avx512_t4", "custom_u32_sum", "x86_64-avx512", "split_u16_lanes", 4, 1),
                    ("u32_split_avx512_u2_t5", "custom_u32_sum", "x86_64-avx512", "split_u16_lanes", 5, 2),
                    ("u32_widen_avx512_u1", "custom_u32_sum", "x86_64-avx512", "widen_u64", None, 1),
                    ("u32_widen_avx512_u2", "custom_u32_sum", "x86_64-avx512", "widen_u64", None, 2),
                    ("u16_widen_avx512", "tight_u16_sum", "x86_64-avx512", "widen_u64", None, 1),
                    ("u8_widen_avx512", "small_u8_sum", "x86_64-avx512", "widen_u64", None, 1),
                ]

            for label, fn, tgt, strat, tile, unroll in configs:
                red = build_reduction_ir(analyses[fn], target=tgt, strategy=strat, tile_iters=tile, unroll=unroll)
                ll_text = emit_llvm_ir(red)
                # Give each object unique symbol names so all variants link together.
                base_sym = f"crust_reduce_{fn}_{strat}"
                ll_text = ll_text.replace(f"@{base_sym}_checked", f"@fn_{label}_checked")
                ll_text = ll_text.replace(f"@{base_sym}(", f"@fn_{label}(")
                ll_p = td_p / f"{label}.ll"
                bc_p = td_p / f"{label}.bc"
                opt_p = td_p / f"{label}.opt.bc"
                o_p = td_p / f"{label}.o"
                ll_p.write_text(ll_text, encoding="utf-8")
                subprocess.run([self.llvm_as, str(ll_p), "-o", str(bc_p)], check=True)
                subprocess.run([self.opt, "-O3", str(bc_p), "-o", str(opt_p)], check=True)
                subprocess.run([self.llc, "-O3", "-filetype=obj", str(opt_p), "-o", str(o_p)], check=True)
                objs.append(str(o_p))

            # Build C differential driver.
            decls = []
            u32_calls = []
            u16_calls = []
            u8_calls = []
            for label, fn, *_ in configs:
                if fn == "custom_u32_sum":
                    decls.append(f"extern uint64_t fn_{label}(const uint32_t*, size_t);")
                    decls.append(f"extern int32_t fn_{label}_checked(const uint32_t*, size_t, uint64_t*);")
                    u32_calls.append(f'  check_u32("{label}", fn_{label}, fn_{label}_checked, p, n, ref);')
                elif fn == "tight_u16_sum":
                    decls.append(f"extern uint64_t fn_{label}(const uint16_t*, size_t);")
                    decls.append(f"extern int32_t fn_{label}_checked(const uint16_t*, size_t, uint64_t*);")
                    u16_calls.append(f'  check_u16("{label}", fn_{label}, fn_{label}_checked, p16, n, ref16);')
                elif fn == "small_u8_sum":
                    decls.append(f"extern uint64_t fn_{label}(const uint8_t*, size_t);")
                    decls.append(f"extern int32_t fn_{label}_checked(const uint8_t*, size_t, uint64_t*);")
                    u8_calls.append(f'  check_u8("{label}", fn_{label}, fn_{label}_checked, p8, n, ref8);')
                else:
                    decls.append(f"extern uint64_t fn_{label}(const uint64_t*, size_t);")
                    decls.append(f"extern int32_t fn_{label}_checked(const uint64_t*, size_t, uint64_t*);")

            harness = f"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
{chr(10).join(decls)}
static uint64_t rng = 1729;
static uint32_t next32(void) {{ rng ^= rng<<13; rng ^= rng>>7; rng ^= rng<<17; return (uint32_t)rng; }}
static int checks = 0;
static void check_u32(const char *lbl, uint64_t (*f)(const uint32_t*,size_t), int32_t (*fc)(const uint32_t*,size_t,uint64_t*), const uint32_t *p, size_t n, uint64_t ref) {{
  uint64_t a = f(p, n);
  uint64_t b = 0xdeadbeefULL;
  int32_t rc = fc(p, n, &b);
  if (a != ref || rc != 0 || b != ref) {{
    fprintf(stderr, "FAIL u32 %s n=%zu a=%llu b=%llu rc=%d ref=%llu\\n", lbl, n, (unsigned long long)a, (unsigned long long)b, rc, (unsigned long long)ref);
    exit(1);
  }}
  checks++;
}}
static void check_u16(const char *lbl, uint64_t (*f)(const uint16_t*,size_t), int32_t (*fc)(const uint16_t*,size_t,uint64_t*), const uint16_t *p, size_t n, uint64_t ref) {{
  uint64_t a = f(p, n), b = 0; int32_t rc = fc(p, n, &b);
  if (a != ref || rc != 0 || b != ref) {{ fprintf(stderr, "FAIL u16 %s n=%zu\\n", lbl, n); exit(1); }}
  checks++;
}}
static void check_u8(const char *lbl, uint64_t (*f)(const uint8_t*,size_t), int32_t (*fc)(const uint8_t*,size_t,uint64_t*), const uint8_t *p, size_t n, uint64_t ref) {{
  uint64_t a = f(p, n), b = 0; int32_t rc = fc(p, n, &b);
  if (a != ref || rc != 0 || b != ref) {{ fprintf(stderr, "FAIL u8 %s n=%zu\\n", lbl, n); exit(1); }}
  checks++;
}}
int main(void) {{
  size_t max_n = 65536 * 8 + 13;
  uint8_t *raw = malloc((max_n + 4) * sizeof(uint32_t));
  uint32_t *p = (uint32_t*)raw;
  uint16_t *p16 = malloc(max_n * sizeof(uint16_t));
  uint8_t *p8 = malloc(max_n * sizeof(uint8_t));
  if (!raw || !p16 || !p8) return 2;
  size_t sizes[] = {{0,1,2,3,4,7,8,9,15,16,17,31,32,33,39,40,41,63,64,65,79,80,81,255,256,257,65535,65536,65537,65536*8-1,65536*8,65536*8+1,max_n}};
  for (int mode = 0; mode < 5; mode++) {{
    for (size_t i = 0; i < max_n; i++) {{
      uint32_t v = (mode==0?0:mode==1?UINT32_MAX:mode==2?(i&1?UINT32_MAX:0):mode==3?65535:next32());
      p[i] = v;
      p16[i] = (uint16_t)(v & 0xFFFF);
      p8[i] = (uint8_t)(v & 0xFF);
    }}
    for (size_t z = 0; z < sizeof(sizes)/sizeof(*sizes); z++) {{
      size_t n = sizes[z];
      uint64_t ref = 0, ref16 = 0, ref8 = 0;
      for (size_t i = 0; i < n; i++) {{ ref += (uint64_t)p[i]; ref16 += (uint64_t)p16[i]; ref8 += (uint64_t)p8[i]; }}
{chr(10).join(u32_calls)}
      if (n <= 65537) {{
{chr(10).join(u16_calls)}
{chr(10).join(u8_calls)}
      }}
    }}
  }}
  // Unaligned u32 pointer checks (+1, +2, +3 bytes)
  uint8_t *ua = malloc(128 * sizeof(uint32_t) + 8);
  for (size_t off = 1; off <= 3; off++) {{
    uint32_t *up = (uint32_t*)(ua + off);
    uint64_t ref = 0;
    for (size_t i = 0; i < 101; i++) {{ uint32_t v = next32(); memcpy(up + i, &v, 4); ref += v; }}
    uint64_t out = 0;
    if (fn_u32_split_avx2_t4(up, 101) != ref) return 3;
    if (fn_u32_split_avx2_t4_checked(up, 101, &out) != 0 || out != ref) return 4;
    if (fn_u32_widen_avx2_u1(up, 101) != ref) return 5;
    checks += 3;
  }}
  free(ua);
  // Null pointer & checked u64 fallback tests
  uint64_t out = 999;
  if (fn_u32_split_avx2_full_checked(NULL, 0, &out) != 0 || out != 0) return 10;
  if (fn_u32_split_avx2_full_checked(NULL, 5, &out) != 2) return 11;
  if (fn_u32_split_avx2_full_checked(p, 5, NULL) != 2) return 12;
  uint64_t u64_ov[] = {{ UINT64_MAX, 1ULL }};
  uint64_t u64_ok[] = {{ UINT64_MAX - 10ULL, 5ULL, 5ULL }};
  uint64_t u64_ov3[] = {{ UINT64_MAX - 10ULL, 5ULL, 6ULL }};
  if (fn_u64_checked_checked(u64_ov, 2, &out) != 1) return 13;
  if (fn_u64_checked_checked(u64_ok, 3, &out) != 0 || out != UINT64_MAX) return 14;
  if (fn_u64_checked_checked(u64_ov3, 3, &out) != 1) return 15;
  if (fn_u64_checked_checked(NULL, 0, &out) != 0 || out != 0) return 16;
  if (fn_u64_checked_checked(NULL, 2, &out) != 2) return 17;
  checks += 8;
  printf("OK checks=%d\\n", checks);
  free(raw); free(p16); free(p8);
  return 0;
}}
"""
            c_p = td_p / "harness.c"
            bin_p = td_p / "harness"
            c_p.write_text(harness, encoding="utf-8")
            subprocess.run([self.gcc, "-O2", "-Wall", "-Wextra", str(c_p), *objs, "-o", str(bin_p)], check=True)
            run = subprocess.run([str(bin_p)], capture_output=True, text=True, check=True)
            self.assertIn("OK checks=", run.stdout)


if __name__ == "__main__":
    unittest.main()
