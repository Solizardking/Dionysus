# SPDX-License-Identifier: Apache-2.0
"""Additional hand answers, systematic small cases and sensitivity checks."""
from pathlib import Path
import unittest

from corpus import MAX, Case, cases, reference, sweep
from replay import execute, interp, result

SOURCE = Path(__file__).with_name("quote.crust").read_text(encoding="utf-8")
FIXTURES = dict(cases())


def evaluator(source):
    module = interp.load_module(source)

    def run(case):
        return execute(lambda f, *a: interp.call(module, f, *a), interp.CrustTrap, case)

    return run


class Rounding(unittest.TestCase):
    def test_known_answers(self):
        run = evaluator(SOURCE)
        examples = {"k1/0/-1": "3", "k1/0/+0": "4", "k1/0/+1": "4",
                    "k1/1/+0": "5", "k1/2/+0": "2", "split": "7",
                    "cap/1/9": "17", "cap/0/25": "8", "fee/20000": "9998", "fee/20005": "9997",
                    "max-cost": str(MAX), "max-divisor": "5", "no-quote": "domain",
                    "dust/0/1": "0", "negative": "trap", "budget-sum": "trap"}
        for label, expected in examples.items():
            self.assertEqual(run(FIXTURES[label]), expected, label)
            self.assertEqual(result(reference(FIXTURES[label])), expected, label)

    def test_boundary_triples(self):
        # Consecutive requests may land on the very same adjusted input.
        pivots = [k[:-2] for k in FIXTURES if k.startswith("k") and k.endswith("/+0")]
        self.assertEqual(len(pivots), 12)
        for prefix in pivots:
            rows = [FIXTURES[prefix + d] for d in ("-1", "+0", "+1")]
            lo, mid, hi = rows
            self.assertEqual(rows, [mid._replace(x=mid.x+d) for d in (-1, 0, 1)])
            self.assertNotEqual(reference(lo).remainder, 0)
            self.assertEqual(reference(mid).remainder, 0)
            if prefix in ("k25/0/", "k2500/0/"):
                self.assertEqual(reference(hi).adjusted, reference(mid).adjusted)
                self.assertEqual(reference(hi).budget_rem, 10000)
                hi = FIXTURES[prefix + "+2"]
                self.assertEqual(hi.x, mid.x + 2)
            self.assertEqual(reference(hi).adjusted, reference(mid).adjusted + 1)
            self.assertNotEqual(reference(hi).remainder, 0)
            self.assertLess(reference(lo).quotient, reference(mid).quotient)
            self.assertLessEqual(reference(mid).quotient, reference(hi).quotient)

    def test_input_types(self):
        run = evaluator(SOURCE)
        for bad in (-1, MAX+1, 3.0, True, "3"):
            with self.assertRaises(ValueError):
                run(Case(1, 12, 8, 8, bad, 0, 0))

    def test_first_order_mutants(self):
        # Single edits, only in memory. The corpus must see a changed outcome.
        mutations = [
            ("x - 1", "x"), ("smaller(x, r)", "x"), ("smaller(z, r)", "z"),
            ("z + 1", "z"), ("muldiv(a, t", "ceildiv(a, t"),
            ("muldiv(a, q, t + a)", "ceildiv(a, q, t + a)"),
            ("ceildiv(gross, p, 10000) + ceildiv(gross, c, 10000)",
             "ceildiv(gross, p + c, 10000)"),
            ("ceildiv(gross, c", "muldiv(gross, c"),
            ("r < t", "r <= t"), ("side <= 2", "side <= 3"),
        ]
        for before, after in mutations:
            with self.subTest(before=before):
                self.assertEqual(SOURCE.count(before), 1)
                mutant = evaluator(SOURCE.replace(before, after))
                self.assertTrue(any(mutant(c) != result(reference(c))
                                    for c in FIXTURES.values()))

    def test_sweep_has_distinct_cases(self):
        rows = list(sweep())
        self.assertEqual(len(rows), 66750)
        self.assertEqual(len(set(rows)), len(rows))
        self.assertTrue(all(reference(c) is not None for c in rows))


if __name__ == "__main__":
    unittest.main()
