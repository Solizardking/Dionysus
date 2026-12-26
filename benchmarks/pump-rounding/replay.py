# SPDX-License-Identifier: Apache-2.0
"""PUMP-01. Replay from the repo root. All prices are integer base units."""
import argparse
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import sys

from corpus import MAX, Case, Trace, cases, reference, sweep

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from compiler import interp, ir
from compiler.codegen_lean import generate_checked_module
from compiler.codegen_py import generate_python
from compiler.codegen_rust import generate_rust


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def lines(rows):
    return "".join(" ".join(map(str, row)) + "\n" for row in rows)


def result(trace):
    if trace is None:
        return "domain"
    return str(trace.exact_model) if trace.status == "ok" else "trap"


def execute(call, trap, case):
    if len(case) != 7 or any(type(i) is not int or not 0 <= i <= MAX for i in case):
        raise ValueError("expected seven u64 values")
    s, t, q, r, x, p, c = case
    if not call("admitted", s, t, q, r, p, c):
        return "domain"
    try:
        return str(call("quote", *case))
    except trap:
        return "trap"


def compare(name, labels, expected, actual):
    for label, want, got in zip(labels, expected, actual, strict=True):
        if want != got:
            raise ValueError(f"{label} {name}: expected {want}, got {got}")


def stages(label, case, trace, call):
    """Check the pre-cap quotient even when the cap would hide a difference."""
    s, t, q, r, x, p, c = case
    if trace is None or trace.status != "ok":
        return ("", "", "")
    a = call("adjusted", s, r, x, p, c)
    z = call("quotient", s, t, q, a)
    residual = a * (t if s == 0 else q) - z * trace.divisor
    got = (a, z, residual)
    want = (trace.adjusted, trace.quotient, trace.remainder)
    compare(label, ("adjusted", "quotient", "remainder"), want, got)
    if s:
        gross = z + int(s == 1 and x > 0)
        compare(label, ("protocol", "creator"), (trace.protocol, trace.creator),
                (call("fees", gross, p, 0), call("fees", gross, 0, c)))
    return got


def compare_targets(labels, inputs, traces, sdk_dir, compiled, rust, lean):
    # Big integers in the SDK are not u64. Compare even out-of-range answers
    # with the unbounded model, but do not count those as native matches.
    subset = [(k, c, str(t.exact_model)) for k, c, t in zip(labels, inputs, traces)
              if t is not None]
    ids, sample, answers = zip(*subset)
    expected = list(map(result, traces))
    if sdk_dir:
        import sdk
        for version, actual in sdk.replay(sdk_dir, lines(sample)):
            compare(version, ids, answers, actual)
            print(f"SDK {version}: {len(actual)} unbounded answers checked")
    if compiled:
        import targets
        for name, actual in targets.replay(rust, lean, lines(inputs)):
            compare(name, labels, expected, actual)
            print(f"{name}: {len(actual)} checked outcomes")

    return {
        "rows": len(inputs),
        "outcomes": dict(Counter(t.status if t else "domain" for t in traces)),
        "inputs_sha256": sha(lines(inputs)),
        "checked_sha256": sha("\n".join(expected) + "\n"),
        "sdk_sha256": sha("\n".join(answers) + "\n"),
    }


def replay(sdk_dir=None, compiled=False, write=False, full=False):
    source = (HERE / "quote.crust").read_text(encoding="utf-8")
    module = interp.load_module(source)
    rust = generate_rust(source)
    lean = generate_checked_module(module, "Pump")
    python = generate_python(module, {})
    ns = {}
    exec(python, ns)

    def native(name, *args):
        return interp.call(module, name, *args)

    def generated(name, *args):
        return ns[name](*args)

    labels, inputs = zip(*cases())
    if len(set(labels)) != len(labels) or len(set(inputs)) != len(inputs):
        raise ValueError("duplicate fixture")
    traces = list(map(reference, inputs))
    expected = list(map(result, traces))
    table = io.StringIO()
    csv_out = csv.writer(table, lineterminator="\n")
    csv_out.writerow(["id", *Case._fields, *Trace._fields, "crust_a", "crust_q",
                      "derived_rem", "interpreter", "python"])
    for k, c, t, want in zip(labels, inputs, traces, expected, strict=True):
        left = execute(native, interp.CrustTrap, c)
        right = execute(generated, ns["CrustTrap"], c)
        compare(k, ("interpreter", "python"), (want, want), (left, right))
        observed = stages(k, c, t, native)
        stages(k, c, t, generated)
        fields = t if t else [""] * (len(Trace._fields) - 1) + ["domain"]
        csv_out.writerow([k, *c, *fields, *observed, left, right])

    primary = compare_targets(labels, inputs, traces, sdk_dir, compiled, rust, lean)
    print("Interpreter and generated Python:", primary["rows"], primary["outcomes"])
    if full:
        batch = list(sweep())
        refs = list(map(reference, batch))
        for i, (row, ref) in enumerate(zip(batch, refs, strict=True)):
            actual = (execute(native, interp.CrustTrap, row),
                      execute(generated, ns["CrustTrap"], row))
            compare(i, ("interpreter", "python"), (result(ref),) * 2, actual)
        extra = compare_targets(range(len(batch)), batch, refs, sdk_dir, compiled, rust, lean)
        print("Extended sweep:", extra["rows"], extra["outcomes"])
    manifest = {
        "primary": primary,
        "artifacts_sha256": {
            "typed_ir": sha(ir.dumps(ir.lower_module(module, {}))),
            "generated_rust": sha(rust), "checked_lean": sha(lean),
            "generated_python": sha(python), "results.csv": sha(table.getvalue()),
        },
        "compiler_sha256": {
            path.name: sha(path.read_bytes())
            for name, mod in sorted(sys.modules.items())
            if name == "compiler" or name.startswith("compiler.")
            for path in [Path(mod.__file__)]
        },
        "files_sha256": {f: sha((HERE / f).read_bytes()) for f in
                         ("quote.crust", "corpus.py", "sdk.py", "targets.py",
                          "replay.py", "test_rounding.py")},
    }
    receipt = HERE / "receipt.json"
    if full:
        manifest["sweep"] = extra
    elif not write:
        # A quick check verifies only the primary data and source pins.
        recorded = json.loads(receipt.read_bytes())
        recorded.pop("sweep")
        if recorded != manifest or (HERE / "results.csv").read_bytes() != table.getvalue().encode():
            raise ValueError("primary receipt or table drift")
        return
    outputs = {"results.csv": table.getvalue(),
               "receipt.json": json.dumps(manifest, sort_keys=True, indent=2) + "\n"}
    for file, content in outputs.items():
        path = HERE / file
        if write:
            if not (sdk_dir and compiled and full):
                raise ValueError("--write requires --sdk-dir, --compiled and --full")
            path.write_bytes(content.encode())
        elif path.read_bytes() != content.encode():
            raise ValueError(f"{file} differs from recorded result")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-dir", type=Path, help="offline npm archive directory")
    parser.add_argument("--compiled", action="store_true", help="also require rustc and lean")
    parser.add_argument("--full", action="store_true", help="include the 66,750-row sweep")
    parser.add_argument("--write", action="store_true", help="regenerate with all checks")
    replay(**vars(parser.parse_args()))
