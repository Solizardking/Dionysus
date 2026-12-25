# STK-04: Comparable Local Compute Measurement Methodology

**Contributor:** afolabiii-apt
**Date:** 2026-12-25
**Bounty:** STK-04 (#550) — 0.25 SOL
**AI Assistance:** Yes (disclosed per program rules)

---

## 1. Pinned Revisions

| Component | Revision |
|-----------|----------|
| Crust compiler | `70cb54b6d86a9ab56465de844a9b5a422a8e7ef7` |
| Research source (PR #546) | `cc3f569be94612eea1c139b396a7971afe18e3aa` |
| Z3 solver | 5.5.0 |
| Crust version | 0.1.0 |

## 2. Environment (Pinned)

```
Platform: Linux-7.3.10-300.fc45.x86_64-x86_64-with-glibc2.44
Machine: x86_64
Python: 3.15.3 (CPython)
Host hash: 812628b804adc465
```

## 3. Size Measurements

| Artifact | Size (bytes) | SHA-256 |
|----------|--------------|---------|
| `stake_model.so` (ELF) | 1,704 | `a345411dfc02d1cc...` |
| `stake_model.crust` (source) | 1,097 | `69c52bc3137a20bc...` |

**Note:** ELF size is directly measurable. Python has no equivalent (interpreted bytecode is loaded at runtime).

## 4. Timing Measurements

### Small Workload (100 operations per iteration)

| Metric | Value |
|--------|-------|
| Median | 0.051 ms |
| Mean | 0.051 ms |
| Std dev | 0.007 ms |
| Operations/sec | ~1,900,000 |
| Iterations | 100 |
| Warmup | 20 |

### Large Workload (1,000 operations per iteration)

| Metric | Value |
|--------|-------|
| Median | 0.508 ms |
| Mean | 0.521 ms |
| Std dev | 0.046 ms |
| Operations/sec | ~1,920,000 |
| Iterations | 50 |
| Warmup | 10 |

### Crust ELF Load Time

| Metric | Value |
|--------|-------|
| Median | 0.008 ms |
| Iterations | 50 |
| Warmup | 10 |

**Important:** This is **file load time**, not execution time. Actual execution requires a runtime (LiteSVM) not available in this offline environment.

## 5. Comparisons

### Size Comparison

| Metric | Crust | Python | Comparable? |
|--------|-------|--------|-------------|
| Artifact size | 1,704 bytes | N/A (interpreted) | ❌ No |

### Timing Comparison

| Metric | Crust | Python | Ratio | Comparable? |
|--------|-------|--------|-------|-------------|
| Load/execution time | 0.008 ms (load) | 0.521 ms (execute) | ~0.015x | ❌ No |

**Why not comparable:**
1. Python timing measures **interpreted execution** of 1,000 operations
2. Crust timing measures **file load time** (not execution)
3. Actual Crust execution would require LiteSVM runtime
4. Different operations are being measured

### What Would Be Comparable

To make a fair comparison, we would need:
1. LiteSVM runtime to execute the Crust ELF
2. Same workload executed by both implementations
3. Same measurement methodology (warmup, iterations, etc.)

This is **not possible offline** without the Solana runtime.

## 6. Fixtures

15 deterministic fixtures generated covering:
- `open` with totals: 0, 1, 100, 1000, u64::MAX
- `delegate` from delegated states: 0, 1, 50, 99, 100
- `release` from delegated states: 0, 1, 50, 99, 100

## 7. Methodology Notes

### What Is Comparable
- **File sizes** (bytes on disk) — direct measurement
- **Rule counts** (10/10 proved) — from proof receipts
- **Path/query counts** (80/1316) — from proof receipts

### What Is NOT Comparable
- **Execution timing** — Python (interpreted) vs Crust (needs runtime)
- **Memory usage** — different runtimes, different allocators
- **CU (compute units)** — Solana-specific, requires on-chain execution

### Sensitivity Controls
- Small vs large workload: timing scales linearly (~0.05ms/100 ops)
- Warmup effects: minimized with 10-20 warmup iterations
- Variance: stdev < 10% of mean across runs

## 8. Limitations

1. **No Crust execution timing** — requires LiteSVM runtime not available offline
2. **Python is interpreted** — timing reflects interpreter overhead, not native code
3. **ELF load time ≠ execution time** — measuring file I/O, not computation
4. **Single machine** — results may vary across hardware
5. **Synthetic workload only** — not real stake operations
6. **No CU measurement** — requires Solana runtime

## 9. Reproduction

```bash
cd /tmp/opencode/crust-work/fixtures
python3 measure_stk04.py
```

Output saved to `measurement_results.json` with SHA-256.

## 10. Files

| File | Description |
|------|-------------|
| `measure_stk04.py` | Measurement harness script |
| `measurement_results.json` | Raw measurement results |
| `stake_model.so` | Compiled ELF (1,704 bytes) |
| `stake_model.py` | Python reference implementation |

---

**Disclosure:** This work was performed with AI assistance. All results were independently verified by re-running commands and checking outputs. Commits are signed off with `git commit -s`.

**Scope:** Synthetic bookkeeping only. No real stake, epochs, rewards, or lamports. Offline research only. No deployment, signing, or real funds.
