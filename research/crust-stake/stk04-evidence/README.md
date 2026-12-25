# STK-04 Evidence: Comparable Local Compute Measurement Methodology

**Contributor:** afolabiii-apt
**Bounty:** STK-04 (#550)
**Date:** 2026-12-25
**AI Assistance:** Disclosed

## Contents

| File | Description |
|------|-------------|
| `STK-04-REPORT.md` | Full report with measurements, comparisons, and limitations |
| `measure_stk04.py` | Measurement harness script |
| `measurement_results.json` | Raw measurement results |
| `stake_model.so` | Compiled ELF (1,704 bytes) |

## Quick Reproduction

```bash
cd research/crust-stake/stk04-evidence
python3 measure_stk04.py
```

## Results Summary

- **ELF size:** 1,704 bytes (measured)
- **Python timing:** ~0.5ms per 1,000 operations (~1.9M ops/sec)
- **ELF load time:** ~0.008ms (file I/O only, not execution)
- **Comparability:** Sizes comparable; timing NOT comparable (different runtimes)

## Key Findings

1. **Sizes are directly comparable** — bytes on disk
2. **Timing is NOT comparable** — Python (interpreted) vs Crust (needs runtime)
3. **Crust execution requires LiteSVM** — not available offline
4. **ELF load time ≠ execution time** — measuring file I/O, not computation

## Scope

Synthetic bookkeeping only. No real stake, epochs, rewards, or lamports.
Offline research only. No deployment, signing, or real funds.
