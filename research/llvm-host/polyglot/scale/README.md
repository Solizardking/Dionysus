# Larger native ThinLTO experiments

Generated, synthetic arithmetic; **not** an actual 100K LOC human-authored project or a 10M LOC benchmark. The driver calls the existing checked Crust add and Zig widened multiply; generated C++ shards transform the result with unsigned modular arithmetic. Every phase compares to a separate exact Python reference, including the Crust overflow sentinel. The experiment does not assert general formal compiler correctness.

## Reproduce

Run on Linux x86-64 with Python and the official pinned Zig 0.15.2 distribution. Verify local artifacts first with check_lock.py using the archive, executable, Bazel binary and the pinned compiler source archive. Then from the repository root:

```sh
python3 research/llvm-host/polyglot/scale/scale.py --zig /absolute/path/to/zig --steps 1000 --shards 10 --jobs 4
python3 research/llvm-host/polyglot/scale/scale.py --zig /absolute/path/to/zig --steps 2500 --shards 40 --jobs 4
```

Use fresh paths (the script creates and cleans a disposable workspace), fixed seed 20261225, explicit x86-64 target, four frontend workers, and the exact executable identified in toolchain-lock.json. The generated input is intentionally simple and not representative of template-heavy C++ or a real build's dependency graph.

## Observations

| Generated C++ lines | First linker invocation | Unchanged link | One-shard edited link | Restored link | Initial/edit extra cache objects |
|---:|---:|---:|---:|---:|---:|
| 10,058 | 2.0055 s | 0.0130 s | 0.1949 s | 0.0245 s | 13 / 1 |
| 100,208 (1) | 29.2676 s | 0.0198 s | 1.2501 s | 0.0312 s | 43 / 1 |
| 100,208 (2) | 27.7461 s | 0.0308 s | 0.9771 s | 0.0282 s | 43 / 1 |

These are local **link-only elapsed times**, not full Bazel build times or cross-machine performance claims. The edit is a semantic-preserving noinline attribute change, not a representative implementation change. First linking starts with an empty per-workspace ThinLTO cache; unchanged/restored link starts with populated cache. Frontend compilation and reference checking are timed separately or excluded. The first 100K frontend build took 1.4929 s and the edited single frontend compile took 0.1287 s. A second workspace produced the same 43 bitcode hashes and 2,611,456-byte shared-library hash (964ec664c517e8178e6fc6b0bb0eeb6ed0805caf315d49ecd3f69dd63b2743a6). All 36 cases per phase matched, 432 comparisons across three four-phase runs. Those are 432 complete folds, not 432 distinct source programs.

## Toolchain closure

Four artifact hash checks pass (Zig archive and executable, Bazel binary, and Crust frontend source archive). The process environment for compiler calls is allowlisted; Zig caches and LLD cache are per-workspace. Zig embeds Clang and LLD 20.1.2, the binary is statically linked. The fixture needs no headers or libc symbols, but execution and reference checking still depend on host Linux, Python binary/stdlib and dynamic loader. The Bazel bootstrap and host runtime closure are not yet distributed or fully declared. The larger graph uses the local ThinLTO driver, not Bazel; the previous smaller Bazel graph is separate. Full hermeticity, cross-host reproducibility, and large Bazel workload are open. Next measured scale: 1M generated statements only after setting resource limits and checking the complete runtime/toolchain specification.

## 1M generated-statement gate (four-worker cap)

```sh
timeout 900s python3 research/llvm-host/polyglot/scale/scale.py --zig /absolute/path/to/zig --steps 8000 --shards 125 --jobs 4 --work-root /absolute/path/to/disposable-work
```

One fresh workspace generated 1,000,000 arithmetic statements in 1,000,633 C++ lines with 128 total bitcode modules (including driver, Zig and Crust). Frontends compiled in 13.3527s; first link took 513.8522s with 4 linker workers and 128 cache objects. Unchanged link 56.7ms; single-shard noinline attribute edit compile 0.3813s plus link 11.8041s and one new backend cache object; restored link 37.5ms. The output library was 26,031,760 bytes and unchanged across all four phases (the noinline change has no observable output difference in this fixture). Every phase passed 36 reference folds, 144 total. Original input bitcode hashes restore exactly. The 1M run is only one workspace, not cross-path independent reproduction. See receipt-1m.json. Larger CPU/time requirements justify planning before a 10M experiment. Earlier 10K/100K used the linker's default worker count, so these are not directly comparable scaling measurements.
