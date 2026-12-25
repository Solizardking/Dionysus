#!/usr/bin/env python3
"""CI parity gate for the Crust Axiom telemetry event schema (PR #525).

    python3 tools/axiom_telemetry_gate.py                  # check, human-readable
    python3 tools/axiom_telemetry_gate.py --check          # same, explicit
    python3 tools/axiom_telemetry_gate.py --json-report    # check, report as JSON
    python3 tools/axiom_telemetry_gate.py --report-file axiom-telemetry-report.json

PR #525 added bounded, opt-in host telemetry (studio/axiom_stream.py):
five event kinds — benchmark, bounty, log, mcp, research — each with
a fixed field set enforced by its constructor and re-validated by
send() before anything leaves the process. The documented contract
for those events is the Event schema table in docs/crust-axiom.md.
That table can drift from the constructors exactly the way the
plugin's advertised tool list drifted before tools/mcp_plugin_sync.py
(PR #350) and the SKILL.md copies drifted before tools/skill_sync.py
(PR #380). This gate fails (exit 1) when:

  * a field the schema emits is missing from the table in
    docs/crust-axiom.md, or is documented under the wrong category
    (schema -> docs drift);
  * the table documents a field, or a whole event kind, that the
    schema does not emit (docs -> schema drift);
  * the table documents an event kind the schema does not have, or
    stops documenting one it does.

The canonical schema is derived from the repo itself, never
duplicated here: the gate imports studio.axiom_stream and exercises
its constructors — minimal inputs give the required fields, maximal
inputs add the optional ones, and snapshot() output minus the
constructor fields gives the attached fields (event_id). Field
categories mean: required = set on every event of the kind,
optional = set only when the source data carries a valid value,
attached = added by snapshot() after construction.

There is deliberately no fix mode: docs/crust-axiom.md is a
hand-written document, not a generated file, so there is nothing
safe to regenerate. Fix drift by editing the side that is wrong —
usually the documentation, to match the constructors — never by
changing emitted telemetry to match the docs without review.

Deliberately NOT checked: the allowed VALUE sets (bounty states,
log levels and codes, research tracks, MCP methods — the STATES /
LEVELS / LOG_CODES / TRACKS / MCP_METHODS constants), field types,
and whether any event is ever actually sent. This gate compares the
documented field lists against the constructor outputs only. It
says nothing about correctness — schema/docs consistency, model
level, like everything in this repo.

Exit codes: 0 in sync, 1 drift, 2 usage/environment errors (the
schema module or the docs page is unreadable). Standard library
only.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DOC_PAGE = "docs/crust-axiom.md"
SCHEMA_HEADING = "## Event schema"
CATEGORIES = ("required", "optional", "attached")

_FIELD = re.compile(r"`([a-z_][a-z0-9_]*)`")
_KIND = re.compile(r"`([a-z]+)`")
_EMPTY_CELL = {"", "—", "-"}


def canonical_schema():
    """The telemetry event schema, derived from studio.axiom_stream.

    Exercises the module's own constructors with minimal and maximal
    valid inputs, so the gate can never drift from the schema it
    checks the documentation against. Returns
    {kind: {"required": [...], "optional": [...], "attached": [...]}}.
    """
    from studio import axiom_stream as ax

    minimal = {
        "bounty": ax.bounty({"slot_id": "gate-probe", "status": "open",
                             "reward_sol": 0}),
        "research": ax.research({"track": "cuda"}),
        "benchmark": ax.benchmark("gate-probe", "a" * 40, 1, 1, 1),
        "mcp": ax.mcp_event("ping", 1, "ok"),
        "log": ax.log_event("startup"),
    }
    maximal = {
        "bounty": ax.bounty({"slot_id": "gate-probe", "status": "open",
                             "reward_sol": 0,
                             "contributor": "gate-probe"}),
        "research": ax.research({"track": "cuda", "revision": "a" * 40,
                                 "pr": 1}),
        "benchmark": ax.benchmark("gate-probe", "a" * 40, 1, 1, 1,
                                  median_cu=1, checked_cases=1),
        "mcp": minimal["mcp"],
        "log": minimal["log"],
    }
    snapshotted = ax.snapshot({
        "slots": [{"slot_id": "gate-probe", "status": "open",
                   "reward_sol": 0, "contributor": "gate-probe"}],
        "research": [{"track": "cuda", "revision": "a" * 40, "pr": 1}],
    })
    attached = {}
    for event in snapshotted:
        attached[event["kind"]] = sorted(
            set(event) - set(maximal[event["kind"]]))

    schema = {}
    for kind, event in minimal.items():
        schema[kind] = {
            "required": sorted(event),
            "optional": sorted(set(maximal[kind]) - set(event)),
            "attached": attached.get(kind, []),
        }
    return schema


def _parse_field_cell(cell, kind, category, problems):
    cell = cell.strip()
    if cell in _EMPTY_CELL:
        return []
    fields = _FIELD.findall(cell)
    residue = _FIELD.sub("", cell).replace(",", "").strip()
    if residue:
        problems.append(
            f"{DOC_PAGE}: the {category} cell for `{kind}` events "
            f"contains unparseable text {residue!r}; list fields "
            "backticked, comma-separated, or use — for none")
    return fields


def documented_schema(text):
    """Parse the Event schema table in docs/crust-axiom.md.

    Returns (schema, problems) with schema in the same shape as
    canonical_schema(). A missing section or table is reported as a
    problem (drift), not an exception: deleting the documented
    contract must fail the gate, not slip past it.
    """
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines)
                     if line.strip() == SCHEMA_HEADING)
    except StopIteration:
        return {}, [f"{DOC_PAGE} has no '{SCHEMA_HEADING}' section; "
                    "the telemetry event schema is not documented"]

    problems = []
    documented = {}
    in_table = False
    saw_data_row = False
    for line in lines[start + 1:]:
        stripped = line.strip()
        if stripped.startswith("## "):
            break
        if not stripped.startswith("|"):
            if saw_data_row:
                break
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if not in_table:
            in_table = True
            continue  # header row
        if all(set(c) <= {"-", ":", " "} for c in cells):
            continue  # separator row
        saw_data_row = True
        if len(cells) != 1 + len(CATEGORIES):
            problems.append(
                f"{DOC_PAGE}: schema table row has {len(cells)} "
                f"cells, expected {1 + len(CATEGORIES)}: {stripped!r}")
            continue
        kind_match = _KIND.fullmatch(cells[0])
        if not kind_match:
            problems.append(
                f"{DOC_PAGE}: schema table row does not start with "
                f"a backticked event kind: {stripped!r}")
            continue
        kind = kind_match.group(1)
        if kind in documented:
            problems.append(
                f"{DOC_PAGE}: schema table lists the `{kind}` "
                "event kind twice")
            continue
        documented[kind] = {
            category: sorted(_parse_field_cell(
                cells[1 + i], kind, category, problems))
            for i, category in enumerate(CATEGORIES)
        }
    if not documented and not problems:
        problems.append(
            f"{DOC_PAGE}: the '{SCHEMA_HEADING}' section has no "
            "schema table")
    return documented, problems


def _category_map(kind_schema):
    return {field: category
            for category in CATEGORIES
            for field in kind_schema[category]}


def check(root, schema):
    """Compare docs/crust-axiom.md under `root` against `schema`.

    Returns a report dict. Raises OSError if the docs page cannot
    be read.
    """
    root = Path(root)
    text = (root / DOC_PAGE).read_text(encoding="utf-8")
    documented, problems = documented_schema(text)

    for kind in sorted(schema):
        if kind not in documented:
            problems.append(
                f"{DOC_PAGE} does not document the `{kind}` event "
                "kind emitted by studio/axiom_stream.py")
    for kind in sorted(documented):
        if kind not in schema:
            problems.append(
                f"{DOC_PAGE} documents the `{kind}` event kind, "
                "which studio/axiom_stream.py does not emit")
    for kind in sorted(set(schema) & set(documented)):
        code = _category_map(schema[kind])
        docs = _category_map(documented[kind])
        for field in sorted(code):
            if field not in docs:
                problems.append(
                    f"{DOC_PAGE} does not document the {code[field]} "
                    f"field `{field}` of `{kind}` events "
                    "(studio/axiom_stream.py emits it)")
            elif docs[field] != code[field]:
                problems.append(
                    f"{DOC_PAGE} documents `{field}` of `{kind}` "
                    f"events as {docs[field]}, but "
                    f"studio/axiom_stream.py treats it as "
                    f"{code[field]}")
        for field in sorted(docs):
            if field not in code:
                problems.append(
                    f"{DOC_PAGE} documents the {docs[field]} field "
                    f"`{field}` of `{kind}` events, which "
                    "studio/axiom_stream.py does not emit")

    return {
        "ok": not problems,
        "doc_page": DOC_PAGE,
        "schema": schema,
        "documented": documented,
        "problems": problems,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="check only (the default; there is no fix mode)")
    parser.add_argument("--root", default=str(ROOT),
                        help="repository root to check (default: this repo)")
    parser.add_argument("--json-report", action="store_true",
                        help="print the report as JSON")
    parser.add_argument("--report-file",
                        help="also write the JSON report to this path")
    args = parser.parse_args(argv)

    try:
        schema = canonical_schema()
    except Exception as exc:  # schema unreadable: environment error
        print(f"axiom_telemetry_gate: cannot load studio.axiom_stream "
              f"schema: {exc}", file=sys.stderr)
        return 2

    try:
        report = check(args.root, schema)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"axiom_telemetry_gate: cannot read {DOC_PAGE}: {exc}",
              file=sys.stderr)
        return 2

    if args.json_report or args.report_file:
        payload = json.dumps(report, indent=2, sort_keys=True)
        if args.json_report:
            print(payload)
        if args.report_file:
            Path(args.report_file).write_text(payload + "\n")
    else:
        if report["ok"]:
            fields = sum(len(kind_schema[category])
                         for kind_schema in schema.values()
                         for category in CATEGORIES)
            print(f"axiom telemetry schema in sync: {len(schema)} "
                  f"event kinds, {fields} documented fields in "
                  f"{DOC_PAGE} match studio/axiom_stream.py")
        else:
            for problem in report["problems"]:
                print(f"FAIL: {problem}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
