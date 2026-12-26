"""The receipt registry: its rules, attacks in a local VM, and a client that never signs."""
import base64
import contextlib
import io
import json
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples/receipt-registry"))
import registry as rr  # noqa: E402

sdk = rr.sdk
HAS_Z3, HAS_VM = bool(find_spec("z3")), bool(find_spec("solders"))
DIGEST, OTHER = "ab" * 32, "cd" * 32
PROGRAM, ALICE, BOB, RECORD = (sdk.address(bytes([n]) * 32) for n in (9, 1, 2, 3))


class ProgramTest(unittest.TestCase):
    @unittest.skipUnless(HAS_Z3, "z3-solver is not installed")
    def test_every_rule_is_proved_and_a_missing_check_is_caught(self):
        self.assertTrue(all(r["status"] == "proved" for r in sdk.prove(rr.SOURCE).receipt["rules"]))
        source = rr.SOURCE.read_text(encoding="utf-8")
        for line in ("    require publisher == record.publisher;\n", "    record.digest = digest;\n"):
            self.assertEqual(source.count(line), 1)
            with self.subTest(line), self.assertRaises(sdk.NotProved):
                sdk.prove(source.replace(line, ""))

    @unittest.skipUnless(HAS_VM, "solders is not installed")
    def test_publish_revoke_and_attacks(self):
        vm = sdk.LocalVm(sdk.build(rr.SOURCE))
        app, alice, bob = vm.app, vm.wallet("alice"), vm.wallet("bob")
        record, second = vm.address("record"), vm.address("second")

        def publish(at, who, digest=DIGEST):
            return app.instruction("publish", {"record": at, "publisher": who}, {"digest": rr.digest_key(digest)})

        def revoke(at, who):
            return app.instruction("revoke", {"record": at, "publisher": who})

        done = vm.send(*rr.prepare(app, DIGEST, record, alice))
        self.assertTrue(done.ok, done.error)
        want = {"publisher": alice, "digest": rr.digest_key(DIGEST), "revoked": 0}
        self.assertEqual(vm.read("Record", record), want)
        # The client's filters depend on these offsets.
        data = vm.data(record)
        self.assertEqual(data[rr.PUBLISHER_AT:rr.PUBLISHER_AT + 32], sdk.address_bytes(alice))
        self.assertEqual(data[rr.DIGEST_AT:], bytes.fromhex(DIGEST) + bytes(8))

        self.assertFalse(vm.send(publish(record, bob, OTHER)).ok)    # overwrite someone's record
        self.assertFalse(vm.send(publish(record, alice, OTHER)).ok)  # or your own
        self.assertFalse(vm.send(revoke(record, bob)).ok)
        self.assertEqual(vm.read("Record", record), want)

        self.assertTrue(vm.send(revoke(record, alice)).ok)
        self.assertEqual(vm.read("Record", record), {**want, "revoked": 1})
        self.assertFalse(vm.send(revoke(record, alice)).ok)
        self.assertFalse(vm.send(publish(record, alice)).ok)         # bring it back

        self.assertTrue(vm.send(*rr.prepare(app, DIGEST, second, bob)).ok)  # anyone may publish the same digest
        self.assertEqual(vm.read("Record", second)["publisher"], bob)


class ClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = rr.app_at(PROGRAM)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        zero = "0" * 40
        receipt = {
            "schema": rr.build_receipt.SCHEMA, "source": {"commit": zero, "tree": zero, "tracked_changes": False},
            "github_run": None, "host": "test", "tools": dict.fromkeys(rr.build_receipt.TOOLS), "inputs": [],
            "programs": [{"path": "a.so", "size": 1, "sha256": "0" * 64, "trimmed_sha256": "0" * 64}], "checks": [],
            "limitations": rr.build_receipt.LIMITATIONS, "authorization": False}
        self.path = Path(temp.name) / "receipt.json"
        self.path.write_bytes(rr.build_receipt.encode(receipt))
        self.digest = rr.build_receipt.load(self.path)[1]

    def item(self, publisher=ALICE, revoked=0, digest=None, owner=PROGRAM):
        tag = bytes(next(a for a in self.app.idl["accounts"] if a["name"] == "Record")["discriminator"])
        data = tag + sdk.address_bytes(publisher) + bytes.fromhex(digest or self.digest) + revoked.to_bytes(8, "little")
        return {"pubkey": RECORD, "account": {"owner": owner, "data": [base64.b64encode(data).decode(), "base64"]}}

    def run_find(self, items, *extra, genesis=rr.DEVNET_GENESIS):
        calls = []

        def call(method, params):
            calls.append((method, params))
            return genesis if method == "getGenesisHash" else items
        with contextlib.redirect_stdout(io.StringIO()):
            code = rr.main(["find", str(self.path), "--program", PROGRAM, *extra], call)
        return code, calls

    def test_find(self):
        code, calls = self.run_find([self.item()], "--publisher", ALICE)
        self.assertEqual(code, 0)
        self.assertEqual(calls[1][1][1]["filters"], [
            {"dataSize": 80}, {"memcmp": {"offset": 40, "bytes": rr.digest_key(self.digest)}},
            {"memcmp": {"offset": 8, "bytes": ALICE}}])
        self.assertEqual(self.run_find([])[0], 1)
        self.assertEqual(self.run_find([self.item(revoked=1)])[0], 1)
        # A trusted publisher's revocation wins. A stranger's does not.
        self.assertEqual(self.run_find([self.item(), self.item(revoked=1)], "--publisher", ALICE)[0], 1)
        self.assertEqual(self.run_find([self.item(), self.item(BOB, revoked=1)])[0], 0)

    def test_find_refuses_wrong_answers(self):
        for items in ([self.item(BOB)], [self.item(digest=OTHER)], [self.item(owner=BOB)]):
            with self.subTest(items), self.assertRaises(ValueError):
                self.run_find(items, "--publisher", ALICE)
        with self.assertRaises(ValueError):
            self.run_find([], genesis="5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d")  # mainnet
        with self.assertRaises(ValueError):
            rr.rpc("sendTransaction", [])

    def test_prepare_prints_unsigned_instructions(self):
        def no_network(*_):
            raise AssertionError("prepare is offline")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rr.main(["prepare", str(self.path), "--program", PROGRAM, "--record", RECORD,
                                      "--publisher", ALICE], no_network), 0)
        plan = json.loads(out.getvalue())
        self.assertEqual((plan["digest"], plan["signers"]), (self.digest, [ALICE, RECORD]))
        create, publish = plan["instructions"]
        self.assertEqual((create["program_id"], publish["program_id"]), (sdk.SYSTEM_PROGRAM, PROGRAM))
        self.assertEqual(publish["data"][16:], self.digest)
        signers = {a["address"] for i in plan["instructions"] for a in i["accounts"] if a["signer"]}
        self.assertEqual(signers, {ALICE, RECORD})


if __name__ == "__main__":
    unittest.main()
