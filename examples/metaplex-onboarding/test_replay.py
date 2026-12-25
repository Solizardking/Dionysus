# SPDX-License-Identifier: Apache-2.0
"""Run directly from this checkout. No packages or network required."""
from hashlib import sha256
from itertools import product
import unittest

from replay import HERE, replay
from compiler import interp, ir
from compiler.typecheck import check_module


class TestProfile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (HERE / "profile.crust").read_text(encoding="utf-8")
        cls.module = interp.load_module(cls.source)

    def test_compiler_receipt(self):
        # UTF-8 with LF, including the final newline. See README for the compiler pin.
        lowered = ir.dumps(ir.lower_module(self.module, check_module(self.module)))
        self.assertEqual(sha256(self.source.encode()).hexdigest(),
                         "3df5d59097f717f7723c51c9473cac7bfcf68729a98086158f7139c201966704")
        self.assertEqual(sha256(lowered.encode()).hexdigest(),
                         "535da6baa09b04e6cb21cc375bc18ae79d7d4c9b3375b395068d893eb8bd8e02")

    def test_all_pairs(self):
        # Independent inputs, including a changed name with the same capability.
        profiles = list(product(("Pip", "Moss"), ("count-words", "count-lines")))
        for current, saved in product(profiles, repeat=2):
            with self.subTest(current=current, saved=saved):
                result = interp.call(self.module, "matches", *current, *saved)
                self.assertIs(result, current == saved)

    def test_walkthrough(self):
        for name in ("Pip", "Moss"):
            with self.subTest(name=name):
                self.assertEqual(list(replay(name)), [
                    f"create: profile={name}/count-words receipt={name}/count-words -> MATCH",
                    f"edit: profile={name}/count-lines receipt={name}/count-words -> MISMATCH",
                    f"refresh: profile={name}/count-lines receipt={name}/count-lines -> MATCH",
                ])


if __name__ == "__main__":
    unittest.main()
