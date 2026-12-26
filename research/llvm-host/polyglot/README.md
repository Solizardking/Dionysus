# C++ × Zig × Crust local polyglot experiment

The prototype exercises a native C ABI shared by three languages. Crust lowers via the existing typed frontend and LLVM 17, Zig emits a native object, C++ links both. LLVM versions used by different frontends need not match in this **object-link** experiment; shared IR/ThinLTO is a separate research step.

Use the locally pinned Linux x86-64 toolchain: Zig 0.15.2, Bazel 8.4.2, LLVM 17, GCC/G++ and Python. The Zig release manifest is at https://ziglang.org/download/index.json and Bazel's binary checksum is at https://releases.bazel.build/8.4.2/release/bazel-8.4.2-linux-x86_64.sha256. Record their hashes, the compiler version and target. No production infrastructure or deployed programs involved.

The first benchmark is a three-module local graph. Measure a cold build, no-op rebuild and one leaf edit, and verify the executable actually changes and still computes the updated expectation. This does not demonstrate hermetic remote action caching or cross-language LTO until the toolchain/sysroot and input closures are fully pinned.

## Measured first graph, Linux x86-64

The tool archives were fetched from official sources and matched the published SHA-256 values. Native Zig + native Crust linked with a C++ harness. The local Make graph successfully ran cold, warm no-op, a Zig leaf edit, and restored input. The leaf edit rebuilt only Zig and the final link: Crust and C++ object digests stayed identical. Restoring the leaf reproduced all original object and executable bytes. `receipt.json` records the measurements. Cold means a fresh output graph, not a cold machine or toolchain cache.

To reproduce from repository root, stage the files in a disposable directory, not a checkout:

```sh
work=$(mktemp -d)
cp research/llvm-host/polyglot/{main.cc,leaf.zig,Makefile,MODULE.bazel,BUILD.bazel} "$work/"
cp research/llvm-host/{checked_add.crust,lower.py,compile_host.py} "$work/"
git archive 70cb54b6d86a9ab56465de844a9b5a422a8e7ef7 compiler > "$work/compiler_src.tar"
cd "$work"
make -j3 PYTHON=python3 ZIG=/absolute/path/to/zig
./polyglot.bin 50
make -j3 PYTHON=python3 ZIG=/absolute/path/to/zig
```

Bazel's experimental BUILD graph is included but its execution is blocked: Bazel 8.4.2 could not establish TLS trust to its official central registry during module resolution. No certificate check was disabled. Supply a correctly trusted registry connection and declared, pinned toolchain/sysroot inputs before describing the build as hermetic. Cross-language LLVM bitcode linkage/ThinLTO and the 10M+ line workload are still pending. The current benchmark deliberately links native objects instead of claiming common LLVM bitcode compatibility.

For the full four-condition comparison, copy `benchmark.py` into the fresh staging directory before building and run `ZIG=/absolute/path/to/zig PYTHON=python3 python3 benchmark.py`. A second fresh staging directory also passed the incremental assertions, but its Zig object and final binary digests differed from the first directory. Cross-path reproducibility is therefore **not established**; investigate Zig's path-dependent metadata before claiming hermetic builds.

## Follow-up: cross-directory and Bazel success

Using Zig `-fstrip`, two fresh staged directories now produced identical SHA-256 digests for all three objects and the linked binary. This removes the observed path-dependent debug metadata from this small fixture; it does not establish general reproducibility. The local incremental assertions passed in both fresh graphs.

Bazel 8.4.2 was then run using the operating system's existing trusted Java certificate store via `--host_jvm_args=-Djavax.net.ssl.trustStore=/etc/ssl/certs/java/cacerts`. This resolved the registry TLS problem without disabling validation. The first build completed 4 local actions and 1 internal action. Subsequent batch-mode build, no-op, edited Zig leaf and restored leaf all executed successfully. The leaf edit reported two action cache hits and two local actions, with Crust and C++ object hashes unchanged. Restoring the leaf restored all original bytes. See `bazel-receipt.json`; the first measured configuration-change build was not a fully cold build and startup dominates these small wall times. Bazel uses local native-object actions, not a hermetic distributed toolchain.

In a separate probe Zig 0.15.2 emitted actual textual LLVM IR and bitcode (`zig build-obj leaf.zig -O ReleaseFast -fstrip -fPIC -fllvm -femit-llvm-ir=leaf.ll -femit-llvm-bc=leaf.bc`). Running `python probe_ir.py <directory>` showed LLVM 17 rejects the newer textual IR but parses and structurally verifies this particular bitcode; LLVM 19.1 accepts both. That is a narrow reader-compatibility check, not proof of shared-module code generation, cross-language optimization, or ThinLTO. Pin compatible versions/CPU/target before attempting the next unified-IR stage.

## Shared-bitcode follow-up

The next stage is now implemented in [thinlto/](thinlto/README.md): three real LLVM ThinLTO bitcode inputs, linked with the matching LLD embedded in Zig 0.15.2, two fresh paths per optimization level, reproducible library bytes, checked arithmetic and measured cache entries. A local Bazel ThinLTO graph also passed; the hermetic toolchain closure and large-scale workload remain future work.
