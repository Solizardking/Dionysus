"""MET-02 comparison runner (issue #653).

Compiles fee_allocation.crust to Python with the repository Crust
toolchain, runs every fixture through both the compiled Crust functions
and the independent Fraction-based reference (reference.py), checks the
documented conservation identities, verifies expected traps outside the
supported domain, and spot-checks the Crust interpreter (`crust eval`)
against the compiled output. Writes results.json and receipt.json.

Usage (from the repository root):
    python3 research/amm-performance/met02-fee-allocation/compare.py

Set CRUST_BIN to override the toolchain path (default: ./crust at the
repository root, found by walking up from this file).
"""

import hashlib
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reference as ref  # noqa: E402


def find_crust() -> pathlib.Path:
    env = os.environ.get("CRUST_BIN")
    if env:
        return pathlib.Path(env)
    for parent in [HERE, *HERE.parents]:
        candidate = parent / "crust"
        if candidate.is_file():
            return candidate
    raise SystemExit("crust toolchain not found; set CRUST_BIN")


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_compiled(crust: pathlib.Path):
    tmp = tempfile.mkdtemp(prefix="met02-")
    out = pathlib.Path(tmp) / "fee_allocation_compiled.py"
    subprocess.run(
        [str(crust), "check", str(HERE / "fee_allocation.crust")],
        check=True, capture_output=True, text=True,
    )
    subprocess.run(
        [str(crust), "compile", str(HERE / "fee_allocation.crust"),
         "--target", "python", "--out", str(out)],
        check=True, capture_output=True, text=True,
    )
    spec = importlib.util.spec_from_file_location("fee_allocation_compiled", out)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    crust = find_crust()
    fixtures = json.loads((HERE / "fixtures.json").read_text())
    compiled = load_compiled(crust)
    failures = []
    counts = {"mm_split": 0, "host_split": 0, "mixed_split": 0,
              "positions": 0, "expected_traps": 0, "interpreter_spot_checks": 0}
    max_dust = 0

    def eq(label, crust_value, reference_value):
        if crust_value != reference_value:
            failures.append(f"{label}: crust={crust_value} reference={reference_value}")

    for case in fixtures["mm_split"]:
        fee, bps = case["trading_fee"], case["protocol_share_bps"]
        eq(f"protocol_fee{fee,bps}", compiled.protocol_fee(fee, bps),
           ref.protocol_fee(fee, bps))
        eq(f"lp_fee{fee,bps}", compiled.lp_fee(fee, bps), ref.lp_fee(fee, bps))
        if compiled.protocol_fee(fee, bps) + compiled.lp_fee(fee, bps) != fee:
            failures.append(f"mm conservation broken at fee={fee} bps={bps}")
        counts["mm_split"] += 1

    for case in fixtures["host_split"]:
        amount = case["protocol_fee"]
        eq(f"host_fee{amount}", compiled.host_fee(amount), ref.host_fee(amount))
        eq(f"protocol_remainder{amount}", compiled.protocol_remainder(amount),
           ref.protocol_remainder(amount))
        if compiled.host_fee(amount) + compiled.protocol_remainder(amount) != amount:
            failures.append(f"host conservation broken at {amount}")
        counts["host_split"] += 1

    for case in fixtures["mixed_split"]:
        fee = case["trading_fee"]
        mm_in, total_in, bps = (case["mm_amount_in"], case["total_amount_in"],
                                case["protocol_share_bps"])
        mm_fee = compiled.total_mm_fee(fee, mm_in, total_in)
        lo_fee = compiled.total_limit_order_fee(fee, mm_in, total_in)
        eq("total_mm_fee", mm_fee, ref.total_mm_fee(fee, mm_in, total_in))
        eq("total_limit_order_fee", lo_fee,
           ref.total_limit_order_fee(fee, mm_in, total_in))
        mm_protocol = compiled.protocol_fee(mm_fee, bps)
        mm_lp = compiled.lp_fee(mm_fee, bps)
        lo_participant = compiled.limit_order_participant_fee(lo_fee)
        host = compiled.mixed_host_fee(mm_protocol, lo_fee, bps)
        remainder = compiled.mixed_protocol_remainder(mm_protocol, lo_fee, bps)
        eq("mixed_host_fee", host, ref.mixed_host_fee(mm_protocol, lo_fee, bps))
        eq("mixed_protocol_remainder", remainder,
           ref.mixed_protocol_remainder(mm_protocol, lo_fee, bps))
        if mm_lp + lo_participant + remainder + host != fee:
            failures.append(f"mixed conservation broken at {case}")
        counts["mixed_split"] += 1

    for case in fixtures["positions"]:
        total, weights = case["total"], case["weights"]
        weight_sum = sum(weights)
        credits = [compiled.position_fee_floor(total, w, weight_sum) for w in weights]
        expected = [ref.position_fee_floor(total, w, weight_sum) for w in weights]
        eq(f"position credits total={total} weights={weights}", credits, expected)
        dust = total - sum(credits)
        max_dust = max(max_dust, dust)
        if not 0 <= dust < max(len(weights), 1):
            failures.append(f"position dust out of bound at {case}: dust={dust}")
        counts["positions"] += 1

    for case in fixtures["expected_traps"]:
        fn = getattr(compiled, case["function"])
        try:
            value = fn(*case["args"])
            failures.append(f"expected trap, got {value}: {case}")
        except compiled.CrustTrap:
            counts["expected_traps"] += 1

    # Interpreter spot-checks: compiled Python must match `crust eval`.
    spot = [("protocol_fee", [101, 1000]), ("lp_fee", [101, 1000]),
            ("host_fee", [10]), ("total_mm_fee", [101, 1, 3]),
            ("limit_order_participant_fee", [67]),
            ("mixed_host_fee", [3, 67, 1000]),
            ("position_fee_floor", [100, 1, 3])]
    for name, args in spot:
        proc = subprocess.run(
            [str(crust), "eval", str(HERE / "fee_allocation.crust"), name,
             json.dumps(args), "--value-only"],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            failures.append(f"interpreter eval failed for {name}{args}: {proc.stderr}")
            continue
        eq(f"interpreter {name}{args}", int(proc.stdout.strip()),
           getattr(compiled, name)(*args))
        counts["interpreter_spot_checks"] += 1

    results = {
        "schema": "met02-results-1",
        "issue": 653,
        "counts": counts,
        "max_position_dust": max_dust,
        "failures": failures,
        "status": "pass" if not failures else "fail",
    }
    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    receipt = {
        "schema": "met02-receipt-1",
        "issue": 653,
        "pinned_reference": {
            "url": "https://docs.meteora.ag/core-products/dlmm/formulas",
            "section": "Fee Split",
            "retrieved": "2026-12-26",
            "license_note": "Documentation page; no code or text copied, "
                            "only the published arithmetic rules re-implemented.",
        },
        "hashes_sha256": {
            name: sha256(HERE / name)
            for name in ["fee_allocation.crust", "reference.py",
                         "fixtures.json", "compare.py", "results.json"]
        },
        "python_version": sys.version.split()[0],
        "counts": counts,
        "status": results["status"],
    }
    (HERE / "receipt.json").write_text(json.dumps(receipt, indent=1) + "\n")
    print(json.dumps(results, indent=1))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
