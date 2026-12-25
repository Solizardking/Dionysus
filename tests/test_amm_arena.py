"""AMM Arena: oracle self-checks, compiler determinism, and (when the
solders replay dependency is installed) the full VM correctness gate."""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks" / "amm-arena"))

import oracle  # noqa: E402
from compiler.errors import CompileError  # noqa: E402
from compiler.sbpf_arena_amm import compile_arena_amm  # noqa: E402

SOURCE = (ROOT / "native" / "examples" / "arena_amm.crust").read_text(encoding="utf-8")
MASK64 = (1 << 64) - 1


class OracleTest(unittest.TestCase):
    def test_corpus_shape(self):
        calls = oracle.corpus()
        self.assertEqual(len(calls), 105)
        self.assertEqual([c["code"] for c in calls[:5]],
                         [oracle.NOT_INITIALIZED, 0, oracle.ALREADY_INITIALIZED,
                          oracle.ZERO_AMOUNT, oracle.SLIPPAGE])
        self.assertTrue(all(c["code"] == 0 for c in calls[5:]))
        # The runner's amount rule, spot-checked on the first swap.
        self.assertEqual(calls[5]["tag"], 1)
        self.assertEqual(calls[6]["tag"], 2)

    def test_fee_identity(self):
        # The spec's decomposition and floor(3a / 1000) are one function.
        probes = [0, 1, 999, 1000, 1001, MASK64, MASK64 - 615]
        gen = oracle.xorshift64(7)
        probes += [next(gen) for _ in range(500)]
        for v in probes:
            spec_fee = (v // 1000) * 3 + ((v % 1000) * 3) // 1000
            self.assertEqual(spec_fee, (v * 3) // 1000)

    def test_mul_div_abort_contract(self):
        with self.assertRaises(oracle.Abort):
            oracle.mul_div(1, 1, 0)
        with self.assertRaises(oracle.Abort):
            oracle.mul_div(MASK64, MASK64, 1)
        self.assertEqual(oracle.mul_div(7, 3, 2), 10)

    def test_checked_add_abort_via_huge_swap(self):
        with self.assertRaises(oracle.Abort):
            oracle.process((1, 10**12, 5 * 10**12), 1, MASK64, 0)


class CompilerTest(unittest.TestCase):
    def test_deterministic_and_sized(self):
        image = compile_arena_amm(SOURCE)
        self.assertEqual(image, compile_arena_amm(SOURCE))
        self.assertEqual(len(image), 5424)
        self.assertTrue(image.startswith(b"\x7fELF"))

    def test_missing_kernel_rejected(self):
        broken = SOURCE.replace("fn quote_error", "fn quote_err0r")
        with self.assertRaises(CompileError):
            compile_arena_amm(broken)


@unittest.skipUnless(importlib.util.find_spec("solders"),
                     "solders (LiteSVM) not installed")
class VmGateTest(unittest.TestCase):
    def test_full_replay_gate(self):
        import replay
        receipt = replay.run()
        self.assertEqual(receipt["failures"], [])
        self.assertEqual(receipt["corpus"]["passed"], 105)
        self.assertEqual(receipt["fixtures"]["passed"], 19)
        row = receipt["measurements"]["upstream_shaped_row"]
        self.assertEqual(row["size"], 5424)
        self.assertEqual(row["log_syscall_cu"], 200)


if __name__ == "__main__":
    unittest.main()
