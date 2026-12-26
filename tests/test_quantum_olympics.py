"""The Quantum Olympics replay and page, offline."""
import base64
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import quantum_page  # noqa: E402

BASE = ROOT / "research/quantum-olympics"
spec = importlib.util.spec_from_file_location("quantum_replay", BASE / "replay/replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)
TRACK = json.loads((BASE / "replay/track.json").read_text(encoding="utf-8"))
SAVED = json.loads((BASE / "replay/devnet-replay.json").read_text(encoding="utf-8"))


class QuantumOlympicsTest(unittest.TestCase):
    def test_page_is_current(self):
        self.assertEqual(quantum_page.PAGE.read_text(encoding="utf-8"), quantum_page.page())

    def test_data_agrees(self):
        self.assertEqual([(t["n"], t["signature"]) for t in TRACK["transactions"]],
                         [(t["n"], t["signature"]) for t in SAVED["transactions"]])
        self.assertEqual(sorted(TRACK["programs"]), sorted(SAVED["programs"]))
        self.assertEqual(SAVED["genesis"], replay.DEVNET)
        board = {c["n"]: c.get("value") for c in TRACK["official"]["challenges"]}
        chain = {t["n"]: t for t in SAVED["transactions"]}
        self.assertEqual(board[6], chain[6]["compute_units"])
        self.assertEqual(board[7], chain[7]["bytes"])
        self.assertEqual(board[8], chain[8]["compute_units"])

    def test_each_program_was_deployed_before_it_ran(self):
        for t in SAVED["transactions"]:
            for key in t["programs"].keys() & SAVED["programs"].keys():
                self.assertLess(SAVED["programs"][key]["deployed_slot"], t["slot"])

    def test_agrees_with_the_inventory(self):
        path = BASE / "inventory.json"
        if not path.exists():
            self.skipTest("the inventory is not here yet")
        for a, b in zip(json.loads(path.read_text(encoding="utf-8"))["records"], TRACK["official"]["challenges"], strict=True):
            self.assertEqual((a["challenge"], a["name"]), (b["n"], b["name"]))
            self.assertEqual((a["reported_board"] or {}).get("value"), b.get("value"))

    def test_other_networks_are_refused(self):
        with mock.patch.object(replay, "rpc", return_value="5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d") as rpc:
            with self.assertRaisesRegex(replay.Wrong, "not Solana devnet"):
                replay.replay("https://example.invalid", TRACK)
        rpc.assert_called_once()

    def test_changed_transactions_are_refused(self):
        try:
            from solders.keypair import Keypair
        except ImportError:
            self.skipTest("requires solders")
        key = Keypair.from_seed(bytes(range(32)))        # a made-up key, for this test only
        message = b"\x81\x01" + bytes(40)
        sig = key.sign_message(message)
        row, builder = {"n": 1, "signature": str(sig)}, str(key.pubkey())

        def got(wire, err=None):
            return {"slot": 5, "transaction": [base64.b64encode(wire).decode(), "base64"], "meta": {
                "err": err, "computeUnitsConsumed": 7, "logMessages": ["Program abc consumed 7 of 10 compute units",
                                                                    "Program log: Program abc consumed 9 of 10 compute units"]}}
        good = message + bytes(sig)
        self.assertEqual(replay.transaction(got(good), row, builder)["programs"], {"abc": [7]})
        with self.assertRaisesRegex(replay.Wrong, "does not verify"):
            replay.transaction(got(message[:-1] + b"\x01" + bytes(sig)), row, builder)
        with self.assertRaisesRegex(replay.Wrong, "does not verify"):
            replay.transaction(got(good), row, str(Keypair.from_seed(bytes(32)).pubkey()))
        with self.assertRaisesRegex(replay.Wrong, "failed on chain"):
            replay.transaction(got(good, {"InstructionError": [0, "x"]}), row, builder)


if __name__ == "__main__":
    unittest.main()
