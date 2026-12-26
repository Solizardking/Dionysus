"""AMM Arena: oracle self-checks, compiler determinism, multi-tier arithmetic
differential checks, and (when solders is installed) the full VM gate."""
import importlib.util
import random
import struct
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
OPT_ELF_SIZE = 3288
GENERIC_ELF_SIZE = 5424


class OracleTest(unittest.TestCase):
    def test_corpus_shape(self):
        calls = oracle.corpus()
        self.assertEqual(len(calls), 105)
        self.assertEqual([c["code"] for c in calls[:5]],
                         [oracle.NOT_INITIALIZED, 0, oracle.ALREADY_INITIALIZED,
                          oracle.ZERO_AMOUNT, oracle.SLIPPAGE])
        self.assertTrue(all(c["code"] == 0 for c in calls[5:]))
        self.assertEqual(calls[5]["tag"], 1)
        self.assertEqual(calls[6]["tag"], 2)

    def test_fee_identity(self):
        probes = [0, 1, 999, 1000, 1001, (1 << 54) - 1, 1 << 54, MASK64, MASK64 - 615]
        gen = oracle.xorshift64(7)
        probes += [next(gen) for _ in range(500)]
        for v in probes:
            spec_fee = (v // 1000) * 3 + ((v % 1000) * 3) // 1000
            self.assertEqual(spec_fee, (v * 3) // 1000)
            if v < (1 << 54):
                self.assertEqual((997 * v + 999) // 1000, v - spec_fee)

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
        self.assertEqual(len(image), OPT_ELF_SIZE)
        self.assertTrue(image.startswith(b"\x7fELF"))

    def test_missing_kernel_rejected(self):
        broken = SOURCE.replace("fn quote_error", "fn quote_err0r")
        with self.assertRaises(CompileError):
            compile_arena_amm(broken)

    def test_modified_kernel_uses_generic_fallback(self):
        modified = SOURCE.replace("muldiv(amount, 3, 1000)", "muldiv(amount, 4, 1000)")
        image = compile_arena_amm(modified)
        self.assertEqual(len(image), GENERIC_ELF_SIZE)
        self.assertTrue(image.startswith(b"\x7fELF"))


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
        self.assertEqual(row["size"], OPT_ELF_SIZE)
        self.assertEqual(row["log_syscall_cu"], 200)
        self.assertLess(receipt["measurements"]["swap_cu_without_log_syscalls"]["mean"], 100.0)
        self.assertLess(receipt["measurements"]["swap_cu"]["mean"], 300.0)

    def test_modified_kernel_executes_edited_fee(self):
        import replay
        modified = SOURCE.replace("muldiv(amount, 3, 1000)", "muldiv(amount, 4, 1000)")
        h = replay.Harness(compile_arena_amm(modified))
        h.set_pool(bytes(24))
        self.assertTrue(h.call(0, 1_000_000, 1_000_000)["ok"])
        r = h.call(1, 1000, 0)
        self.assertTrue(r["ok"])
        self.assertEqual(r["numbers"][1], (996 * 1_000_000) // 1_000_996)

    def test_exact_log_messages(self):
        import replay
        from solders.instruction import AccountMeta, Instruction
        from solders.message import Message
        from solders.transaction import Transaction

        h = replay.Harness(compile_arena_amm(SOURCE))

        def logs_for(state, tag, a, b):
            h.set_pool(struct.pack("<3Q", *state))
            ix = Instruction(h.pid, struct.pack("<3Q", tag, a, b),
                             [AccountMeta(h.pool, False, True)])
            bh = h.vm.latest_blockhash()
            msg = Message.new_with_blockhash([ix], h.payer.pubkey(), bh)
            res = h.vm.send_transaction(Transaction([h.payer], msg, bh))
            meta = res.meta() if callable(getattr(res, "meta", None)) else res
            return [x for x in meta.logs() if x.startswith("Program log:")]

        self.assertEqual(
            logs_for((0, 0, 0), 0, 10**12, 5 * 10**12),
            ["Program log: pool initialized: reserve x, reserve y",
             "Program log: 0xe8d4a51000, 0x48c27395000, 0x0, 0x0, 0x0"],
        )
        self.assertEqual(
            logs_for((1, 10**12, 5 * 10**12), 1, 45454805675, 0),
            ["Program log: swap: in, out, reserve in, reserve out",
             "Program log: 0xa95514aab, 0x32786a36f4, 0xf369f65aab, 0x459aecf190c, 0x0"],
        )
        self.assertEqual(
            logs_for((1, 10**12, 5 * 10**12), 1, 10**6, MASK64),
            ["Program log: slippage: would receive",
             "Program log: 0x4c10a3, 0xffffffffffffffff, 0x0, 0x0, 0x0"],
        )

    def test_multitier_muldiv_and_fee_differential(self):
        import replay
        h = replay.Harness(compile_arena_amm(SOURCE))
        rng = random.Random(20261225)
        cases = [
            # Tier 1 boundary (net < 2^40, denom < 2^43)
            ((1, (1 << 42), (1 << 43) - 1), 1, (1 << 40) - 1, 0),
            ((1, (1 << 42), (1 << 43) - 1), 1, 1 << 40, 0),
            ((1, (1 << 43) - 10, (1 << 43) - 1), 1, 10, 0),
            ((1, (1 << 43) - 10, (1 << 43) - 1), 1, 11, 0),
            # Fee boundary at 2^54 and u64::MAX
            ((1, 1 << 55, 1 << 55), 1, (1 << 54) - 1, 0),
            ((1, 1 << 55, 1 << 55), 1, 1 << 54, 0),
            ((1, 1 << 55, 1 << 55), 1, (1 << 54) + 1, 0),
            ((1, 10**12, 5 * 10**12), 1, MASK64, 0),
            # Power-of-two divisors and rounding/liquidity boundaries
            ((1, 1 << 32, 1 << 32), 1, 1 << 32, 0),
            ((1, 1000, 1), 1, 1, 0),
            ((1, 1, MASK64), 1, 1, 0),
            ((1, 0, MASK64), 1, 1, 0),
            ((1, MASK64 - 1000, MASK64), 1, 1000, 0),
            ((1, MASK64 - 1000, MASK64), 1, 1001, 0),
        ]
        # Tier 2 / Tier 3 boundary around hi == qb
        for d_target in (1 << 32, 1 << 44, 1 << 52, 1 << 60, MASK64 - 1):
            qb = MASK64 // d_target
            net = min(d_target - 1, 1 << 44)
            a = (net * 1000) // 997 + 1
            if a <= MASK64:
                real_net = a - (a * 3) // 1000
                if 0 < real_net < d_target:
                    rin = d_target - real_net
                    for delta in (-1, 0, 1):
                        rout = min(MASK64, (max(1, qb + delta) << 64) // real_net + 1)
                        cases.append(((1, rin, rout), 1, a, 0))
                        cases.append(((1, rout, rin), 2, a, 0))
        # Seeded random sweeps across all 3 tiers
        for _ in range(300):
            mr = rng.choice([16, 32, 42, 43, 48, 56, 64])
            ma = rng.choice([8, 32, 40, 44, 54, 62, 64])
            rin = rng.randrange(0, 1 << mr)
            rout = rng.randrange(0, 1 << mr)
            a = rng.randrange(0, 1 << ma)
            tag = rng.choice([1, 2])
            st = (1, rin, rout) if tag == 1 else (1, rout, rin)
            cases.append((st, tag, a, 0))

        for st, tag, a, b in cases:
            try:
                o_code, o_state, o_nums = oracle.process(st, tag, a, b)
                o_abort = False
            except oracle.Abort:
                o_code, o_state, o_nums = None, st, None
                o_abort = True
            h.set_pool(struct.pack("<3Q", *st))
            r = h.call(tag, a, b)
            post = h.state()
            if o_abort:
                self.assertFalse(r["ok"])
                self.assertIsNone(r["code"])
            elif o_code != 0:
                self.assertFalse(r["ok"])
                self.assertEqual(r["code"], o_code)
                self.assertEqual(r["numbers"], o_nums)
            else:
                self.assertTrue(r["ok"])
                self.assertEqual(r["numbers"], o_nums)
            self.assertEqual(post, o_state)


if __name__ == "__main__":
    unittest.main()
