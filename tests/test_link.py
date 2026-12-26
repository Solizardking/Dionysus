"""The Crust linker: objects, refusals, the proof on the final bytes, and the saved comparison."""
import copy
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler.errors import CompileError
from compiler.link import LinkError, build_receipt, compile_modules, compile_object, link

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import link_compare as lc  # noqa: E402

RECEIPT = ROOT / "examples/link/payout.link.json"
HAS_Z3, HAS_VM = (importlib.util.find_spec(m) is not None for m in ("z3", "solders"))


def built(modules=None, entry=lc.ENTRY):
    modules = modules or lc.sources()
    objects = compile_modules(modules)
    return modules, objects, link(objects, entry)


class LinkTest(unittest.TestCase):
    def test_saved_receipt_and_comparison_match_this_build(self):
        modules, objects, linked = built()
        saved = json.loads(RECEIPT.read_text(encoding="utf-8"))
        self.assertEqual(build_receipt(modules, objects, linked, saved["proof"]), saved)
        self.assertEqual(saved["proof"]["elf_sha256"], saved["elf_sha256"])
        report = json.loads(lc.SAVED.read_text(encoding="utf-8"))
        self.assertEqual(report["native"]["elf_sha256"], saved["elf_sha256"])

    def test_the_picture_shows_the_saved_numbers(self):
        picture = (ROOT / "docs/assets/linker.svg").read_text(encoding="utf-8")
        saved, report = (json.loads(p.read_text(encoding="utf-8")) for p in (RECEIPT, lc.SAVED))
        shown = [saved["elf_sha256"][:12], f"{saved['elf_bytes']:,} bytes", f"all {report['cases']:,} test inputs",
                 f"Saved: {sum(report['saved_bytes'].values())} bytes", *(f" {part['bytes']:,}<" for part in saved["layout"]),
                 *(f">{report[k]['accepted_cu']['median']}<" for k in ("one_function", "native", "reference"))]
        self.assertEqual([s for s in shown if s not in picture], [])

    def test_sharing(self):
        _, _, linked = built()
        self.assertEqual({p["symbol"]: p["merged"] for p in linked.layout if p["merged"]}, {"fee": ["referral"]})
        self.assertEqual(linked.dropped, ["with_fee"])
        self.assertEqual([p["symbol"] for p in linked.layout].count("crust.muldiv"), 1)

    def test_same_bytes_in_any_module_order_and_process(self):
        modules, _, linked = built()
        self.assertEqual(built(modules[::-1])[2].elf, linked.elf)
        code = "import hashlib,sys;sys.path.insert(0,'scripts');import link_compare as c;" \
               "print(hashlib.sha256(c.link(c.compile_modules(c.sources()),c.ENTRY).elf).hexdigest())"
        got = {subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "PYTHONHASHSEED": seed},
                              capture_output=True, text=True, check=True).stdout.strip() for seed in ("1", "2")}
        self.assertEqual(got, {json.loads(RECEIPT.read_text(encoding="utf-8"))["elf_sha256"]})

    def test_a_function_may_be_called_start(self):
        _, _, linked = built([("a", "fn start(x: u64) -> u64 { x + 1 }")], "start")
        self.assertEqual([p["symbol"] for p in linked.layout], ["crust.start", "start"])

    def test_modules_that_do_not_fit_are_refused(self):
        one = "fn f(a: u64) -> u64 { a }"
        for modules, entry, why in (
            ([("a", one), ("b", one)], "f", "defined in both"),
            ([("a", one)], "g", "no module defines g"),
            ([("a", "fn f(a: u64) -> u64 { g(a) }"), ("b", "fn g(a: u64) -> u64 { f(a) }")], "f", "f -> g -> f"),
        ):
            with self.subTest(why), self.assertRaisesRegex(LinkError, why):
                built(modules, entry)
        caller = compile_object("fn f(a: u64) -> u64 { g(a) }", "a", {"g": 1})
        with self.assertRaisesRegex(LinkError, "no module defines"):
            link([caller], "f")
        with self.assertRaisesRegex(LinkError, "1 arguments, but it takes 2"):
            link([caller, compile_object("fn g(a: u64, b: u64) -> u64 { a + b }", "b")], "f")

    def test_unsupported_source_is_refused(self):
        for source in ("fn f(a: bool) -> u64 { 1 }", "fn f(a: u64) -> bool { a > 1 }", "fn f(a: u64) -> u64 { missing(a) }",
                       "fn f(a: u64) -> u64 { if a > 1 { a } else { 1 } }", "fn f(a: u64) -> u64 { ceildiv(a, a, a) }",
                       "fn f(a: u64, b: u64, c: u64, d: u64, e: u64, g: u64) -> u64 { a }"):
            with self.subTest(source), self.assertRaises(CompileError):
                compile_object(source, "a")

    def test_altered_objects_are_refused(self):
        good = compile_object("fn f(a: u64) -> u64 { muldiv(a, a, 3) }", "a")
        link([good], "f")

        def row(*fields):
            return struct.pack("<BBhi", *fields).hex()
        exit_ = row(0x95, 0, 0, 0)
        for code in ("", "95", row(0x7b, 0x01, 96, 0) + exit_, row(0x79, 0x10, 0, 0) + exit_, row(0xb7, 10, 0, 0) + exit_,
                     row(0x7b, 0x0a, 8, 0) + exit_, row(0x05, 0, 5, 0) + exit_, row(0x85, 0, 0, 1) + exit_,
                     row(0x37, 0, 0, 0) + exit_, row(0x18, 0, 0, 1) + exit_, row(0xb7, 0, 0, 0)):
            bad = copy.deepcopy(good)
            bad["functions"][0].update(code=code, calls=[])
            with self.subTest(code), self.assertRaises(LinkError):
                link([bad], "f")
        for change in ({"calls": []}, {"params": 9}, {"name": "crust.start"}, {"calls": [[0, "f", 1]]}, {"code": None}):
            bad = copy.deepcopy(good)
            bad["functions"][0].update(change)
            with self.subTest(change), self.assertRaises(LinkError):
                link([bad], "f")
        with self.assertRaises(LinkError):
            link([{"schema": "other"}], "f")

    def test_command(self):
        from crustcli.main import main
        if not HAS_Z3:
            self.skipTest("requires z3")
        paths = [str(ROOT / f"examples/link/{m}.crust") for m in lc.MODULES]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "payout.so"
            self.assertEqual(main(["link", *paths, "--entry", "payout", "--check", str(RECEIPT), "--out", str(out)]), 0)
            self.assertEqual(out.read_bytes(), built()[2].elf)
            out.unlink()
            self.assertEqual(main(["link", *paths, "--entry", "after_fee", "--check", str(RECEIPT), "--out", str(out)]), 1)
            self.assertFalse(out.exists())

    @unittest.skipUnless(HAS_Z3, "requires z3")
    def test_proof_refuses_other_programs(self):
        from verify.linked import prove
        from verify.wide_expr import HEADER, Unproved
        modules, _, linked = built()
        texts = [s for _, s in modules]
        self.assertEqual(prove(texts, "payout", linked.elf)["status"], "proved")
        for old, new in (("after_fee(total, fee_bps)", "after_fee(total, referral_bps)"), ("price * count", "price + count")):
            changed = [t.replace(old, new) for t in texts]
            with self.subTest(new), self.assertRaises(Unproved):
                prove(changed, "payout", linked.elf)
        call = next(k for k in range(HEADER, len(linked.elf), 8) if linked.elf[k] == 0x85)
        for at, value in ((call + 4, linked.elf[call + 4] + 1), (call + 1, 0xb0), (call + 2, 1), (len(linked.elf) - 4, 1), (20, 9)):
            image = bytearray(linked.elf)
            image[at] = value
            with self.subTest(at), self.assertRaises(Unproved):
                prove(texts, "payout", bytes(image))

    @unittest.skipUnless(HAS_VM, "requires solders")
    def test_local_vm_agrees_with_the_source(self):
        modules, _, linked = built()
        rows = lc.cases(100)
        saved = json.loads(lc.SAVED.read_text(encoding="utf-8"))
        self.assertEqual(lc.measure(linked.elf, rows, lc.expected(modules, lc.ENTRY, rows))["elf_sha256"], saved["native"]["elf_sha256"])
        nested = [("a", "fn f(a: u64, b: u64) -> u64 { g(a + 1, h(b)) * 18446744073709551615 / (g(b, a) + 1) }"),
                  ("b", "fn g(x: u64, y: u64) -> u64 { let z = h(x); z % (y + 7) }\nfn h(x: u64) -> u64 { x / 3 - 5 }")]
        _, _, program = built(nested, "f")
        rows = [row[:2] for row in rows]
        lc.measure(program.elf, rows, lc.expected(nested, "f", rows))


if __name__ == "__main__":
    unittest.main()
