#!/usr/bin/env python3
"""Axioms gate for the repo's standalone Lean model files.

    python3 tools/lean_axioms_gate.py                  # check the default list
    python3 tools/lean_axioms_gate.py FILE [FILE ...]  # check only these files
    python3 tools/lean_axioms_gate.py --report-file lean-axioms-report.json

Why this gate exists: a Lean proof that compiles can still rest on
`sorry` — the elaborator accepts it with a warning, and the theorem
then depends on the axiom `sorryAx`, which makes every claim proved
from it vacuous. PR #384's ShrincsState check was done by hand
(running the file and eyeballing its `#print axioms` output). This
gate makes that check mechanical and CI-enforced:

  * each gated file is compiled with the repo's pinned toolchain
    (lean-toolchain at the root: leanprover/lean4:v4.36.0);
  * every theorem/lemma the file declares gets a `#print axioms`
    line — the ones the file already prints are reused, and the
    missing ones are appended to a TEMPORARY copy placed next to the
    source (same directory, so module resolution is unchanged). The
    source file itself is never modified, and the copy is deleted
    afterwards, pass or fail;
  * the gate fails when compilation fails, when fewer axiom reports
    come back than `#print axioms` lines were run, or when any
    report mentions `sorryAx`.

Default file list: the standalone model files — single .lean files
with no lakefile and no sibling imports, all on the root toolchain:

  * the root models (CrustToken, PqShield, Protection, Receipt,
    ShrincsState, Targets, Transition);
  * alpha/Transition.lean, bitcoin/BitcoinPolicy.lean, lean/Once.lean;
  * conformance/conservation/Conservation.lean and
    conformance/nat_equality/Expansion.lean (Expansion's build is
    already gated by nat-equality-model.yml, but nothing checked its
    axioms before);
  * examples/checked-u64/Margin.lean,
    examples/evidence-set/AgentBudget.lean,
    research/quantum-olympics/Rotation.lean;
  * svm-notes/notes/svmn-0002-pq-signature-sizes/lean/Note.lean
    (its build is covered by the svm-notes note check; its axioms
    were not checked).

Deliberately NOT in the default list:

  * examples/crypto-notes/svm-hybrid-pq-authorization/lean/ — its
    own project, covered by its own path-filtered workflow
    (.github/workflows/svm-hybrid-pq-authorization.yml), which runs
    this same gate scoped to its two files;
  * crust-svm/ — a lake project, built by crust-svm-check.yml;
  * svm-notes/research/clarity-capped-counter/ — a lake project on a
    different toolchain pin (v4.37.1), built with
    `lake build --wfail` by clarity-capped-counter.yml (PR #361);
  * native/*.lean — not standalone: they import each other
    (`import AntonTrade`, `import CrustToken`, ...) and need a
    module search path a bare `lean` call does not provide; several
    are already exercised by the per-area native workflows;
  * crypto-notes/tools/**, percolator-crust/**, prover/**, tests/** —
    tooling, fixtures and benchmarks, not standalone model files.

Scope: this gate establishes that the gated files compile and that
none of their theorems depend on sorryAx. It says nothing about
whether the theorems say what their names claim — model-level, like
everything in this repo. Exit codes: 0 all files pass, 1 a file
fails to compile or depends on sorryAx, 2 usage/environment errors
(a gated file or the lean binary is missing). Standard library only.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FILES = (
    "CrustToken.lean",
    "PqShield.lean",
    "Protection.lean",
    "Receipt.lean",
    "ShrincsState.lean",
    "Targets.lean",
    "Transition.lean",
    "alpha/Transition.lean",
    "bitcoin/BitcoinPolicy.lean",
    "lean/Once.lean",
    "conformance/conservation/Conservation.lean",
    "conformance/nat_equality/Expansion.lean",
    "examples/checked-u64/Margin.lean",
    "examples/evidence-set/AgentBudget.lean",
    "research/quantum-olympics/Rotation.lean",
    "svm-notes/notes/svmn-0002-pq-signature-sizes/lean/Note.lean",
)

DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|noncomputable)\s+)*"
    r"(?:theorem|lemma)\s+([A-Za-z_][\w.']*)")
PRINT_RE = re.compile(r"^\s*#print\s+axioms\s+([A-Za-z_][\w.']*)")
NAMESPACE_RE = re.compile(r"^\s*namespace\s+([A-Za-z_][\w.]*)")
END_RE = re.compile(r"^\s*end\s+([A-Za-z_][\w.]*)\s*$")
REPORT_RE = re.compile(r"depends on axioms|does not depend on any axioms")


def scan(source):
    """Split a Lean file's declarations by enclosing namespace.

    Returns (declared, printed): `declared` is a list of
    (namespace, written name) for every theorem/lemma, in file order;
    `printed` is the set of (namespace, written name) that already
    have a `#print axioms` line. Namespace tracking follows the
    repo's house style: namespaces are closed by a named `end` that
    matches the namespace (a named `end` that matches no open
    namespace — e.g. `end Marks` closing a `section Marks` — leaves
    the stack alone, because sections do not qualify names).
    """
    declared = []
    printed = set()
    stack = []
    for line in source.splitlines():
        m = NAMESPACE_RE.match(line)
        if m:
            stack.append(m.group(1))
            continue
        m = END_RE.match(line)
        if m:
            name = m.group(1)
            if stack and (stack[-1] == name
                          or stack[-1].endswith("." + name)):
                stack.pop()
            continue
        prefix = stack[-1] if stack else ""
        m = DECL_RE.match(line)
        if m:
            declared.append((prefix, m.group(1)))
            continue
        m = PRINT_RE.match(line)
        if m:
            printed.add((prefix, m.group(1)))
    return declared, printed


def _covered(printed, prefix, name):
    if (prefix, name) in printed:
        return True
    dotted = f"{prefix}.{name}" if prefix else name
    return ("", dotted) in printed


def missing_prints(declared, printed):
    """Declared theorems with no `#print axioms` line yet.

    Returns an insertion-ordered dict: namespace -> [written names].
    """
    missing = {}
    for prefix, name in declared:
        if _covered(printed, prefix, name):
            continue
        names = missing.setdefault(prefix, [])
        if name not in names:
            names.append(name)
    return missing


def render_appends(missing):
    """Render the `#print axioms` lines for the missing theorems.

    Each namespace's prints are wrapped in a reopened namespace block
    so the written (bare) names resolve exactly as they do in the
    file's own prints.
    """
    lines = ["",
             "/- Axioms gate: prints appended by tools/lean_axioms_gate.py",
             "   to this temporary copy only; the source file is unchanged. -/"]
    for prefix, names in missing.items():
        if prefix:
            lines.append(f"namespace {prefix}")
        for name in names:
            lines.append(f"#print axioms {name}")
        if prefix:
            lines.append(f"end {prefix}")
    return "\n".join(lines) + "\n"


def check_file(root, rel, lean):
    """Compile one file and check its axiom reports. Returns a dict.

    Never modifies the source: when prints are missing, lean runs on
    a temporary sibling copy with the prints appended, and the copy
    is removed afterwards.
    """
    root = Path(root)
    path = root / rel
    source = path.read_text(encoding="utf-8")
    declared, printed = scan(source)
    missing = missing_prints(declared, printed)
    appended = sum(len(names) for names in missing.values())
    expected_reports = len(printed) + appended
    target = path
    tmp = None
    if missing:
        tmp = path.with_name(path.stem + "_AxiomsGate.lean")
        tmp.write_text(source + render_appends(missing), encoding="utf-8")
        target = tmp
    try:
        proc = subprocess.run(
            [lean, str(target)], cwd=root,
            capture_output=True, text=True, timeout=900)
        output = proc.stdout + proc.stderr
        returncode = proc.returncode
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    reports = len(REPORT_RE.findall(output))
    sorry = "sorryAx" in output
    ok = returncode == 0 and not sorry and reports >= expected_reports
    result = {
        "file": rel,
        "theorems": len(declared),
        "prints_already_present": len(printed),
        "prints_appended": appended,
        "axiom_reports": reports,
        "sorryAx": sorry,
        "lean_exit": returncode,
        "ok": ok,
    }
    if not ok:
        result["output_tail"] = "\n".join(output.splitlines()[-20:])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "files", nargs="*", metavar="FILE",
        help="files to check, relative to the repo root "
             "(default: the gate's standalone model list)")
    parser.add_argument(
        "--lean", default=os.environ.get("LEAN", "lean"),
        help="lean binary to use (default: $LEAN or 'lean')")
    parser.add_argument(
        "--report-file", metavar="PATH",
        help="also write the report as JSON to PATH")
    args = parser.parse_args(argv)

    files = list(args.files) if args.files else list(FILES)
    for rel in files:
        if not (ROOT / rel).is_file():
            print(f"error: gated file not found: {rel}", file=sys.stderr)
            return 2

    results = []
    for rel in files:
        try:
            result = check_file(ROOT, rel, args.lean)
        except FileNotFoundError:
            print(f"error: lean binary not found: {args.lean}",
                  file=sys.stderr)
            return 2
        except subprocess.TimeoutExpired:
            print(f"error: lean timed out on {rel}", file=sys.stderr)
            return 2
        results.append(result)
        status = "PASS" if result["ok"] else "FAIL"
        print(f"{status} {rel} "
              f"({result['theorems']} theorems, "
              f"{result['prints_appended']} prints appended, "
              f"{result['axiom_reports']} axiom reports"
              f"{', sorryAx PRESENT' if result['sorryAx'] else ''})")
        if not result["ok"] and "output_tail" in result:
            print(result["output_tail"], file=sys.stderr)

    report = {"ok": all(r["ok"] for r in results),
              "lean": args.lean,
              "files": results}
    if args.report_file:
        Path(args.report_file).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
    failed = [r["file"] for r in results if not r["ok"]]
    if failed:
        print(f"axioms gate: {len(failed)} file(s) failed: "
              + ", ".join(failed))
        return 1
    print(f"axioms gate: all {len(results)} file(s) pass, no sorryAx")
    return 0


if __name__ == "__main__":
    sys.exit(main())
