"""Revelation's committed evidence must describe the committed source, and its resolver must refuse impostors."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parents[1] / "examples/revelation"
sys.path.insert(0, str(HERE))


class Revelation(unittest.TestCase):
    def test_evidence_matches_source_and_bytes(self):
        from compiler.program_sbpf import compile_program
        source = (HERE / "revelation.crust").read_text(encoding="utf-8")
        proof, walk = (json.loads((HERE / "results" / n).read_text()) for n in ("proof.json", "walk.json"))
        elf = hashlib.sha256(compile_program(source).elf).hexdigest()
        self.assertEqual({proof["elf_sha256"], walk["program_sha256"]}, {elf})
        self.assertEqual({proof["source_sha256"], walk["source_sha256"]}, {hashlib.sha256(source.encode()).hexdigest()})
        self.assertEqual(proof["status"], "proved")

    def test_resolver(self):
        try:
            from solders.pubkey import Pubkey
        except ImportError:
            self.skipTest("needs solders")
        import resolve as r
        asset, owner = Pubkey(bytes([7] * 32)), Pubkey(bytes([9] * 32))
        data, ident = b"\x01" + bytes(owner), b"\x02" + bytes(7) + bytes(asset) + bytes(64)
        ask = lambda authority, a=data, i=ident, p=str(r.CORE), q=str(r.IDENTITY): r.resolve(
            {"asset": str(asset), "authority": str(authority)}, p, a, q, i)
        good = r.asset_signer(asset)
        self.assertEqual((ask(good).linked, ask(good).owner), (True, str(owner)))
        for bad in (ask(owner), ask(r.asset_signer(owner)), ask(good, p=str(owner)), ask(good, q=str(owner)), ask(good, a=b""),
                    ask(good, a=b"\x05" + bytes(owner)), ask(good, i=ident[:8] + bytes(96))):
            self.assertFalse(bad.linked)


if __name__ == "__main__":
    unittest.main()
