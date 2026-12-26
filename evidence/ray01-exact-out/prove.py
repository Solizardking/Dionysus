"""RAY-01: check the Lean proof that the two quotes agree, for every u64 input.

    CRUST_LEAN=/path/to/lean-4.36.0/bin/lean python3 -B evidence/ray01-exact-out/prove.py
    (add --write to regenerate the generated part of QuotesAgree.lean first)

QuotesAgree.lean is what compiler/codegen_lean.py generates from native/examples/raydium_exact_in.crust
and exact_out.crust, followed by hand-written proofs. The generated part is made again from the Crust
sources, and prover/lean_audit.py runs Lean, a kernel replay and an axiom check.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from compiler.codegen_lean import generate_checked_module  # noqa: E402
from compiler.interp import load_module  # noqa: E402
from prover.engine import find_lean, lean_version  # noqa: E402
from prover.lean_audit import audit  # noqa: E402

NAMESPACE = "Crust.QuotesAgree"
LEAN = HERE / "QuotesAgree.lean"
END = f"\nend {NAMESPACE}\n"


def main():
    source = "\n".join(p.read_text(encoding="utf-8") for p in (
        ROOT / "native/examples/raydium_exact_in.crust", HERE / "exact_out.crust"))
    old = LEAN.read_text(encoding="utf-8")
    text = generate_checked_module(load_module(source), NAMESPACE) + old.split(END, 1)[1]
    if "--write" in sys.argv[1:]:
        LEAN.write_text(text, encoding="utf-8", newline="\n")
    elif text != old:
        print("FAIL: QuotesAgree.lean is not what the Crust sources generate; run with --write")
        return 1
    lean = find_lean()
    if not lean:
        print("FAIL: Lean not found: set CRUST_LEAN")
        return 1
    print(lean_version(lean))
    result = audit(lean, text)
    print(result.log, end="")
    print(f"PASS: {len(result.theorems)} theorems" if result.accepted else f"FAIL: {result.reason}")
    return 0 if result.accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
