# Native Crust × LLVM host experiment

This isolated research prototype lowers a real `.crust` function through the existing parser, type checker and typed IR into LLVM IR, then uses LLVM 17's local C API to verify, optimize and emit an x86-64 host object. The native Solana sBPF compiler is unchanged. Only the exact two-argument checked-add subset is admitted; unsupported input is rejected. The host ABI maps a Crust trap to a nonzero status and leaves the output unchanged. The C++ harness links directly with the resulting object (no Rust wrapper).

## Reproduce

On Linux x86-64 with `libLLVM-17.so`, Python 3, GCC and G++:

```sh
python -m research.llvm-host.replay
python -m research.llvm-host.replay | cmp - research/llvm-host/receipt.json
```

The recorded local run compared 10,081 boundary/seeded inputs per optimization level against Crust's interpreter, including 5,063 traps per level. Both O0 and O3 objects were identical across two clean emissions within the same host/toolchain. The generated C++ host test passed at both levels. The objects measure 816 and 552 bytes, respectively. These are object sizes, not runtime speed or Solana compute units. This is finite differential testing, not a correctness proof of the LLVM backend; the LLVM verifier checks structural validity, not source equivalence.

## Next: C++ × Zig × Crust incremental -O3

1. Pin mutually compatible Clang, Zig LLVM and LLVM toolchain versions, Bazel version, target triple, data layout and C ABI. Keep toolchains declared inputs; record their hashes. Select a separate experimental host backend, never replace the existing sBPF proof path.
2. Add a small Bazel workspace with separate targets for the Crust frontend, C++ and Zig modules. Initially link native objects; then emit compatible LLVM bitcode for the supported subset and compare direct object linkage with ThinLTO. Zig/Bazel are not installed in the current lab, so those steps are not demonstrated here.
3. Use per-module action outputs and content-addressed cache keys including transitive interfaces, target, compiler flags, dependency manifests and toolchain identities. Add a local ThinLTO cache; do not reuse cache entries across incompatible toolchain/target states. Start with one edited leaf and compare cold, warm no-op, leaf edit and shared-interface edit against ordinary O3 rebuilds. Inspect Bazel action graph and compiler timings, not just final wall time. Add empty-cache reproducibility checks.
4. Verify source/reference parity and O0/O3 equivalence over the declared bounded test set. Separate source, IR, object and linked executable SHA-256 receipts. An IR proof must not be presented as a proof of the final binary. Reject unsupported features instead of approximating Crust semantics.
5. Scale the independent module graph (1K, 10K, 100K, 1M lines) only after compatible cache behavior and regression evidence. Report actual transitive LoC and peak memory, cold/warm timing, cache hits, invalidated modules, and failed runs. A 10M+ LoC polyglot binary is a future benchmark target, not a result or claimed milestone.

References: [LLVM ThinLTO](https://clang.llvm.org/docs/ThinLTO.html), [Bazel hermeticity](https://bazel.build/basics/hermeticity), [Bazel remote caching](https://bazel.build/remote/caching). No affiliation with Bazel or Zig and no claims of using any specific third-party orchestration product.
