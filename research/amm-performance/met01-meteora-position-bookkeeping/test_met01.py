#!/usr/bin/env python3
"""MET-01 tests: the native Crust model parses, type-checks and executes in
Crust's real parser/typechecker/interpreter (compiler.interp) and matches
the independent Fraction-based reference (reference.py) on every fixture,
plus conservation properties and negative controls."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # repo root at research/amm-performance/<this dir>
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from compiler.interp import call, load_module  # noqa: E402
from compiler.parser import parse_source  # noqa: E402
from compiler.typecheck import check_module  # noqa: E402
import reference  # noqa: E402

SOURCE = (HERE / "position_bookkeeping.crust").read_text()

class Met01Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_module(SOURCE)

    def test_typechecks(self):
        check_module(parse_source(SOURCE))

    def test_matches_reference(self):
        for name, cases in reference.FIXTURES.items():
            fn = getattr(reference, name)
            for args in cases:
                self.assertEqual(call(self.module, name, *args), fn(*args),
                                 f"{name}{args}")

    def test_conservation_floor_favors_pool(self):
        # Minted shares never redeem for more liquidity value than deposited,
        # and two positions' pro-rata withdrawals never exceed the bin amount.
        for l_in, l_bin, supply in [(7,100,99),(999,1000,3),(333,1500,1500),
                                    (12345,67890,54321),(1,3,2)]:
            minted = call(self.module, "mint_shares", l_in, l_bin, supply)
            back = call(self.module, "withdraw_amount", minted,
                        l_bin + l_in, supply + minted)
            self.assertLessEqual(back, l_in, (l_in, l_bin, supply))
        for a, b, amount in [(1,2,100),(333,667,1000),(7,7,15)]:
            total = (call(self.module, "withdraw_amount", a, amount, a + b)
                     + call(self.module, "withdraw_amount", b, amount, a + b))
            self.assertLessEqual(total, amount)

    def test_two_positions_share_one_bin(self):
        # Fictional positions A then B deposit into one bin; after B's
        # deposit, A's pro-rata claim is unchanged in value terms (floor
        # dust stays in the bin), and partial removal below the minimum
        # is rejected while whole-share removal is allowed.
        supply = call(self.module, "mint_shares", 1000, 0, 0)      # A: 1000
        b_shares = call(self.module, "mint_shares", 333, 1000, supply)
        self.assertEqual(b_shares, 333)
        a_out = call(self.module, "withdraw_amount", supply, 1333, supply + b_shares)
        self.assertEqual(a_out, 1000)
        self.assertFalse(call(self.module, "minimum_liquidity_ok", 50, 100))
        self.assertTrue(call(self.module, "minimum_liquidity_ok", 0, 100))

    def test_negative_controls(self):
        # Ceiling instead of floor minting must differ on a dust fixture,
        # and exclusive width must differ: proves fixtures are not vacuous.
        ceil_mint = -(-7 * 99 // 100)
        self.assertNotEqual(call(self.module, "mint_shares", 7, 100, 99), ceil_mint)
        self.assertNotEqual(call(self.module, "position_width", 0, 69), 69)
        self.assertNotEqual(call(self.module, "withdraw_amount", 1, 100, 3), 34)

    def test_u64_overflow_boundary(self):
        # Documented limitation: the u64 model traps where the real
        # program's u128 intermediates would not (1e12 * 1e12 > 2^64).
        from compiler.interp import CrustTrap
        with self.assertRaises(CrustTrap):
            call(self.module, "mint_shares", 10**12, 10**12, 10**12)

if __name__ == "__main__":
    unittest.main(verbosity=2)
