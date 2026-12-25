"""The committed stake evidence must describe the committed source."""
import hashlib
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parents[1] / "research/crust-stake/money"


class StakeMoney(unittest.TestCase):
    def test_evidence_matches_source_and_bytes(self):
        from compiler.program_sbpf import compile_program
        source = (HERE / "stake_money.crust").read_text(encoding="utf-8")
        proof, compared = (json.loads((HERE / "results" / n).read_text()) for n in ("proof.json", "compare.json"))
        elf = hashlib.sha256(compile_program(source).elf).hexdigest()
        self.assertEqual({proof["elf_sha256"], compared["crust_elf_sha256"]}, {elf})
        self.assertEqual({proof["source_sha256"], compared["source_sha256"]}, {hashlib.sha256(source.encode()).hexdigest()})
        self.assertEqual((proof["status"], compared["planted_mistakes_found"]), ("proved", 5))
        self.assertTrue(all(row["differences"] == 0 for row in compared["operations"].values()))


if __name__ == "__main__":
    unittest.main()
