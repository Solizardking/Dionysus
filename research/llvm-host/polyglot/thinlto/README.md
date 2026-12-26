# Shared LLVM ThinLTO research fixture

This is an experimental Linux x86-64 host-only fixture, not the Solana compiler backend. Crust's checked-add IR, Zig's widened multiplication IR and a C++ caller are emitted as real ThinLTO bitcode modules and linked by LLD into one native shared library. No blockchain program, production deployment, or formal compiler equivalence is claimed.

The toolchain is Zig 0.15.2 (including Clang and LLD 20.1.2); using the same embedded LLVM toolchain avoids the earlier mixed-version incompatibility. Zig is explicitly built for a baseline x86-64 target; both C++ and the Crust IR use the same target via the Clang driver.

Run from the repo root with Python and the official Zig distribution available:

```sh
python3 research/llvm-host/polyglot/thinlto/replay.py --zig /absolute/path/to/zig
```

The script stages two clean paths for each of -O0 and -O3 on the Clang bitcode stage. The Zig frontend emits ReleaseFast IR in both cases. The linker uses its default ThinLTO optimization configuration in both cases. Every phase (initial link, unchanged link, Zig leaf edit and source restoration) loads the output in a fresh Python process, compares 10,023 bounded synthetic arithmetic cases to Python exact arithmetic, and checks the output is unchanged on overflow. In total 160,368 comparisons passed (16 link/check combinations). Restoring the original leaf reproduces every input bitcode and output library digest across both paths. The direct fixture reports 2,888 B at -O0 and 2,376 B at -O3 (17.7% smaller). This is a size comparison, not an execution speedup.

The native ThinLTO backend cache creates three entries on a fresh first link, zero new entries on unchanged links, two after the Zig edit (the edited module plus dependent codegen), and zero after the source is restored. Counts are cache artifacts, not a claim of timing speedup. Link wall times vary substantially across these very small runs. See receipt.json for artifact/cache hashes and per-phase timings.

## Bazel
Stage the supplied BUILD.bazel and combine.cc plus the parent leaf.zig and MODULE.bazel, the Crust checked_add.crust and lower.py files, and a compiler_src.tar archive of the repository compiler/ at the pinned frontend revision (70cb54b6d86a9ab56465de844a9b5a422a8e7ef7). Use Bazel 8.4.2 and pass CRUST_ZIG and CRUST_PYTHON as declared action environment variables. Build //:polyglot_thinlto using the local spawn strategy. Verify the resulting library via replay.py --check <absolute/path/to/bazel-bin/shared.so> 2. Repeat after changing the disposable Zig fixture multiplier to 3 and then restoring it.

Two separate local Bazel workspace paths produced identical bitcode and shared library bytes. The four-phase run in one of them passed the same 10,023 cases each time; its leaf edit and restoration each recorded two action-cache hits and two local actions. See bazel-receipt.json. These local genrules still use host tools, temporary compiler extraction and undeclared local caches; no remote or hermetic cache guarantee is asserted. Times include batch-mode startup and are not normalized scaling benchmarks.

## Evidence boundary

This proves neither arbitrary Crust-to-LLVM lowering nor whole-program semantic equivalence. It tests one narrow checked-add ABI path and one Zig/C++ composition. Exact environment hashes and observed timings are recorded, not universal performance claims. Next: declare and pin the compiler/sysroot/toolchain closure, then design a progressively larger workload before claiming 10M+ source lines. No mainnet behavior or security assessment is implied.
