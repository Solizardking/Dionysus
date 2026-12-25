"""The launchpad: the mainnet curve's results, its attacks, its page, and the language features it needed."""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import unittest
from importlib.util import find_spec
from pathlib import Path

from compiler.errors import CompileError
from compiler.program import ERR_ACCOUNT, FIRST_REQUIRE, TOKEN_PROGRAM_BYTES, address_bytes, idl, parse_program
from compiler.program_sbpf import Build, compile_program

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "examples/launchpad"
SOURCE = (HERE / "launchpad.crust").read_text(encoding="utf-8")
OTHER = "Ce7VhHqg6URfPTLqQHafQuZ2GVjE7mbys2Tq2H8kHvxn"
SOL, SUPPLY, MIGRATION, VS, VT = 10**9, 10**15, 6 * 10**9, 30 * 10**9, 73 * 10**12
HAS_Z3, HAS_VM = bool(find_spec("z3")), bool(find_spec("solders"))
FEATURES = (f'program t; account Note from "{OTHER}" tagged "notetag1" {{ who: key, n: u64 }}'
            " account Cell { a: u64, k: key }"
            " instruction go(cell: mut Cell, note: Note, coin: fixed mint, by: signer) {"
            " require note.who == by; require coin.supply > note.n && coin.decimals == 6;"
            " cell.a = coin.supply - note.n; cell.k = coin.address;"
            " ensure cell.a + note.n == coin.supply; ensure cell.k == coin.address; }")


def receipt(name):
    return json.loads((HERE / f"results/{name}.json").read_text(encoding="utf-8"))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


# The pq-verifier network feature -> the GENESIS key in crustcli/solana_ops.py.
PQ_NETWORKS = {"edgenet": "edgenet", "devnet": "devnet", "mainnet": "mainnet-beta"}


def pq_verifier_network_state():
    """(rust genesis by feature, Cargo features, build receipts, checked-in EdgeNet hash)."""
    verifier = HERE / "pq-verifier"
    rust = dict(re.findall(r'#\[cfg\(feature = "(\w+)"\)\]\s*pub const GENESIS: Address = '
                           r'Address::from_str_const\("([1-9A-HJ-NP-Za-km-z]+)"\)',
                           (verifier / "src/lib.rs").read_text(encoding="utf-8")))
    cargo = (verifier / "Cargo.toml").read_text(encoding="utf-8")
    section = re.split(r"(?m)^\[", cargo.split("[features]", 1)[1], maxsplit=1)[0]
    features = set(re.findall(r"(?m)^(\w[\w-]*) =", section))
    if not re.search(r'(?m)^default = \["edgenet"\]$', section):
        features.discard("edgenet")  # a plain build must stay the EdgeNet build
    receipts = {n: json.loads((verifier / f"receipts/{n}.json").read_text(encoding="utf-8"))
                for n in PQ_NETWORKS}
    return rust, features, receipts, (verifier / "program.so.sha256").read_text().split()[0]


def pq_verifier_network_errors(rust, features, receipts, edgenet_hash):
    """Every way the verifier source, build config, and receipts can disagree on a network."""
    from crustcli.solana_ops import GENESIS
    errors = []
    if set(rust) != set(PQ_NETWORKS):
        errors.append(f"verifier GENESIS features {sorted(rust)} != {sorted(PQ_NETWORKS)}")
    if not set(PQ_NETWORKS) <= features:
        errors.append(f"Cargo features {sorted(features)} miss a network")
    if set(receipts) != set(PQ_NETWORKS):
        errors.append(f"receipts {sorted(receipts)} != {sorted(PQ_NETWORKS)}")
    hashes = {}
    for network, key in PQ_NETWORKS.items():
        if rust.get(network) != GENESIS[key]:
            errors.append(f"{network}: verifier genesis {rust.get(network)} != GENESIS[{key!r}] {GENESIS[key]}")
        receipt = receipts.get(network) or {}
        if receipt.get("network") != network:
            errors.append(f"{network}: receipt is labelled {receipt.get('network')!r}")
        if receipt.get("genesis") != GENESIS[key]:
            errors.append(f"{network}: receipt genesis {receipt.get('genesis')} != GENESIS[{key!r}] {GENESIS[key]}")
        if not re.fullmatch(r"[0-9a-f]{64}", receipt.get("sha256") or ""):
            errors.append(f"{network}: receipt sha256 {receipt.get('sha256')!r} is not a SHA-256")
        hashes.setdefault(receipt.get("sha256"), []).append(network)
        command = receipt.get("build_command") or ""
        if network == "edgenet":
            if "--features" in command:
                errors.append("edgenet: receipt command selects a feature, but edgenet is the default")
        elif f"--no-default-features --features {network}" not in command:
            errors.append(f"{network}: receipt command does not select only the {network} feature")
    for digest, networks in hashes.items():
        if len(networks) > 1:
            errors.append(f"networks {networks} share build hash {digest}")
    if (receipts.get("edgenet") or {}).get("sha256") != edgenet_hash:
        errors.append("edgenet: receipt hash != program.so.sha256, the EdgeNet build changed")
    return errors


class FeatureTest(unittest.TestCase):
    def refuse(self, source, message):
        with self.assertRaises(CompileError) as caught:
            compile_program(source)
        self.assertIn(message, caught.exception.message)

    def test_mistakes_are_refused(self):
        self.refuse(FEATURES.replace(OTHER, "not-an-address"), "address in quotes")
        self.refuse(FEATURES.replace("notetag1", "short"), "8 ASCII letters")
        self.refuse(FEATURES.replace("n: u64 }", "n: u64, always n > 0; }"), "another program writes this one")
        self.refuse(FEATURES.replace("note: Note", "note: mut Note"), "can only read it")
        self.refuse(FEATURES.replace("note: Note", "note: new Note"), "can only read it")
        self.refuse(FEATURES.replace("by: signer", "by: signer, t: tokens of note"), "can hold tokens")
        self.refuse(FEATURES.replace("by: signer", "by: signer, t: tokens of coin"), "can hold tokens")
        self.refuse(FEATURES.replace("cell.k = coin.address;", "coin.supply = 1;"), "cannot be changed")

    def test_addresses(self):
        self.assertEqual(address_bytes("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"), TOKEN_PROGRAM_BYTES)
        self.assertEqual(address_bytes("1" * 32), bytes(32))
        for bad in ("", "1" * 33, "0" * 40, "z" * 44, OTHER + "1"):
            self.assertIsNone(address_bytes(bad), bad)

    def test_other_programs_can_still_use_the_new_words_as_names(self):
        compile_program("program t; account A { mint: key, fixed: u64 } instruction go(from: mut A, tagged: u64) { from.fixed = tagged; }")

    @unittest.skipUnless(HAS_Z3, "needs z3-solver")
    def test_the_features_are_proved_and_wrong_code_is_not(self):
        from verify.exact import Unproved
        from verify.program import prove_bytes, prove_program
        self.assertEqual(prove_program(FEATURES)["status"], "proved")
        build, broken = compile_program(FEATURES), 0
        flip = {0x55: 0x15, 0x5d: 0x1d}
        for at in range(120, len(build.elf), 8):  # drop every check in turn, one at a time
            op, regs, off, imm = struct.unpack_from("<BBhi", build.elf, at)
            if op in flip:
                elf = bytearray(build.elf)
                struct.pack_into("<BBhi", elf, at, flip[op], regs, off, imm)
                with self.assertRaises(Unproved, msg=at):
                    prove_bytes(Build(bytes(elf), build.program, None))
                broken += 1
        self.assertGreater(broken, 30)

    @unittest.skipUnless(HAS_Z3, "needs z3-solver")
    def test_shared_proving_gives_the_same_receipt(self):
        from verify.program import prove_program
        rows = [prove_program(FEATURES, jobs=n) for n in (1, 2)]
        for row in rows:
            row.pop("seconds")
        self.assertEqual(*rows)

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_a_real_vm_accepts_only_a_fixed_mint_and_the_named_program(self):
        from native.launchpad_replay import Vm, pack, seed
        build = compile_program(FEATURES)
        vm, types = Vm({"p": build.elf}), build.program.accounts
        me, note = bytes(vm.payer.pubkey()), struct.pack("<Q", types["Note"].tag)

        def mint(supply=5000, authority=0, decimals=6, ready=1, freeze=0):
            return struct.pack("<I32sQBBI32s", authority, b"a" * 32, supply, decimals, ready, freeze, b"f" * 32)

        def go(coin=None, note_owner=address_bytes(OTHER), tag=note, coin_owner=TOKEN_PROGRAM_BYTES, who=me, n=7):
            vm.put(seed("cell"), pack(types["Cell"]), seed("p"), 10**9)
            vm.put(seed("note"), tag + who + struct.pack("<Q", n), note_owner, 10**9)
            vm.put(seed("coin"), coin or mint(), coin_owner, 10**9)
            code, _ = vm.send([vm.ix(seed("p"), struct.pack("<Q", build.program.instructions[0].tag), (seed("cell"), False, True),
                                     (seed("note"), False, False), (seed("coin"), False, False), (me, True, False))])
            return code, struct.unpack_from("<Q", vm.get(seed("cell"))[0], 8)[0]
        self.assertEqual(go(), (0, 4993))
        big = (1 << 63) + (1 << 31) + 12345  # the supply sits across two words
        self.assertEqual(go(mint(big)), (0, big - 7))
        for wrong in (mint(authority=1), mint(freeze=1), mint(ready=0)):
            self.assertEqual(go(wrong)[0], ERR_ACCOUNT)
        self.assertEqual(go(note_owner=seed("p"))[0], ERR_ACCOUNT)
        self.assertEqual(go(coin_owner=seed("p"))[0], ERR_ACCOUNT)
        self.assertEqual(go(tag=b"notetag2")[0], ERR_ACCOUNT)
        self.assertEqual(go(who=seed("x"))[0], FIRST_REQUIRE)
        self.assertEqual(go(mint(decimals=9))[0], FIRST_REQUIRE + 1)


class Launched:
    """A curve in LiteSVM with one buyer, for tests that need their own target, wallets or source."""

    def __init__(self, target=85 * SOL, protocol="protocol", source=SOURCE):
        from native.launchpad_walk import World, mint
        self.w = w = World(source=source)
        w.tags = {name: struct.pack("<Q", i.tag) for name, i in w.ins.items()}
        self.creator, self.buyer = w.wallet("creator", 500), w.wallet("alice", 500)
        self.protocol = bytes((self.creator if protocol == "creator" else w.wallet(protocol, 1)).pubkey())
        coin, held = mint(w, self.creator)
        pair, create = w.new("Curve")
        self.curve = bytes(pair.pubkey())
        w.must(w.send([w.transfer_from(w.payer, w.of(self.curve), 10**6)]))
        vault = w.tokens(coin, w.of(self.curve))
        self.code = w.send([create, w.call("launch", dict(curve=self.curve, creator=bytes(self.creator.pubkey()), coin=coin,
                                                          from_wallet=held, vault=vault), self.protocol, target)], [pair, self.creator])[0]
        if self.code == 0:
            pair, create = w.new("Position")
            self.position = bytes(pair.pubkey())
            w.must(w.send([create, w.call("open_position", dict(position=self.position, curve=self.curve),
                                          bytes(self.buyer.pubkey()))], [pair]))

    def state(self):
        return self.w.state("Curve", self.curve)

    def buy(self, paid):
        return self.w.send([self.w.transfer_from(self.buyer, self.curve, paid),
                            self.w.call("buy", dict(curve=self.curve, position=self.position, buyer=bytes(self.buyer.pubkey())), paid, 0)],
                           [self.buyer])[0]

    def fill(self, target):
        """Buy up to one lamport below the target, then the last lamport. Returns the last result."""
        left = target - 1
        self.w.must((self.buy(next(p for p in range(left * 100 // 99 - 2, left * 100 // 99 + 3) if p - p // 100 == left)), 0))
        return self.buy(1)

    def claim(self):
        return self.w.send([self.w.call("claim_fees", dict(curve=self.curve, fee_wallet=self.state()["fee_wallet"],
                                                           protocol=self.protocol))])[0]

    def claim_protocol(self, to=None):
        return self.w.send([self.w.call("claim_protocol_fees", dict(curve=self.curve, protocol=to or self.protocol))])[0]

    def signed(self, name, *values, **accounts):
        me = bytes(self.creator.pubkey())
        return self.w.send([self.w.call(name, dict(curve=self.curve, creator=me, **accounts), *values)], [self.creator])[0]

    def set_fee_wallet(self, to):
        return self.signed("set_fee_wallet", to)

    def lock(self):
        return self.signed("lock_fee_wallet", b"k" * 32)

    def set_fee_wallet_pq(self, to):
        from native.launchpad_replay import pack, seed
        w, epoch = self.w, self.state()["epoch"]
        w.put(seed("verdict"), pack(w.types["Verdict"], agent_key=b"k" * 32, subject=self.curve, value=to, kind=1, epoch=epoch),
              w.verifier_id, 10**9)
        return self.signed("set_fee_wallet_pq", epoch, verdict=seed("verdict"))


class LaunchpadTest(unittest.TestCase):
    def test_receipts_are_about_this_source_and_these_bytes(self):
        elf, source = sha(compile_program(SOURCE, optimize=True).elf), sha(SOURCE.encode())
        proof, replay, walk, edgenet = (receipt(n) for n in ("proof", "replay", "walk", "edgenet"))
        self.assertEqual((proof["status"], proof["bytes"]["status"]), ("proved", "proved"))
        self.assertEqual({r["status"] for r in proof["rules"]}, {"proved"})
        self.assertEqual({proof["source_sha256"], replay["source_sha256"], walk["source_sha256"]}, {source})
        self.assertEqual({proof["elf_sha256"], replay["programs"]["crust"]["elf_sha256"], walk["elf_sha256"]}, {elf})
        self.assertEqual(edgenet["elf_sha256"], sha(compile_program(SOURCE).elf))  # EdgeNet runs the ordinary build
        self.assertTrue(proof["optimize"])
        self.assertEqual(replay["bad_calls_refused"], dict.fromkeys(("crust", "rust", "rust_tuned"), 52))
        self.assertEqual(replay["left_to_solana"], dict.fromkeys(("crust", "rust", "rust_tuned"), []))
        self.assertEqual(walk["verifier_sha256"], (HERE / "pq-verifier/program.so.sha256").read_text().split()[0])
        rust = (HERE / "rust/program.so.sha256").read_text().split()[::2]
        self.assertEqual(rust, [replay["programs"][n]["elf_sha256"] for n in ("rust", "rust_tuned")])

    def test_the_frozen_round_has_the_right_checksums(self):
        """What `shasum -c` compares after the commands in CHALLENGE.md."""
        latest = receipt("round-3")
        self.assertEqual(latest["left_to_solana"], {"crust": [], "rust": []})
        listed = [line.split("  ") for line in (HERE / "results/round-3.sha256").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(listed, [[sha(SOURCE.encode()), "examples/launchpad/launchpad.crust"],
                                  [latest["programs"]["crust"]["elf_sha256"], "out/launchpad.so"],
                                  [latest["programs"]["rust"]["elf_sha256"], "entry.so"],
                                  [sha((HERE / "results/round-3.json").read_bytes()), "mine.json"]])
        text = (HERE / "CHALLENGE.md").read_text(encoding="utf-8")
        for wanted in (*(row[0] for row in listed[:3]), latest["programs"]["mainnet"]["elf_sha256"],
                       "--out-dir out\n", "--out entry.so\n", "--out mine.json ", "-c examples/launchpad/results/round-3.sha256\n"):
            self.assertTrue(wanted in text, wanted)

    def test_the_live_run_used_these_programs(self):
        live, walk, verdict = receipt("live"), receipt("walk"), parse_program(SOURCE).accounts["Verdict"]
        # The source gained the word "fast" after this run, which leaves the ordinary build as it was.
        self.assertEqual(live["source_sha256"], sha(SOURCE.replace("fast instruction", "instruction").encode()))
        self.assertEqual(live["programs"]["launchpad"]["elf_sha256"], sha(compile_program(SOURCE).elf))
        self.assertEqual(live["programs"]["verifier"]["elf_sha256"], walk["verifier_sha256"])
        self.assertEqual(address_bytes(live["programs"]["verifier"]["address"]), verdict.owner)
        # The same steps with the same answers, except the one that needs a planted account.
        local = [(s["step"], s["result"]) for s in walk["steps"] if "made by another program" not in s["step"]]
        self.assertEqual([(s["step"], s["result"]) for s in live["steps"]], local)
        self.assertEqual(len({s["signature"] for s in live["steps"]}), len(local))

    def test_the_rust_comparison_uses_the_same_tags(self):
        program = parse_program(SOURCE)
        tags = {i.name: i.tag for i in program.instructions} | {n: a.tag for n, a in program.accounts.items()}
        for path in (HERE / "rust/src/tags").glob("*.bin"):
            self.assertEqual(path.read_bytes(), tags[path.stem].to_bytes(8, "little"), path.stem)

    def test_the_two_programs_agree_on_the_verdict_and_the_network(self):
        from crustcli.solana_ops import EDGENET_GENESIS
        rust, verdict = (HERE / "pq-verifier/src/lib.rs").read_text(), parse_program(SOURCE).accounts["Verdict"]
        self.assertIn(f'from_str_const("{EDGENET_GENESIS}")', rust)
        self.assertIn(f'VERDICT_TAG: &[u8; 8] = b"{verdict.tag.to_bytes(8, "little").decode()}"', rust)
        self.assertEqual(verdict.size, 120)
        self.assertEqual([n for n, _ in verdict.fields], ["agent_key", "subject", "value", "kind", "epoch"])

    def test_the_idl_covers_every_instruction(self):
        self.assertEqual(len(idl(parse_program(SOURCE))["instructions"]), 17)

    def test_the_verifier_builds_for_each_network_with_that_networks_genesis(self):
        self.assertEqual(pq_verifier_network_errors(*pq_verifier_network_state()), [])

    def test_a_mismatched_genesis_or_receipt_is_refused(self):
        # Negative controls: each mutation of the real state must be caught, so
        # the consistency check above cannot pass on a wrong-network build.
        import copy
        rust, features, receipts, edgenet_hash = pq_verifier_network_state()

        swapped = dict(rust, devnet=rust["edgenet"], edgenet=rust["devnet"])
        self.assertTrue(pq_verifier_network_errors(swapped, features, receipts, edgenet_hash))

        wrong_label = copy.deepcopy(receipts)
        wrong_label["devnet"]["network"] = "edgenet"
        self.assertTrue(pq_verifier_network_errors(rust, features, wrong_label, edgenet_hash))

        wrong_genesis = copy.deepcopy(receipts)
        wrong_genesis["mainnet"]["genesis"] = receipts["devnet"]["genesis"]
        self.assertTrue(pq_verifier_network_errors(rust, features, wrong_genesis, edgenet_hash))

        stale = copy.deepcopy(receipts)
        stale["edgenet"]["sha256"] = receipts["devnet"]["sha256"]
        self.assertTrue(pq_verifier_network_errors(rust, features, stale, edgenet_hash))

        same_hash = copy.deepcopy(receipts)
        same_hash["mainnet"]["sha256"] = receipts["devnet"]["sha256"]
        self.assertTrue(pq_verifier_network_errors(rust, features, same_hash, edgenet_hash))

        wrong_command = copy.deepcopy(receipts)
        wrong_command["devnet"]["build_command"] = receipts["mainnet"]["build_command"]
        self.assertTrue(pq_verifier_network_errors(rust, features, wrong_command, edgenet_hash))

        self.assertTrue(pq_verifier_network_errors(rust, features - {"devnet"}, receipts, edgenet_hash))
        missing = {n: r for n, r in receipts.items() if n != "mainnet"}
        self.assertTrue(pq_verifier_network_errors(rust, features, missing, edgenet_hash))

    def test_the_same_refusal_counts_can_hide_different_errors(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from native import launchpad_replay as R

        def refused(vm, side, s, op, amount, minimum):
            state = {**s, "full": 0, "cash": s["sol"] + s["creator_fees"] + s["protocol_fees"]}
            return False, 329, state, 0, next(side.errors)

        # Swap two errors while leaving acceptance, state, CU and even the error histogram alone.
        sides = [SimpleNamespace(name=name, errors=iter(errors)) for name, errors in (
            ("mainnet", [1, 1]), ("crust", [6015, 6016]), ("round_3", [6016, 6015]))]
        with patch.object(R, "attempt", refused), self.assertRaisesRegex(R.Failed, "case 0 .*6016.*6015"):
            R.compare(sides, None, 2, profile={})

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_both_buy_passes_need_the_same_program_errors(self):
        from native import launchpad_replay as R
        build = compile_program(SOURCE, optimize=True)
        vm = R.Vm({"crust": build.elf})
        codes = {}
        self.assertEqual(R.refusals(vm, R.Crust(vm, build.program), codes=codes), (52, []))
        self.assertEqual(len(codes), 71)
        paying = next(name for name in codes if name.endswith("(paying)"))
        R.check_codes(codes, codes.copy())
        for code in (codes[paying] + 1, "InstructionError", None, 0):
            with self.subTest(code=code), self.assertRaisesRegex(R.Failed, "paying"):
                R.check_codes(codes, {**codes, paying: code})
        with self.assertRaises(R.Failed):
            R.check_codes(codes, {k: v for k, v in codes.items() if k != paying})

    def test_round_3_needs_the_published_compiler_output(self):
        from native import launchpad_replay as R
        with self.assertRaisesRegex(R.Failed, "Round 3 ELF"):
            R.run(cases=20000, round_3=HERE / "results/round-3.json")

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_it_trades_like_the_mainnet_program(self):
        from native.launchpad_replay import run
        got = run(cases=1500)
        self.assertNotIn("round_3_check", got)
        self.assertEqual(got["parity"]["disagreements"], 0)
        for op in ("buy", "sell"):
            self.assertLess(got["compute_units"]["crust"][op]["median"], got["compute_units"]["mainnet"][op]["median"])

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_the_replay_notices_a_different_price(self):
        import native.launchpad_replay as R
        for old, new in (("muldiv(paid, virtual_tokens() + coins, virtual_sol() + sol + paid)",
                          "muldiv(paid, virtual_tokens() + coins, virtual_sol() + sol + paid) + 1"),
                         ("{ amount / 200 }", "{ amount / 199 }")):
            self.assertEqual(SOURCE.count(old), 1)
            build = compile_program(SOURCE.replace(old, new))
            vm = R.Vm({"mainnet": R.mainnet_elf(), "crust": build.elf})
            with self.assertRaises(R.Failed):
                R.compare([R.Mainnet(vm), R.Crust(vm, build.program)], vm, 300)

    @unittest.skipUnless(HAS_Z3 and HAS_VM, "needs z3-solver and solders")
    def test_the_map_of_a_buy_is_true_and_a_lost_check_is_noticed(self):
        """CHALLENGE.md says where the median buy spends its compute. When a check on that path is gone, the replay stops, or
        it reports that Solana refused the call instead of the program."""
        import native.launchpad_replay as R
        from verify.exact import Machine
        from verify.program import Bytes, Meaning, complete
        build = compile_program(SOURCE, optimize=True)
        types, ins = build.program.accounts, next(i for i in build.program.instructions if i.name == "buy")
        m, words = Meaning(build.program, ins, Bytes({})), complete(build.program, ins, {})
        curve, position, buyer = (m.at[n] for n in ("curve", "position", "buyer"))
        paid, at = 15000, lambda account, typ, name: account.data + types[typ].offset(name)
        for name, value in (("sol", 10**10), ("coins", 7 * 10**14), ("target", 85 * SOL)):
            words[at(curve, "Curve", name)] = value
        for k in range(0, 32, 8):
            words[at(position, "Position", "curve") + k] = words.get(curve.key() + k, 0)
            words[at(position, "Position", "owner") + k] = words.get(buyer.key() + k, 0)
        words |= {curve.at + 72: 10**10 + paid + types["Curve"].reserve, buyer.at: 0x101ff, m.ix + 16: paid}

        class Seen(list):
            def __getitem__(self, k):
                if not seen or seen[-1] != k:
                    seen.append(k)
                return list.__getitem__(self, k)
        machine, seen = Machine(build.elf, Bytes(words)), []
        code, machine.code = machine.code, Seen(machine.code)
        machine.run()
        self.assertEqual(machine.reg[0], 0)
        key = lambda start: set(range(start, start + 32, 8))
        parts = {"layout": {0, m.ix, m.ix + 8, *(a.at + k for a in (curve, position, buyer) for k in (0, 80))},
                 "ours": key(curve.owner()) | key(position.owner()) | key(m.ix + 8 + ins.size),
                 "type": {curve.data, position.data, at(curve, "Curve", "stage")},
                 "belongs": key(curve.key()) | key(buyer.key()) | key(at(position, "Position", "curve")) | key(at(position, "Position", "owner"))}
        spent, rows, part = dict.fromkeys([*parts, "numbers", "sums", "exit"], 0), {name: [] for name in parts}, None
        for k in seen:
            op, _, off, _ = code[k]
            if op == 0:  # the second half of a constant
                continue
            read, written = op in (0x61, 0x69, 0x71, 0x79), op in (0x7a, 0x7b)
            if read:
                part = next((name for name, words in parts.items() if off in words), None)
            spent["exit" if op == 0x95 else part or ("numbers" if read or written else "sums")] += 1
            if part and op & 7 == 5:
                rows[part].append(k)
        text = (HERE / "CHALLENGE.md").read_text(encoding="utf-8")
        table = text.split("| Part | Compute units |")[1].split("\n\n")[0]
        self.assertEqual([int(n) for n in re.findall(r"\| (\d+) \|", table)], list(spent.values()))
        self.assertEqual(sum(spent.values()), receipt("round-3")["compute_units"]["crust"]["buy"]["median"])

        start = build.elf.index(b"".join(struct.pack("<BBhi", *row) for row in code))
        def refusals(without):
            elf = bytearray(build.elf)
            for k in without:  # copy a register onto itself instead of comparing
                elf[start + 8 * k:start + 8 * k + 8] = struct.pack("<BBhi", 0xbf, 0x22, 0, 0)
            vm = R.Vm({"mainnet": R.mainnet_elf(), "crust": bytes(elf)})
            return R.refusals(vm, R.Crust(vm, build.program))
        self.assertEqual(refusals([]), (52, []))
        self.assertEqual(refusals(rows["ours"]), (52, [f"buy: a {a} that belongs to another program" for a in ("curve", "position")]))
        for part in ("type", "belongs"):
            with self.assertRaises(R.Failed, msg=part):
                refusals(rows[part])

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_a_token_from_mint_to_pool(self):
        from native.launchpad_walk import run
        path = os.environ.get("CRUST_LAUNCH_VERIFIER")
        got = run(Path(path).read_bytes() if path else None)
        want = receipt("walk")["steps"]
        steps = {(s["step"], s["result"]) for s in want}
        self.assertGreaterEqual(got["refused"], 19)
        self.assertLessEqual({(s["step"], s["result"]) for s in got["steps"]}, steps)
        if path:
            self.assertEqual(got["steps"], want)

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_a_target_the_curve_cannot_graduate_from_is_refused(self):
        limit = "target <= most_target()"
        for target, want in ((85 * SOL, 0), (95 * SOL, 0), (95 * SOL + 1, limit), (96 * SOL, limit), (2**64 - 1, limit)):
            with self.subTest(target=target):
                got = Launched(target=target)
                self.assertEqual(got.code, got.w.codes[got.w.tags["launch"], want] if want else 0)
        # At the limit, the last lamport still fills the curve.
        curve = Launched(target=95 * SOL)
        curve.fill(95 * SOL)
        self.assertEqual((curve.state()["sol"], curve.state()["stage"]), (95 * SOL, 1))
        # Without the limit, a 96 SOL curve launches and trades, then refuses the lamport that would fill it.
        line = "    require target <= most_target();\n"
        self.assertEqual(SOURCE.count(line), 1)
        stuck = Launched(target=96 * SOL, source=SOURCE.replace(line, ""))
        self.assertEqual(stuck.code, 0)
        self.assertEqual(stuck.fill(96 * SOL), stuck.w.codes[stuck.w.tags["buy"], "can_graduate(curve.sol, curve.coins)"])
        self.assertEqual((stuck.state()["sol"], stuck.state()["stage"]), (96 * SOL - 1, 0))

    def test_every_target_up_to_the_limit_leaves_enough_tokens(self):
        """The fewest tokens the price rule allows at each amount of SOL still fill the pool, in exact integers."""
        def enough(sol):
            coins = -(-VS * (VT + SUPPLY) // (VS + sol)) - VT
            return 0 < (sol - MIGRATION) * (VT + coins) // (VS + sol) <= coins
        most = int(re.search(r"fn most_target\(\) -> u64 \{ (\d+) \}", SOURCE).group(1))
        self.assertEqual(most, 95 * SOL)
        self.assertTrue(all(enough(sol) for sol in (61 * SOL // 10, 85 * SOL, most, 95_990_000_000)))
        self.assertFalse(enough(96 * SOL))

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_one_wallet_cannot_hold_both_fee_roles(self):
        same = Launched(protocol="creator")
        self.assertEqual(same.code, same.w.codes[same.w.tags["launch"], "creator != protocol"])
        curve = Launched()
        self.assertEqual(curve.set_fee_wallet(curve.protocol),
                         curve.w.codes[curve.w.tags["set_fee_wallet"], "new_wallet != curve.protocol"])
        curve.buy(SOL)
        self.assertEqual(curve.claim(), 0)
        # The post-quantum path has the same check. The verdict is planted, because the verifier is a separate build.
        self.assertEqual(curve.lock(), 0)
        self.assertEqual(curve.set_fee_wallet_pq(curve.protocol),
                         curve.w.codes[curve.w.tags["set_fee_wallet_pq"], "verdict.value != curve.protocol"])
        self.assertEqual(curve.set_fee_wallet_pq(bytes(curve.w.wallet("other", 1).pubkey())), 0)

    @unittest.skipUnless(HAS_VM, "needs solders")
    def test_the_protocol_fee_does_not_depend_on_the_creators_wallet(self):
        from native.launchpad_replay import seed
        for name in ("its own wallet", "the curve", "the system program", "an address with no SOL"):
            with self.subTest(fee_wallet=name):
                curve = Launched()
                wallet = {"the curve": curve.curve, "the system program": bytes(32), "an address with no SOL": seed("empty")}.get(name)
                if wallet is not None:
                    self.assertEqual(curve.set_fee_wallet(wallet), 0)
                curve.buy(10**7)
                self.assertEqual(curve.claim() == 0, wallet is None)
                if wallet is None:
                    curve.buy(10**7)
                before, cash = curve.w.get(curve.protocol)[1], curve.w.get(curve.curve)[1]
                self.assertEqual(curve.claim_protocol(), 0)
                self.assertEqual(curve.w.get(curve.protocol)[1] - before, 50_000)
                self.assertEqual(cash - curve.w.get(curve.curve)[1], 50_000)
                self.assertEqual((curve.state()["creator_fees"], curve.state()["protocol_fees"]), (50_000, 0))
                tag = curve.w.tags["claim_protocol_fees"]
                self.assertEqual(curve.claim_protocol(), curve.w.codes[tag, "due > 0"])
                self.assertEqual(curve.claim_protocol(bytes(curve.creator.pubkey())),
                                 curve.w.codes[tag, "protocol == curve.protocol"])

    @unittest.skipUnless(HAS_Z3, "needs z3-solver")
    def test_removing_a_check_breaks_a_rule(self):
        """The two holes the prover found while this was written, and a replayed post-quantum request."""
        from verify.program import prove_once, prove_rule, rules_of
        def broken(source, name, rule):
            build = compile_program(source)
            ins, _, _, check = next(r for r in rules_of(build.program) if r[0].name == name and rule in r[1])
            failure = prove_rule(build, ins, check)
            return bool(failure and failure[1])
        old = "    require amount <= total_supply() - curve.coins;\n"
        self.assertEqual(SOURCE.count(old), 1)
        self.assertTrue(broken(SOURCE.replace(old, ""), "sell", "always coins <= total_supply()"))
        head, tail = SOURCE.split("send paid from allowance to curve;\n")
        line, rest = tail.split("\n", 1)
        self.assertIn("require curve.available", line)
        self.assertTrue(broken(head + "send paid from allowance to curve;\n" + rest, "agent_buy", "always available >="))
        build = compile_program(SOURCE.replace("epoch == curve.epoch;\n    curve.fee_wallet", "epoch >= 0;\n    curve.fee_wallet"))
        ins = next(i for i in build.program.instructions if i.name == "set_fee_wallet_pq")
        self.assertEqual(prove_once(build, ins, ins.once[0])["status"], "broken")


class PageTest(unittest.TestCase):
    def test_every_number_matches_a_receipt(self):
        from scripts.launchpad_page import PAGE, check, receipts
        text = PAGE.read_text(encoding="utf-8")
        self.assertEqual(check(text, receipts()), [])
        self.assertTrue(check(text.replace(">117<", ">116<"), receipts()))
        self.assertNotIn("@", re.sub(r"https?://\S+", "", text.split("<main")[1].split("</main>")[0]))

    def test_the_competition_page_matches_its_receipts(self):
        from scripts.competition_page import PAGE, PROGRAMS, fill, numbers
        text, n = PAGE.read_text(encoding="utf-8"), numbers()
        self.assertEqual(text, fill(text), "run python3 scripts/competition_page.py")
        self.assertNotEqual(text.replace(">117<", ">116<"), fill(text.replace(">117<", ">116<")))
        for name in PROGRAMS:  # every program is on the scoreboard, and Crust holds every record
            for op in ("buy", "sell", "claim_fees", "total"):
                self.assertIn(f'data-cu="{name}.{op}"', text)
                self.assertTrue(name == "r3.crust" or n[f"r3.crust.{op}"] < n[f"{name}.{op}"], (name, op))
        table = (HERE / "CHALLENGE.md").read_text(encoding="utf-8").split("| Part | Compute units |")[1].split("\n\n")[0]
        parts = [int(k) for k in re.findall(r"\| (\d+) \|", table)]  # where a buy goes; the page adds the last three up
        shown = [*parts[:4], sum(parts[4:])]
        self.assertEqual([int(k) for k in re.findall(r'data-part="\w+">(\d+)<', text)], shown)
        self.assertEqual([(int(a), int(b)) for a, b in re.findall(r'style="flex:(\d+)">(\d+)<', text)], [(k, k) for k in shown])
        self.assertEqual(sum(shown), n["r3.crust.buy"])
        self.assertIn(f'style="left:{100 * 100 / sum(shown):.2f}%"', text)
        for key in ("r3.crust", "r2.entry"):  # the picture's text has the same numbers
            self.assertIn(f"{n[key + '.per_million']:,}", text.split('<figure class="poster">')[1].split("</figure>")[0])
        self.assertNotIn("@", re.sub(r"https?://\S+", "", text.split("<main")[1].split("</main>")[0]))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_practice_curve_uses_the_same_arithmetic(self):
        """Random trades through the page's JavaScript and a Python copy of the program's formulas."""
        script = """
import {start, buy, sell, units, show} from %s;
let s = start(), x = 12345n; const out = [];
for (let i = 0; i < 400; i++) {
  x = (x * 6364136223846793005n + 1442695040888963407n) %% 18446744073709551616n;
  const selling = i %% 3 === 2 && s.held > 0n, amount = selling ? x %% s.held + 1n : x %% 900000000n + 1n;
  const q = (selling ? sell : buy)(s, amount);
  out.push([selling, amount, q.out ?? -1n, q.fee ?? 0n].map(String));
  if (q.next) s = q.next;
}
if (units('1.25', 9) !== 1250000000n || units('1.2345678901', 9) !== null || units('-1', 9) !== null || units('', 9) !== null) throw 1;
if (show(1250000000n, 9, 6) !== '1.25' || show(1234000000n, 6, 2) !== '1,234') throw 2;
console.log(JSON.stringify(out));""" % json.dumps((ROOT / "site/launchpad.js").as_uri())
        done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        sol, coins, sells = 0, 10**15, 0
        for selling, amount, out, fee in json.loads(done.stdout):
            amount, out, fee = int(amount), int(out), int(fee)
            if selling == "true":
                gross = (30 * 10**9 + sol) * amount // (73 * 10**12 + coins + amount)
                want, cost = gross - gross // 100, gross // 100
                if want > 0:
                    sol, coins, sells = sol - gross, coins + amount, sells + 1
            else:
                net = amount - amount // 100
                want, cost = net * (73 * 10**12 + coins) // (30 * 10**9 + sol + net), amount // 100
                if want > 0:
                    sol, coins = sol + net, coins - want
            self.assertEqual((out, fee), (want, cost) if want > 0 else (-1, 0))
        self.assertGreater(sells, 50)


if __name__ == "__main__":
    unittest.main()
