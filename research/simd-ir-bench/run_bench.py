"""Build and run the Crust typed-IR LLVM SIMD vs tuned C benchmark.

Emits LLVM IR directly from sum.crust via compiler.codegen_llvm (no C SIMD
template), lowers via opt -O3 + llc -O3, links against Clang 22 and GCC 14.2
widening/auto-vectorized controls, verifies exact checksums on every case and
round, and writes raw.csv + receipt.json preserving wins and losses.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from compiler.codegen_llvm import emit_llvm_ir  # noqa: E402
from compiler.ir import lower_module  # noqa: E402
from compiler.parser import parse_source  # noqa: E402
from compiler.reduction_ir import analyze_fn_ir, build_reduction_ir  # noqa: E402
from compiler.typecheck import check_module  # noqa: E402

LLVM_BIN = Path.home() / ".cache/solana/v1.58/platform-tools/rust/lib/rustlib/x86_64-unknown-linux-gnu/bin"
CLANG_BIN = Path.home() / ".cache/solana/v1.58/platform-tools/llvm/bin"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd_ver(args: list[str]) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).splitlines()[0]


def main() -> int:
    llvm_as = str(LLVM_BIN / "llvm-as")
    opt = str(LLVM_BIN / "opt")
    llc = str(LLVM_BIN / "llc")
    clang = str(CLANG_BIN / "clang")
    gcc = "gcc"

    src_path = HERE / "sum.crust"
    source = src_path.read_text(encoding="utf-8")
    mod = parse_source(source)
    prots = check_module(mod)
    ir = lower_module(mod, prots)
    analysis = analyze_fn_ir(ir["functions"][0])

    ir_specs = [
        ("ir_split_avx2_u1", "x86_64-avx2", "split_u16_lanes", 1),
        ("ir_split_avx2_u2", "x86_64-avx2", "split_u16_lanes", 2),
        ("ir_widen_avx2_u1", "x86_64-avx2", "widen_u64", 1),
        ("ir_widen_avx2_u2", "x86_64-avx2", "widen_u64", 2),
        ("ir_split_avx512_u1", "x86_64-avx512", "split_u16_lanes", 1),
        ("ir_split_avx512_u2", "x86_64-avx512", "split_u16_lanes", 2),
        ("ir_widen_avx512_u1", "x86_64-avx512", "widen_u64", 1),
        ("ir_widen_avx512_u2", "x86_64-avx512", "widen_u64", 2),
    ]

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        objs: list[str] = []
        ir_hashes: dict[str, str] = {}

        for sym, tgt, strat, unroll in ir_specs:
            red = build_reduction_ir(analysis, target=tgt, strategy=strat, unroll=unroll)
            ll_text = emit_llvm_ir(red)
            orig_sym = f"crust_reduce_{red['name']}_{strat}"
            ll_text = ll_text.replace(f"@{orig_sym}(", f"@{sym}(")
            ll_text = ll_text.replace(f"@{orig_sym}_checked", f"@{sym}_checked")
            ll_p = td_p / f"{sym}.ll"
            bc_p = td_p / f"{sym}.bc"
            opt_p = td_p / f"{sym}.opt.bc"
            o_p = td_p / f"{sym}.o"
            ll_p.write_text(ll_text, encoding="utf-8")
            ir_hashes[sym] = sha256_file(ll_p)
            subprocess.run([llvm_as, str(ll_p), "-o", str(bc_p)], check=True)
            subprocess.run([opt, "-O3", str(bc_p), "-o", str(opt_p)], check=True)
            subprocess.run([llc, "-O3", "-filetype=obj", str(opt_p), "-o", str(o_p)], check=True)
            objs.append(str(o_p))

        # Clang 22 (same LLVM 22 backend) and GCC 14.2 controls.
        objs_ctrl = []
        # Re-emit two tiny TU wrappers cleanly without duplicate symbols.
        tu_avx2 = td_p / "tu_avx2.c"
        tu_512 = td_p / "tu_512.c"
        ctrl_src = (HERE / "controls.c").read_text(encoding="utf-8")
        tu_avx2.write_text(ctrl_src.replace("#if defined(__AVX512F__)", "#if 0"), encoding="utf-8")
        tu_512.write_text(ctrl_src.replace("#if defined(__AVX2__)", "#if 0"), encoding="utf-8")

        for name, cmd in [
            ("clang_avx2.o", [clang, "-O3", "-mavx2", "-DCTRL_PREFIX_CLANG", "-c", str(tu_avx2)]),
            ("clang_512.o", [clang, "-O3", "-mavx512f", "-mavx512dq", "-mavx512bw", "-mavx512vl", "-DCTRL_PREFIX_CLANG", "-c", str(tu_512)]),
            ("gcc_avx2.o", [gcc, "-O3", "-mavx2", "-c", str(tu_avx2)]),
        ]:
            op = td_p / name
            subprocess.run([*cmd, "-o", str(op)], check=True)
            objs_ctrl.append(str(op))

        main_o = td_p / "bench_main.o"
        subprocess.run([gcc, "-O2", "-Wall", "-Wextra", "-c", str(HERE / "bench_main.c"), "-o", str(main_o)], check=True)
        bin_p = td_p / "bench"
        subprocess.run([gcc, "-O2", str(main_o), *objs, *objs_ctrl, "-o", str(bin_p)], check=True)

        raw_out = subprocess.check_output([str(bin_p)], text=True)
        (HERE / "raw.csv").write_text(raw_out, encoding="utf-8")

        lines = raw_out.strip().splitlines()
        cases_line = lines[0]
        verify_cases = int(cases_line.split(",")[1])
        reader = csv.DictReader(lines[1:])
        by_key: dict[tuple[int, str], list[float]] = defaultdict(list)
        checksums: dict[int, set[str]] = defaultdict(set)
        for row in reader:
            sz = int(row["size"])
            algo = row["algo"]
            by_key[(sz, algo)].append(int(row["cpu_ns"]) / 1000.0)
            checksums[sz].add(row["checksum"])

        # Assert every algo produced the exact same checksum for every size across all 21 rounds.
        for sz, cks in checksums.items():
            assert len(cks) == 1, f"checksum mismatch for size={sz}: {cks}"

        summary: dict[str, dict[str, float]] = {}
        for sz in (1024, 65536, 1048576, 4194304):
            srow: dict[str, float] = {}
            for sym in [x[0] for x in ir_specs] + [
                "clang_widen_avx2", "clang_widen_avx2_u2", "clang_auto_avx2",
                "clang_widen_avx512", "clang_auto_avx512",
                "gcc_widen_avx2", "gcc_auto_avx2",
            ]:
                srow[sym] = round(statistics.median(by_key[(sz, sym)]), 3)
            summary[str(sz)] = srow

        cpu_model = ""
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                cpu_model = line.split(":", 1)[1].strip()
                break

        receipt = {
            "schema": "crust/simd-ir-bench/v1",
            "host": {
                "arch": platform.machine(),
                "cpu_model": cpu_model,
                "kernel": platform.release(),
            },
            "toolchains": {
                "python": sys.version.split()[0],
                "llvm_opt": cmd_ver([opt, "--version"]),
                "llvm_llc": cmd_ver([llc, "--version"]),
                "clang": cmd_ver([clang, "--version"]),
                "gcc": cmd_ver([gcc, "--version"]),
            },
            "source_sha256": {
                "sum.crust": sha256_file(src_path),
                "controls.c": sha256_file(HERE / "controls.c"),
                "bench_main.c": sha256_file(HERE / "bench_main.c"),
                "raw.csv": sha256_file(HERE / "raw.csv"),
            },
            "emitted_llvm_ir_sha256": ir_hashes,
            "verify_cases": verify_cases,
            "rounds_per_size": 21,
            "checksums_identical_all_rounds": True,
            "median_cpu_us_per_4m_elems": summary,
            "notes": [
                "Direct Crust IR -> LLVM IR -> opt -O3 -> llc -O3 (no C SIMD template).",
                "Clang 22.1.2-rust-dev controls share the same LLVM 22 backend; GCC 14.2.0 controls included for comparison with PR #677.",
                "AArch64 NEON verified via llvm-as/opt/llc assembly only (not executed on x86_64 host).",
                "Local timing variance applies; losses are preserved alongside wins.",
            ],
        }
        (HERE / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        print(f"Verified {verify_cases} cases x {len(ir_specs) + 7} algos; identical checksums across all 21 rounds")
        print(f"CPU: {cpu_model} | {receipt['toolchains']['clang']}")
        print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
