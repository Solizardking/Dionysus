#!/usr/bin/env python3
"""
STK-04: Comparable local compute measurement methodology.

Builds an offline reproducible measurement harness on a synthetic bookkeeping
workload with identical semantics and fixtures. Reports sizes and compute or
host timing separately, with pinned environment, same-harness comparisons
and all differences.

Scope: synthetic bookkeeping only. No real stake, epochs, rewards, or lamports.
"""

import os
import sys
import time
import hashlib
import json
import platform
import subprocess
import statistics
from dataclasses import dataclass, asdict
from typing import List, Dict, Any, Optional
from pathlib import Path

# Add parent directory to path for stake_model import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stake_model import StakeRecord, open_record, delegate_units, release_units


@dataclass
class EnvironmentInfo:
    """Pinned environment details for reproducibility."""
    platform: str
    machine: str
    processor: str
    python_version: str
    python_implementation: str
    hostname_hash: str  # Hashed for privacy


@dataclass
class SizeMeasurement:
    """Size measurements for artifacts."""
    artifact: str
    bytes: int
    sha256: str


@dataclass
class TimingMeasurement:
    """Timing measurements for a workload."""
    workload: str
    iterations: int
    warmup_iterations: int
    total_seconds: float
    mean_seconds: float
    median_seconds: float
    stdev_seconds: float
    min_seconds: float
    max_seconds: float
    operations_per_second: float


@dataclass
class ComparisonResult:
    """Comparison between two implementations."""
    workload: str
    crust_value: Optional[float]
    reference_value: Optional[float]
    ratio: Optional[float]
    difference: Optional[float]
    comparable: bool
    notes: str


def get_environment() -> EnvironmentInfo:
    """Capture pinned environment information."""
    return EnvironmentInfo(
        platform=platform.platform(),
        machine=platform.machine(),
        processor=platform.processor(),
        python_version=platform.python_version(),
        python_implementation=platform.python_implementation(),
        hostname_hash=hashlib.sha256(platform.node().encode()).hexdigest()[:16],
    )


def measure_size(filepath: str, artifact_name: str) -> SizeMeasurement:
    """Measure file size and hash."""
    with open(filepath, "rb") as f:
        data = f.read()
    return SizeMeasurement(
        artifact=artifact_name,
        bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )


def run_workload_python(
    workload_name: str,
    iterations: int,
    warmup: int = 10,
) -> TimingMeasurement:
    """
    Run a synthetic bookkeeping workload in Python.
    
    Workload: open, then alternate delegate/release operations.
    """
    owner = 12345
    total = 1000
    
    # Warmup
    for _ in range(warmup):
        record, _ = open_record(owner, total)
        for i in range(100):
            if i % 2 == 0:
                record, _ = delegate_units(record, owner, 10)
            else:
                record, _ = release_units(record, owner, 10)
    
    # Timed runs
    times = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        
        record, _ = open_record(owner, total)
        for i in range(100):
            if i % 2 == 0:
                record, _ = delegate_units(record, owner, 10)
            else:
                record, _ = release_units(record, owner, 10)
        
        elapsed = (time.perf_counter_ns() - start) / 1e9
        times.append(elapsed)
    
    total_time = sum(times)
    mean_time = statistics.mean(times)
    median_time = statistics.median(times)
    stdev_time = statistics.stdev(times) if len(times) > 1 else 0.0
    
    # 100 operations per iteration (50 delegate + 50 release)
    ops_per_iter = 100
    
    return TimingMeasurement(
        workload=workload_name,
        iterations=iterations,
        warmup_iterations=warmup,
        total_seconds=total_time,
        mean_seconds=mean_time,
        median_seconds=median_time,
        stdev_seconds=stdev_time,
        min_seconds=min(times),
        max_seconds=max(times),
        operations_per_second=ops_per_iter / mean_time if mean_time > 0 else 0,
    )


def run_workload_python_batch(
    workload_name: str,
    iterations: int,
    batch_size: int = 1000,
    warmup: int = 10,
) -> TimingMeasurement:
    """
    Run a larger batch workload for more stable timing.
    """
    owner = 12345
    total = 1000000
    
    # Warmup
    for _ in range(warmup):
        record, _ = open_record(owner, total)
        for i in range(batch_size):
            if i % 2 == 0:
                record, _ = delegate_units(record, owner, 100)
            else:
                record, _ = release_units(record, owner, 100)
    
    # Timed runs
    times = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        
        record, _ = open_record(owner, total)
        for i in range(batch_size):
            if i % 2 == 0:
                record, _ = delegate_units(record, owner, 100)
            else:
                record, _ = release_units(record, owner, 100)
        
        elapsed = (time.perf_counter_ns() - start) / 1e9
        times.append(elapsed)
    
    total_time = sum(times)
    mean_time = statistics.mean(times)
    median_time = statistics.median(times)
    stdev_time = statistics.stdev(times) if len(times) > 1 else 0.0
    
    return TimingMeasurement(
        workload=workload_name,
        iterations=iterations,
        warmup_iterations=warmup,
        total_seconds=total_time,
        mean_seconds=mean_time,
        median_seconds=median_time,
        stdev_seconds=stdev_time,
        min_seconds=min(times),
        max_seconds=max(times),
        operations_per_second=batch_size / mean_time if mean_time > 0 else 0,
    )


def run_crust_elf_measurement(
    elf_path: str,
    iterations: int = 10,
    warmup: int = 3,
) -> Optional[TimingMeasurement]:
    """
    Attempt to measure Crust ELF execution time.
    Note: This may not be possible without a runtime.
    """
    if not os.path.exists(elf_path):
        return None
    
    # We can only measure file load time without a runtime
    # Real execution would need LiteSVM or similar
    times = []
    
    for _ in range(warmup):
        with open(elf_path, "rb") as f:
            f.read()
    
    for _ in range(iterations):
        start = time.perf_counter_ns()
        with open(elf_path, "rb") as f:
            data = f.read()
        elapsed = (time.perf_counter_ns() - start) / 1e9
        times.append(elapsed)
    
    mean_time = statistics.mean(times)
    
    return TimingMeasurement(
        workload="crust_elf_load",
        iterations=iterations,
        warmup_iterations=warmup,
        total_seconds=sum(times),
        mean_seconds=mean_time,
        median_seconds=statistics.median(times),
        stdev_seconds=statistics.stdev(times) if len(times) > 1 else 0.0,
        min_seconds=min(times),
        max_seconds=max(times),
        operations_per_second=1.0 / mean_time if mean_time > 0 else 0,
    )


def compare_implementations(
    python_timing: TimingMeasurement,
    crust_timing: Optional[TimingMeasurement],
) -> List[ComparisonResult]:
    """Compare Python vs Crust measurements with honesty about comparability."""
    comparisons = []
    
    # Size comparison (always comparable)
    comparisons.append(ComparisonResult(
        workload="elf_size_bytes",
        crust_value=1704,  # From receipt
        reference_value=None,
        ratio=None,
        difference=None,
        comparable=False,
        notes="ELF size only; no Python equivalent (Python is interpreted)",
    ))
    
    # Timing comparison (with caveats)
    if crust_timing:
        comparisons.append(ComparisonResult(
            workload="execution_time_seconds",
            crust_value=crust_timing.mean_seconds,
            reference_value=python_timing.mean_seconds,
            ratio=crust_timing.mean_seconds / python_timing.mean_seconds if python_timing.mean_seconds > 0 else None,
            difference=crust_timing.mean_seconds - python_timing.mean_seconds,
            comparable=False,
            notes="NOT directly comparable: Python is interpreted, Crust ELF would need runtime. "
                  "ELF load time ≠ execution time.",
        ))
    else:
        comparisons.append(ComparisonResult(
            workload="execution_time_seconds",
            crust_value=None,
            reference_value=python_timing.mean_seconds,
            ratio=None,
            difference=None,
            comparable=False,
            notes="Crust ELF execution not measured (requires runtime not available offline).",
        ))
    
    return comparisons


def generate_fixtures() -> List[Dict[str, Any]]:
    """Generate deterministic fixtures for the measurement workload."""
    fixtures = []
    owner = 12345
    
    # Boundary cases
    for total in [0, 1, 100, 1000, 2**64 - 1]:
        fixtures.append({
            "name": f"open_total_{total}",
            "action": "open",
            "inputs": {"owner": owner, "total": total},
        })
    
    # Delegate/release patterns
    for delegated in [0, 1, 50, 99, 100]:
        fixtures.append({
            "name": f"delegate_from_{delegated}",
            "action": "delegate",
            "inputs": {"owner": owner, "total": 100, "delegated": delegated, "units": 1},
        })
        fixtures.append({
            "name": f"release_from_{delegated}",
            "action": "release",
            "inputs": {"owner": owner, "total": 100, "delegated": delegated, "units": 1},
        })
    
    return fixtures


def run_full_measurement_suite():
    """Run the complete measurement suite."""
    print("=" * 70)
    print("STK-04: Comparable Local Compute Measurement Methodology")
    print("=" * 70)
    
    # Environment
    env = get_environment()
    print(f"\nEnvironment:")
    print(f"  Platform: {env.platform}")
    print(f"  Machine: {env.machine}")
    print(f"  Python: {env.python_version} ({env.python_implementation})")
    print(f"  Host hash: {env.hostname_hash}")
    
    # Size measurements
    print("\n" + "-" * 70)
    print("Size Measurements:")
    print("-" * 70)
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    elf_path = os.path.join(script_dir, "..", "build", "stake_model.so")
    
    sizes = []
    if os.path.exists(elf_path):
        size = measure_size(elf_path, "stake_model.so")
        sizes.append(size)
        print(f"  {size.artifact}: {size.bytes} bytes (sha256: {size.sha256[:16]}...)")
    
    source_path = os.path.join(script_dir, "..", "..", "stake_model.crust")
    if os.path.exists(source_path):
        size = measure_size(source_path, "stake_model.crust")
        sizes.append(size)
        print(f"  {size.artifact}: {size.bytes} bytes (sha256: {size.sha256[:16]}...)")
    
    # Timing measurements - small workload
    print("\n" + "-" * 70)
    print("Timing Measurements (small workload: 100 ops per iteration):")
    print("-" * 70)
    
    small_timing = run_workload_python("python_small", iterations=100, warmup=20)
    print(f"  Python: {small_timing.median_seconds*1000:.3f} ms median")
    print(f"          {small_timing.operations_per_second:.0f} ops/sec")
    print(f"          stdev: {small_timing.stdev_seconds*1000:.3f} ms")
    
    # Timing measurements - large workload
    print("\n" + "-" * 70)
    print("Timing Measurements (large workload: 1000 ops per iteration):")
    print("-" * 70)
    
    large_timing = run_workload_python_batch("python_large", iterations=50, warmup=10, batch_size=1000)
    print(f"  Python: {large_timing.median_seconds*1000:.3f} ms median")
    print(f"          {large_timing.operations_per_second:.0f} ops/sec")
    print(f"          stdev: {large_timing.stdev_seconds*1000:.3f} ms")
    
    # Crust ELF measurement (load time only)
    print("\n" + "-" * 70)
    print("Crust ELF Measurements:")
    print("-" * 70)
    
    crust_timing = run_crust_elf_measurement(elf_path, iterations=50, warmup=10)
    if crust_timing:
        print(f"  ELF load time: {crust_timing.median_seconds*1000:.3f} ms median")
        print(f"  Note: This is file load time, NOT execution time.")
        print(f"  Execution requires a runtime (LiteSVM) not available offline.")
    else:
        print(f"  ELF not found: {elf_path}")
    
    # Comparisons
    print("\n" + "-" * 70)
    print("Comparisons (with honesty about comparability):")
    print("-" * 70)
    
    comparisons = compare_implementations(large_timing, crust_timing)
    for comp in comparisons:
        print(f"\n  {comp.workload}:")
        print(f"    Crust: {comp.crust_value}")
        print(f"    Python: {comp.reference_value}")
        print(f"    Comparable: {comp.comparable}")
        print(f"    Notes: {comp.notes}")
    
    # Fixtures
    print("\n" + "-" * 70)
    print("Fixtures Generated:")
    print("-" * 70)
    
    fixtures = generate_fixtures()
    print(f"  Total fixtures: {len(fixtures)}")
    for f in fixtures[:5]:
        print(f"    - {f['name']}")
    if len(fixtures) > 5:
        print(f"    ... and {len(fixtures) - 5} more")
    
    # Save results
    results = {
        "environment": asdict(env),
        "sizes": [asdict(s) for s in sizes],
        "timing_small": asdict(small_timing),
        "timing_large": asdict(large_timing),
        "timing_crust": asdict(crust_timing) if crust_timing else None,
        "comparisons": [asdict(c) for c in comparisons],
        "fixtures_count": len(fixtures),
        "limitations": [
            "Python timing measures interpreted execution, not native code.",
            "Crust ELF execution requires runtime (LiteSVM) not available offline.",
            "ELF load time is not comparable to execution time.",
            "Sizes are comparable (bytes on disk), timing is not directly comparable.",
            "This measures synthetic bookkeeping only, not real stake operations.",
        ],
    }
    
    output_path = os.path.join(script_dir, "measurement_results.json")
    with open(output_path, "w") as f:
        json.dump(results, f, indent=2)
    
    print(f"\nResults saved to: {output_path}")
    
    # Generate SHA-256 of results
    with open(output_path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    print(f"Results SHA-256: {digest}")
    
    print("\n" + "=" * 70)
    print("MEASUREMENT SUITE COMPLETE")
    print("=" * 70)
    
    return results


if __name__ == "__main__":
    run_full_measurement_suite()
