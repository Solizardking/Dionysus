"""P1 differential tests: Crust interpreter + compiled Python backend vs independent reference."""
import hashlib
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from compiler.interp import call, load_module  # noqa: E402
import reference_h2_model as ref  # noqa: E402

U = (1 << 64) - 1
SRC = HERE / "net_h2_account.crust"
MODULE = load_module(SRC.read_text())
SEED = 20261227


def compiled():
    tmp = Path(tempfile.mkdtemp(prefix="crust-net-p1-")) / "gen.py"
    subprocess.run([sys.executable, "-m", "compiler", "compile", str(SRC), "--target", "python", "--out", str(tmp)],
                   cwd=ROOT, check=True, capture_output=True)
    spec = importlib.util.spec_from_file_location("gen_h2", tmp)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


GEN = compiled()


class Diff(unittest.TestCase):
    cases = 0
    mismatches = 0
    digest = hashlib.sha256()

    def agree(self, name, fn, *args):
        a = call(MODULE, name, *args)
        b = getattr(GEN, name)(*args)
        c = fn(*args)
        Diff.cases += 1
        if not (a == b == c):
            Diff.mismatches += 1
        self.assertEqual(a, c, (name, args))
        self.assertEqual(b, c, (name, args))
        Diff.digest.update(json.dumps([name, list(args), c], separators=(",", ":")).encode() + b"\n")

    def vals(self, rng, n):
        edges = [0, 1, 2, 3, 4, 7, 8, 63, 64, 65, U - 1, U]
        return edges + [rng.choice([rng.randrange(0, 10), rng.randrange(0, 100), rng.randrange(0, U + 1)]) for _ in range(n)]

    def test_protocol_and_streams(self):
        rng = random.Random(SEED)
        for p in range(0, 6):
            for auth in (False, True):
                self.agree("h2_confirmed", ref.h2_confirmed, p, auth)
        self.agree("h2_confirmed", ref.h2_confirmed, U, True)
        vals = self.vals(rng, 30)
        for x in vals:
            for y in (0, 1, 4, 8, 64, U):
                self.agree("stream_allowed", ref.stream_allowed, x, y)
                self.agree("reuse_observed", ref.reuse_observed, x, y)
                self.agree("admitted_count", ref.admitted_count, x, y)
                self.agree("batch_overflows", ref.batch_overflows, x, y)
                self.agree("batch_add", ref.batch_add, x, y)
                self.agree("batch_overflows", ref.batch_overflows, x, U - min(x, U))
                self.agree("batch_add", ref.batch_add, U, y)

    def test_concurrency(self):
        rng = random.Random(SEED + 1)
        vals = self.vals(rng, 12)
        for peak in vals:
            for limit in (0, 1, 4, 8, 64):
                for hs in (False, True):
                    for server in (0, 4, 8, U):
                        self.agree("concurrency_respected", ref.concurrency_respected, peak, limit, hs, server)

    def test_budget(self):
        rng = random.Random(SEED + 2)
        for _ in range(800):
            self.agree("batch_within_budget", ref.batch_within_budget, rng.random() < 0.2,
                       rng.choice([rng.randrange(0, 70000), rng.randrange(0, U + 1)]), rng.choice([0, 65536, U]))

    def test_classify(self):
        rng = random.Random(SEED + 3)
        for _ in range(3000):
            admitted = rng.choice([0, 1, 2, 4, 8, 16, 64])
            ok = rng.choice([admitted, max(0, admitted - 1), 0])
            args = (rng.choice([0, 1, 2, 2, 2, 3, U]), rng.random() < 0.85, admitted, ok,
                    rng.choice([0, 0, 0, 1, 3]), rng.choice([0, 1, 2, 4, 5, 8, 9]), rng.choice([1, 4, 8]),
                    rng.random() < 0.7, rng.choice([0, 4, 8, 100]), rng.random() < 0.05,
                    rng.choice([0, 4096, 65536, 65537, U]), rng.choice([65536, U]))
            self.agree("classify_batch", ref.classify_batch, *args)
        fixtures = [
            ((2, True, 4, 4, 0, 4, 4, True, 8, False, 4155, 65536), 0),
            ((1, True, 4, 4, 0, 1, 4, False, 0, False, 4155, 65536), 1),
            ((2, False, 4, 4, 0, 4, 4, True, 8, False, 4155, 65536), 1),
            ((2, True, 4, 4, 0, 5, 4, True, 8, False, 4155, 65536), 2),
            ((2, True, 4, 4, 0, 4, 4, True, 2, False, 4155, 65536), 2),
            ((2, True, 4, 4, 0, 4, 4, True, 8, False, 65537, 65536), 5),
            ((2, True, 4, 3, 0, 4, 4, True, 8, False, 4155, 65536), 4),
            ((2, True, 2, 2, 1, 2, 2, True, 8, False, 32, 65536), 3),
            ((2, True, 0, 0, 0, 0, 4, True, 8, False, 0, 65536), 6),
        ]
        for args, want in fixtures:
            self.assertEqual(ref.classify_batch(*args), want, args)
            self.agree("classify_batch", ref.classify_batch, *args)


if __name__ == "__main__":
    res = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(Diff))
    print(json.dumps({"cases": Diff.cases, "mismatches": Diff.mismatches, "corpus_sha256": Diff.digest.hexdigest(), "seed": SEED}, sort_keys=True))
    sys.exit(0 if res.wasSuccessful() else 1)
