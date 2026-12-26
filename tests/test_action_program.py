"""The action's program and deploy modes: what they refuse, and one real round trip on a local validator."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import action_program as ap  # noqa: E402
from compiler.program_sbpf import compile_program  # noqa: E402

try:
    import z3  # noqa: F401
except ImportError:
    z3 = None

SOURCE = """program tiny;
account Count { value: u64, always value >= old(value); }
instruction open(count: new Count, payer: signer) { ensure count.value == 0; }
instruction add(count: mut Count, by: u64) {
    count.value = count.value + by;
    ensure count.value == old(count.value) + by;
}
"""
KEY = json.dumps(list(range(64)))
SECRET = "TOPSECRET"


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.repo = self.temp / "repo"
        self.repo.mkdir()
        (self.repo / "tiny.crust").write_text(SOURCE)
        for args in (("init", "-q"), ("add", "."), ("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                                    "-c", "commit.gpgsign=false", "commit", "-qm", "one")):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def action(self, mode, event="workflow_dispatch", **inputs):
        out = self.temp / "output"
        out.write_text("")
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("CRUST_ACTION_")},
               "GITHUB_WORKSPACE": str(self.repo), "RUNNER_TEMP": str(self.temp), "GITHUB_OUTPUT": str(out),
               "GITHUB_EVENT_NAME": event, "CRUST_ACTION_MODE": mode,
               **{f"CRUST_ACTION_{k.upper()}": v for k, v in inputs.items()}}
        done = subprocess.run([sys.executable, str(ROOT / "scripts/action_check.py")], env=env, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr, dict(line.split("=", 1) for line in out.read_text().splitlines())

    def built(self, network="both", **change):
        """A compiled program with a receipt that says it is proved."""
        build = compile_program(SOURCE, network)
        folder = self.repo / "target/deploy"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "tiny.so").write_bytes(build.elf)
        proof = {"schema": "crust/program-proof/v1", "status": "proved", "program": "tiny", "network": network,
                 "elf_sha256": ap.hashlib.sha256(build.elf).hexdigest(), "rules": [{"status": "proved"}], **change}
        (folder / "tiny.proof.json").write_text(json.dumps(proof))
        return build.elf, proof["elf_sha256"]


class Refusals(Case):
    """Every one of these must stop before the Solana tools are fetched or a network is asked."""

    def deploy(self, says, event="workflow_dispatch", **inputs):
        inputs = {"cluster": "devnet", "artifact": "target/deploy/tiny.so", "deployer_keypair": KEY, "program_keypair": KEY,
                  **inputs}
        code, text, out = self.action("deploy", event, **inputs)
        self.assertEqual((code, out), (2, {}), text)
        self.assertRegex(text, says)
        self.assertNotIn(KEY, text)
        self.assertNotIn(SECRET, text)
        self.assertFalse((self.temp / "crust-solana").exists())

    def test_deploy(self):
        _, sha = self.built()
        self.deploy("does not deploy to mainnet", cluster="mainnet-beta", expected_sha256=sha)
        for event in ("pull_request", "pull_request_target", "issue_comment", "workflow_run", "schedule", ""):
            self.deploy("event is refused", event, expected_sha256=sha)
        self.deploy("deployer-keypair is not set", deployer_keypair="", expected_sha256=sha)
        self.deploy("Without one, every run would pay", program_keypair="", expected_sha256=sha)
        self.deploy("Without one, every run would pay", program_id="1" * 32, expected_sha256=sha)
        self.deploy("must use https", rpc_url=f"http://rpc.example/?api-key={SECRET}", expected_sha256=sha)
        self.deploy("needs expected-sha256")
        self.deploy("not the expected", expected_sha256="0" * 64)
        self.deploy("Keypair must be", deployer_keypair=json.dumps([1, 2, 3]), expected_sha256=sha)
        self.deploy("leave out deployer-keypair", cluster="localnet")
        self.deploy("cluster must be one of", cluster="testnet")

    def test_only_a_matching_proof_is_accepted(self):
        for change, says in (({"status": "broken"}, "does not say proved"), ({"schema": "x"}, "does not say proved"),
                             ({"rules": []}, "not proved"), ({"rules": [{"status": "unknown"}]}, "not proved"),
                             ({"elf_sha256": "0" * 64}, "for another program")):
            _, sha = self.built(**change)
            self.deploy(says, expected_sha256=ap.hashlib.sha256((self.repo / "target/deploy/tiny.so").read_bytes()).hexdigest())
        _, sha = self.built("mainnet")
        self.deploy("built for mainnet and cannot run on devnet", expected_sha256=sha)
        _, sha = self.built("devnet")
        self.deploy("cannot run on edgenet", cluster="edgenet", expected_sha256=sha)
        (self.repo / "target/deploy/tiny.proof.json").unlink()
        self.deploy("proof receipt next to the artifact", expected_sha256=sha)

    def test_inputs_for_another_mode(self):
        for mode, inputs, says in (("receipt", {"deployer_keypair": KEY}, "only used in deploy mode"),
                                   ("program", {"rpc_url": SECRET}, "only used in deploy mode"),
                                   ("program", {"cluster": "devnet"}, "cluster is only used in deploy"),
                                   ("check", {"out_dir": "x"}, "out-dir is only used in program")):
            code, text, _ = self.action(mode, spec="tiny.crust", **inputs)
            self.assertEqual(code, 2)
            self.assertRegex(text, says)
            self.assertNotIn(SECRET, text)

    def test_program(self):
        (self.repo / "same.crust").write_text(SOURCE)
        (self.repo / "bad.crust").write_text("program bad;\ninstruction x() { require nope; }\n")
        for inputs, says in (({}, "needs spec"), ({"spec": "tiny.crust\nsame.crust"}, "both named tiny"),
                             ({"spec": "bad.crust"}, r"bad\.crust"), ({"spec": "../x.crust"}, "inside the workspace"),
                             ({"spec": "tiny.crust", "network": "testnet"}, "network must be"),
                             ({"spec": "tiny.crust", "optimize": "yes"}, "true or false"),
                             ({"spec": "tiny.crust", "out_dir": "../out"}, "inside the workspace"),
                             ({"spec": "tiny.crust", "out_dir": "."}, "inside the workspace")):
            with self.subTest(inputs):
                code, text, _ = self.action("program", **inputs)
                self.assertEqual(code, 2, text)
                self.assertRegex(text, says)

    def test_secrets_do_not_reach_commands(self):
        import action_check
        env = {"CRUST_ACTION_MODE": "deploy", **{f"CRUST_ACTION_{n}": SECRET for n in action_check.SECRETS}}
        with mock.patch.dict(os.environ, env), mock.patch.object(ap, "deploy", return_value=0) as deploy:
            action_check.main()
            self.assertNotIn(SECRET, str(dict(os.environ)))
        self.assertEqual(set(deploy.call_args[0][1].values()), {SECRET})

    def test_a_timeout_does_not_print_the_rpc_url(self):
        late = subprocess.TimeoutExpired(["solana", f"https://rpc.example/?api-key={SECRET}"], 1)
        with mock.patch.object(ap.ops.subprocess, "run", side_effect=late), self.assertRaises(RuntimeError) as caught:
            ap.ops._run_cli(["solana"], 1)
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_wrong_network(self):
        _, sha = self.built()
        env = {"GITHUB_WORKSPACE": str(self.repo), "RUNNER_TEMP": str(self.temp), "GITHUB_EVENT_NAME": "push",
               "CRUST_ACTION_CLUSTER": "devnet", "CRUST_ACTION_ARTIFACT": "target/deploy/tiny.so", "CRUST_ACTION_EXPECTED_SHA256": sha}
        import action_check
        with mock.patch.object(ap, "_tools"), mock.patch.object(ap, "send") as send, \
                mock.patch.object(ap.ops, "rpc_call", return_value=ap.ops.GENESIS["mainnet-beta"]), \
                self.assertRaisesRegex(ValueError, "another network"):
            ap.deploy(env, {"DEPLOYER_KEYPAIR": KEY, "PROGRAM_KEYPAIR": KEY}, action_check._workspace_file)
        send.assert_not_called()

    def test_changed_bytes_on_the_network(self):
        self.assertTrue(ap._same(b"abc\0\0", b"abc"))
        for onchain in (b"ab", b"abd", b"abc\0x", b"", b"xabc"):
            self.assertFalse(ap._same(onchain, b"abc"))


@unittest.skipUnless(z3, "needs z3-solver")
class Build(Case):
    def test_build(self):
        code, text, out = self.action("program", spec="tiny.crust")
        self.assertEqual((code, out.get("fidelity"), out.get("program")), (0, "program-proved", "target/deploy/tiny.so"), text)
        folder = self.repo / "target/deploy"
        self.assertEqual(ap.hashlib.sha256((folder / "tiny.so").read_bytes()).hexdigest(), out["sha256"])
        self.assertTrue((folder / "clients/tiny/ts/client.ts").is_file())
        receipt = json.loads(Path(out["receipt"]).read_text())
        self.assertEqual([p["sha256"] for p in receipt["programs"]], [out["sha256"]])
        self.assertEqual([p["path"] for p in receipt["inputs"]], ["tiny.crust"])

    def test_a_broken_rule_leaves_no_program(self):
        self.built()
        (self.repo / "tiny.crust").write_text(SOURCE.replace("+ by;\n    ensure", "+ 1;\n    ensure"))
        code, text, out = self.action("program", spec="tiny.crust")
        self.assertEqual((code, out["fidelity"], out["program"]), (1, "program-not-proved", ""), text)
        self.assertFalse((self.repo / "target/deploy/tiny.so").exists())


BIN = os.environ.get("CRUST_SOLANA_BIN")


@unittest.skipUnless(BIN, "set CRUST_SOLANA_BIN to a folder with the Agave tools (scripts/fetch_solana.py)")
class Local(Case):
    def test_rehearsal(self):
        self.built()
        code, text, out = self.action("deploy", "pull_request", cluster="localnet", artifact="target/deploy/tiny.so")
        self.assertEqual((code, out.get("fidelity"), out.get("program-id")), (0, "rehearsed-and-read-back", ""), text)

    def test_deploy_repeat_and_upgrade(self):
        elf, _ = self.built()
        bigger = compile_program(SOURCE + "instruction reset(count: mut Count, by: u64) { require by > 5; require by < 9; }\n").elf
        self.assertGreater(len(bigger), len(elf))
        with mock.patch.dict(os.environ, {"PATH": f"{BIN}{os.pathsep}{os.environ['PATH']}"}), ap.LocalValidator(Path(BIN)) as net:
            payer, key = net.key("payer.json", 100), net.key("program.json")
            address = ap._pubkey(key)
            with self.assertRaisesRegex(ValueError, "first deployment needs program-keypair"):
                ap.send(elf, "localnet", net.url, payer, program_id=address)
            with self.assertRaisesRegex(ValueError, "not a program"):
                ap.send(elf, "localnet", net.url, payer, program_id=ap._pubkey(payer))
            first = ap.send(elf, "localnet", net.url, payer, program_key=key)
            again = ap.send(elf, "localnet", net.url, payer, program_key=key)
            # A larger program cannot be upgraded in the block that deployed it. Real upgrades are never that close.
            slot = lambda: ap.ops.rpc_call("devnet", "getSlot", rpc_url_override=net.url)
            start = slot()
            while slot() < start + 5:
                ap.time.sleep(0.2)
            second = ap.send(bigger, "localnet", net.url, payer, program_id=address)
            self.assertEqual([r["status"] for r in (first, again, second)], ["deployed", "unchanged", "upgraded"])
            self.assertEqual({r["program_id"] for r in (first, again, second)}, {address})
            self.assertIsNone(again["signature"])
            with self.assertRaisesRegex(RuntimeError, "deploy failed"):  # someone else's key has no authority
                ap.send(elf, "localnet", net.url, net.key("other.json", 100), program_id=address)


class Files(unittest.TestCase):
    def test_release_notes_credit_every_accepted_bounty(self):
        import release_notes
        text = release_notes.notes("v.3.0")
        for slot in json.loads((ROOT / "bounties/ledger.json").read_text(encoding="utf-8"))["slots"]:
            if slot["status"] in ("accepted", "paid", "open"):
                self.assertIn(f"[{slot['slot_id']}](https://github.com/", text)
            if slot["status"] in ("accepted", "paid"):
                self.assertIn(f"[@{slot['contributor']}]", text)

    def test_the_action_passes_every_input_and_output(self):
        text = (ROOT / "action.yml").read_text(encoding="utf-8")
        inputs, outputs = text.split("\ninputs:\n")[1].split("\noutputs:\n")
        names = re.findall(r"^  ([a-z0-9-]+):$", inputs, re.M)
        self.assertEqual(sorted(names), sorted(re.findall(r"\$\{\{ inputs\.([a-z0-9-]+) \}\}", text)))
        for name in names:
            self.assertIn(f"CRUST_ACTION_{name.upper().replace('-', '_')}: ${{{{ inputs.{name} }}}}", text)
        for name in re.findall(r"^  ([a-z0-9-]+):$", outputs.split("\nruns:\n")[0], re.M):
            self.assertIn(f"${{{{ steps.run.outputs.{name} }}}}", text)

    def test_only_the_deploy_job_sees_a_secret(self):
        for path in (".github/workflows/crust-program.yml", "examples/github-action/crust-program.yml"):
            text = (ROOT / path).read_text(encoding="utf-8")
            before, deploy = text.split("\n  deploy:\n")
            self.assertNotIn("secrets.", before)
            self.assertIn("github.event_name == 'workflow_dispatch'", deploy)
            self.assertIn("environment: solana-${{ inputs.cluster }}", deploy)
            self.assertIn("expected-sha256: ${{ needs.build.outputs.sha256 }}", deploy)
            self.assertNotIn("mainnet", re.search(r"cluster:.*?\n\n", before, re.S).group(0))
            self.assertRegex(before, r"\npermissions: \{\}\n")


if __name__ == "__main__":
    unittest.main()
