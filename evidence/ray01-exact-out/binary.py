"""RAY-01: the exact-out quote as a native Solana program, checked on this machine only.

    python3 -m pip install solders==0.29.0 z3-solver==5.5.0
    python3 -B evidence/ray01-exact-out/binary.py

1. Z3 checks the compiled bytes against exact_out.crust for every input (verify/wide_expr.py).
2. LiteSVM, a virtual machine in this process, runs the same bytes on a sample of the cases of run.py.
   Every answer must be the one Raydium's own code gives.
3. The 128-bit division subroutine, which step 1 assumes, is compared with big integers.

It writes binary.json. There is no network, wallet or deployment.
"""
import json
import random
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
import run  # noqa: E402
from compiler.sbpf_wide_expr import compile_wide_expr  # noqa: E402
from native.raydium_quote import check_helper  # noqa: E402
from native.wide_expr_bench import VM  # noqa: E402
from verify.wide_expr import prove  # noqa: E402


def main():
    image = compile_wide_expr(run.PORT)
    proof = prove(run.PORT, image)
    paths = {k: v for k, v in proof["result"].items() if k != "seconds"}
    print("Z3", paths)

    rng = random.Random(run.SEED + 1)
    cases = [*run.edges(), *run.bad_rates(), *rng.sample(list(run.small()), 8_000),
             *run.everyday(rng, 8_000), *run.wide(rng, 8_000)]
    with tempfile.TemporaryDirectory() as tmp:
        reference = run.build_reference(Path(tmp))
        first = run.ask(reference, cases)
        for case, answer in zip(cases[:], first):
            if answer.startswith("ok "):
                quote = int(answer.split()[1])
                cases += [case[:8] + (quote,), case[:8] + (quote - 1,)]
        answers = run.ask(reference, cases)

    vm, wrong, units = VM(), 0, {"accepted": 0, "refused": 0, "compute_units": []}
    program = vm.deploy(image)
    for (x, y, out, trade, creator, _, _, on, maximum), answer in zip(cases, answers, strict=True):
        want = int(answer.split()[1]) if answer.startswith("ok ") else None
        got, cost = vm.run(program, [x, y, out, trade, creator, on, maximum])
        wrong += got != want
        units["refused" if want is None else "accepted"] += 1
        if want is not None:
            units["compute_units"].append(cost)
    spent = units.pop("compute_units")
    helper = check_helper(vm, image, 20_000)
    result = {
        "schema": "crust/ray01-exact-out-binary/v1",
        "elf": {"bytes": len(image), "sha256": run.sha(image)},
        "source_sha256": run.sha(run.PORT),
        "z3": paths,
        "litesvm": {"cases": len(cases), **units, "mismatches": wrong,
                    "compute_units_when_accepted": {"mean": round(sum(spent) / len(spent), 1), "max": max(spent)}},
        "division_subroutine": helper,
    }
    (HERE / "binary.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, indent=1))
    return 1 if wrong or paths["status"] != "proved" else 0


if __name__ == "__main__":
    raise SystemExit(main())
