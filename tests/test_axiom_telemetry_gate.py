"""Tests for the CI Axiom telemetry parity gate
(tools/axiom_telemetry_gate.py).

The gate keeps the Event schema table in docs/crust-axiom.md in
sync, in both directions, with the telemetry event schema derived
from studio.axiom_stream's constructors (required / optional /
attached fields per event kind). These tests pin the comparison
rules on synthetic trees and schemas, pin the derived schema
against the constructors, and check that the committed tree
itself passes.
"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "axiom_telemetry_gate", ROOT / "tools" / "axiom_telemetry_gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

SCHEMA = {
    "bounty": {"required": ["kind", "slot_id"],
               "optional": ["contributor"], "attached": ["event_id"]},
    "log": {"required": ["code", "kind", "level"],
            "optional": [], "attached": []},
}


def cell(fields):
    return ", ".join(f"`{name}`" for name in fields) or "—"


def doc_text(schema=SCHEMA, extra_prose=True):
    lines = ["# Crust × Axiom", ""]
    if extra_prose:
        lines += ["Prose about telemetry.", ""]
    lines += ["## Event schema", "",
              "The documented contract.", "",
              "| Event kind | Required fields | Optional fields "
              "| Attached fields |",
              "| --- | --- | --- | --- |"]
    for kind in sorted(schema):
        lines.append(
            f"| `{kind}` | {cell(schema[kind]['required'])} "
            f"| {cell(schema[kind]['optional'])} "
            f"| {cell(schema[kind]['attached'])} |")
    lines += ["", "Trailing prose after the table.", ""]
    return "\n".join(lines)


def write_tree(root, text):
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "crust-axiom.md").write_text(
        text, encoding="utf-8")


class DocumentedSchemaTest(unittest.TestCase):
    def test_parses_the_table(self):
        documented, problems = gate.documented_schema(doc_text())
        self.assertEqual(problems, [])
        self.assertEqual(documented, SCHEMA)

    def test_missing_section_is_a_problem(self):
        documented, problems = gate.documented_schema("# Title\n")
        self.assertEqual(documented, {})
        self.assertTrue(any("Event schema" in p for p in problems),
                        problems)


class CheckTest(unittest.TestCase):
    def run_check(self, text, schema=SCHEMA):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_tree(root, text)
            return gate.check(root, schema)

    def test_matching_docs_pass(self):
        report = self.run_check(doc_text())
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["problems"], [])

    def test_undocumented_field_fails(self):
        schema = {"bounty": {"required": ["kind", "slot_id"],
                             "optional": ["contributor", "wallet"],
                             "attached": ["event_id"]},
                  "log": SCHEMA["log"]}
        report = self.run_check(doc_text(), schema)
        self.assertFalse(report["ok"], report)
        self.assertTrue(any("wallet" in p and "does not document" in p
                            for p in report["problems"]), report)

    def test_documented_field_the_schema_lacks_fails(self):
        text = doc_text().replace("`contributor`",
                                  "`contributor`, `wallet`")
        report = self.run_check(text)
        self.assertFalse(report["ok"], report)
        self.assertTrue(any("wallet" in p and "does not emit" in p
                            for p in report["problems"]), report)

    def test_category_mismatch_fails(self):
        text = doc_text().replace(
            "| `bounty` | `kind`, `slot_id` | `contributor` "
            "| `event_id` |",
            "| `bounty` | `contributor`, `kind`, `slot_id` | — "
            "| `event_id` |")
        report = self.run_check(text)
        self.assertFalse(report["ok"], report)
        self.assertTrue(any("contributor" in p and "required" in p
                            for p in report["problems"]), report)

    def test_missing_kind_row_fails(self):
        text = doc_text(schema={"bounty": SCHEMA["bounty"]})
        report = self.run_check(text)
        self.assertFalse(report["ok"], report)
        self.assertTrue(any("`log`" in p and "does not document" in p
                            for p in report["problems"]), report)

    def test_extra_kind_row_fails(self):
        schema = dict(SCHEMA)
        text = doc_text(schema={**SCHEMA,
                                "metric": {"required": ["kind"],
                                           "optional": [],
                                           "attached": []}})
        report = self.run_check(text, schema)
        self.assertFalse(report["ok"], report)
        self.assertTrue(any("`metric`" in p and "does not emit" in p
                            for p in report["problems"]), report)

    def test_unparseable_cell_fails(self):
        text = doc_text().replace("`contributor`",
                                  "contributor (sometimes)")
        report = self.run_check(text)
        self.assertFalse(report["ok"], report)
        self.assertTrue(any("unparseable" in p
                            for p in report["problems"]), report)


class CanonicalSchemaTest(unittest.TestCase):
    def test_schema_comes_from_the_constructors(self):
        schema = gate.canonical_schema()
        self.assertEqual(sorted(schema),
                         ["benchmark", "bounty", "log", "mcp",
                          "research"])
        self.assertEqual(schema["bounty"]["required"],
                         ["kind", "reward_sol", "slot_id", "status"])
        self.assertEqual(schema["bounty"]["optional"],
                         ["contributor"])
        self.assertEqual(schema["bounty"]["attached"], ["event_id"])
        self.assertEqual(schema["research"]["attached"],
                         ["event_id"])
        self.assertEqual(schema["benchmark"]["optional"],
                         ["checked_cases", "median_cu"])
        self.assertEqual(schema["mcp"]["optional"], [])
        self.assertEqual(schema["log"]["required"],
                         ["code", "kind", "level"])


class CurrentTreeTest(unittest.TestCase):
    def test_committed_tree_passes(self):
        report = gate.check(ROOT, gate.canonical_schema())
        self.assertTrue(report["ok"], report)


if __name__ == "__main__":
    unittest.main()
