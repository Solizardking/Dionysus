"""Programs people write themselves: language, compiler, proofs and broken rules."""
import json
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from compiler import interp
from compiler.errors import CompileError
from compiler.program import (ERR_ACCOUNT, ERR_ARITHMETIC, ERR_USED, FIRST_REQUIRE, MARK_RENT, SIGNS, SIZES, SYSTEM_SIZES,
                              TOKEN_PROGRAM_BYTES, TOKENS, WRITES, idl, parse_program)
from compiler.program_sbpf import FIND_PDA, Build, compile_program

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples/programs").glob("*.crust"))
FIXTURE = ROOT / "fixtures/programs/everything.crust"
SOL = ROOT / "fixtures/programs/sol.crust"
TOKEN_FIXTURE = ROOT / "fixtures/programs/tokens.crust"
TOKEN_ESCROW = (ROOT / "examples/programs/token_escrow.crust").read_text(encoding="utf-8")
LAUNCH = (ROOT / "examples/programs/launch_curve.crust").read_text(encoding="utf-8")
ESCROW = (ROOT / "examples/programs/escrow.crust").read_text(encoding="utf-8")
BUDGET = (ROOT / "examples/programs/agent_budget.crust").read_text(encoding="utf-8")
PAY_ONCE = (ROOT / "examples/programs/pay_once.crust").read_text(encoding="utf-8")
POOL = (ROOT / "examples/programs/swap_pool.crust").read_text(encoding="utf-8")
HAS_Z3 = bool(find_spec("z3"))
MAX = (1 << 64) - 1

if HAS_Z3:
    from verify.exact import Machine, Unproved
    from verify.program import Accept, Bytes, Meaning, complete, find_address, meaning, prove_bytes, prove_program, report


def tiny(body, params="cell: mut Cell, x: u64", extra="", rules=""):
    return (f"program t; account Cell {{ a: u64, k: key, {rules} }} {extra}\n"
            f"instruction go({params}) {{ {body} }}")


class LanguageTest(unittest.TestCase):
    def refuse(self, source, message):
        with self.assertRaises(CompileError) as caught:
            compile_program(source)
        self.assertIn(message, caught.exception.message)
        self.assertIsNotNone(caught.exception.line)

    def test_mistakes_are_refused_with_a_position(self):
        self.refuse(tiny("cell.b = 1;"), "unknown field cell.b")
        self.refuse(tiny("cell.a = 1;", "cell: Cell"), "declare the account as 'mut'")
        self.refuse(tiny("cell.address = cell.k;"), "cannot be changed")
        self.refuse(tiny("cell.a = cell.k;"), "must be u64, found key")
        self.refuse(tiny("require x;"), "must be bool")
        self.refuse(tiny("require old(cell.a) > 1;"), "only for 'ensure' and 'always'")
        self.refuse(tiny("ensure old(cell.a) == 0;", "cell: new Cell"), "existed before")
        self.refuse(tiny("if x > 1 { ensure x > 0; }"), "top level")
        self.refuse(tiny("ensure y > 0; let y = x;"), "unknown identifier")
        self.refuse(tiny("once y per cell;"), "must be a value sent")
        self.refuse(tiny("once k per cell;", "cell: mut Cell, k: key"), "a key cannot be counted; add 'mark k per cell from'")
        marked = lambda body, w="w: mut signer": tiny(body, f"cell: mut Cell, {w}, k: key")
        self.refuse(marked("mark k per cell from w;", "w: signer"), "declare it as 'mut signer'")
        self.refuse(marked("mark w per cell from w;"), "must be a value sent")
        self.refuse(marked("mark k per w from w;"), "must be an existing account")
        self.refuse(marked("mark k per cell from w; mark k per cell from w;"), "can mark one ID")
        self.refuse(marked("if cell.a > 1 { mark k per cell from w; }"), "top level")
        self.refuse(marked("send 1 from cell to w; mark k per cell from w;"), "before a program account sends")
        self.refuse(marked("mark k per cell from w;", "w: mut signer, k_mark: u64"), "needed for an account Crust adds")
        self.refuse(tiny("once x per cell;", "cell: Cell, x: u64"), "must be a 'mut' account")
        self.refuse(tiny("once x per cell;", "cell: new Cell, x: u64"), "must be a 'mut' account")
        self.refuse(tiny("if x > 1 { once x per cell; }"), "top level")
        self.refuse(tiny("once x;"), "per")
        self.refuse(tiny("let x = 1;"), "already used")
        self.refuse(tiny("let cell = 1;"), "already used")
        self.refuse(tiny("cell.a = f(x);", extra="fn f(x: u64) -> u64 { f(x) }"), "recursion")
        self.refuse(tiny("cell.a = ceildiv(x, 2, 3);"), "ceildiv")
        self.refuse(tiny("cell.a = 1;", "cell: mut Cel"), "unknown account type")
        self.refuse(tiny("x + 1;"), "expected a statement")
        self.refuse(tiny("cell.a = 1;", "cell: mut Cell, cell: u64"), "declared twice")
        tok = "who: signer, buyer: mut wallet, cell: mut Cell, a: mut tokens of who, b: mut tokens, c: tokens, x: u64"
        self.refuse(tiny("send x from b to a;", tok), "say whose tokens")
        self.refuse(tiny("send x from a to c;", tok), "'mut tokens'")
        self.refuse(tiny("send x from a to buyer;", tok), "'mut tokens'")
        self.refuse(tiny("send x from a to b;", tok.replace("of who", "of buyer")), "must sign")
        self.refuse(tiny("send x from a to b;", tok.replace("of who", "of c")), "can hold tokens")
        self.refuse(tiny("close a to b;", tok), "not supported yet")
        self.refuse(tiny("a.amount = 1;", tok), "to move tokens")
        self.refuse(tiny("close cell to buyer; send x from a to b;", tok), "before a program account")
        sol = "from: mut signer, cell: mut Cell, to: mut wallet, x: u64"
        self.refuse(tiny("cell.lamports = 1;"), "use 'send'")
        self.refuse(tiny("send x from to to cell;", sol), "cannot send SOL")
        self.refuse(tiny("send x from cell to cell;", sol), "two different accounts")
        self.refuse(tiny("send x from cell to who;", "who: signer, " + sol), "cannot receive SOL")
        self.refuse(tiny("send x from cell to to; send x from from to cell;", sol), "before a program account")
        self.refuse(tiny("close cell to to; cell.a = 1;", sol), "last")
        self.refuse(tiny("if x > 1 { close cell to to; }", sol), "last")
        self.refuse(tiny("close from to to;", sol), "close takes")
        self.refuse(tiny("require x > 0;", "w: wallet, x: u64"), "mut wallet")
        self.refuse("program t; account A { a: u64 }", "at least one instruction")
        self.refuse(tiny("cell.a = " + "1 + (" * 9 + "x" + ")" * 9 + ";"), "nested too deeply")

    def test_layout_and_idl_follow_anchor(self):
        program = parse_program(BUDGET)
        out = idl(program)
        # Anchor's published discriminator for an instruction called "initialize".
        anchor = idl(parse_program("program t; instruction initialize() { require true; }"))
        self.assertEqual(anchor["instructions"][0]["discriminator"], [175, 175, 109, 31, 13, 152, 155, 237])
        self.assertEqual(program.accounts["Budget"].size, 8 + 32 + 32 + 8 + 8)
        self.assertEqual([a["name"] for a in out["instructions"][0]["accounts"]], ["budget", "owner"])
        self.assertEqual(out["errors"][0], {"code": FIRST_REQUIRE, "name": f"Require{FIRST_REQUIRE}",
                                            "msg": "required: agent == budget.agent"})

    def test_builds_are_repeatable(self):
        for path in (*EXAMPLES, FIXTURE):
            source = path.read_text(encoding="utf-8")
            self.assertEqual(compile_program(source).elf, compile_program(source).elf)


@unittest.skipUnless(HAS_Z3, "needs z3-solver")
class ProofTest(unittest.TestCase):
    def rules(self, source):
        row = prove_program(source)
        self.assertEqual(row["bytes"]["status"], "proved", row["bytes"])
        return row, {(r["instruction"], r["rule"]): r for r in row["rules"] if r["status"] != "proved"}

    def test_examples_and_every_language_feature_are_proved(self):
        for path in (*EXAMPLES, FIXTURE, SOL, TOKEN_FIXTURE):
            with self.subTest(path.name):
                row, failed = self.rules(path.read_text(encoding="utf-8"))
                self.assertEqual((row["status"], failed), ("proved", {}))

    def test_a_missing_limit_check_is_found_with_an_example(self):
        source = BUDGET.replace("    require amount <= budget.limit - budget.spent;\n", "")
        row, failed = self.rules(source)
        self.assertEqual(list(failed), [("spend", "always spent <= limit (budget: Budget)")])
        example = failed.popitem()[1]["example"]
        self.assertGreater(example["after"]["budget.spent"], example["after"]["budget.limit"])
        self.assertIn("BROKEN", report(row))

    def test_a_pool_without_a_price_floor_or_with_generous_rounding(self):
        _, failed = self.rules(POOL.replace("out > 0 && out >= minimum", "out > 0"))
        self.assertEqual([r for _, r in failed], ["ensure old(pool.y) - pool.y >= minimum"])
        _, failed = self.rules(POOL.replace("pool.x + net);", "pool.x + net) + 1;"))
        self.assertIn("ensure pool.x * pool.y >= old(pool.x) * old(pool.y)", [r for _, r in failed])

    def test_rules_do_not_wrap_and_cannot_hold_vacuously(self):
        _, failed = self.rules(tiny("require false; ensure x == 5;"))
        self.assertEqual([r["reason"] for r in failed.values()], ["this instruction can never succeed"])
        _, failed = self.rules(tiny("ensure x + 1 > x; ensure x - 1 < x;"))
        self.assertEqual(failed, {})
        _, failed = self.rules(tiny("ensure x / cell.a >= 0;"))
        self.assertEqual([r["status"] for r in failed.values()], ["not proved"])

    def test_a_promise_must_survive_sol_sent_by_anyone(self):
        _, failed = self.rules(tiny("require x == lamports_of(cell.lamports); cell.a = x;", rules="always a == lamports;",
                                    extra="fn lamports_of(n: u64) -> u64 { n }"))
        self.assertEqual([(i, r["status"]) for (i, _), r in failed.items()], [("anyone sends SOL to it", "broken")])

    def test_an_escrow_that_can_be_robbed_is_not_proved(self):
        _, failed = self.rules(ESCROW.replace("    require deal.available >= amount;\n", ""))
        self.assertEqual([i for i, _ in failed], ["open"])
        _, failed = self.rules(ESCROW.replace("send deal.amount from deal to seller;", "send deal.amount / 2 from deal to seller;"))
        self.assertEqual([i for i, _ in failed], ["release"])
        theft = ESCROW + "instruction rob(deal: mut Deal, thief: mut wallet, x: u64) { send x from deal to thief; }"
        _, failed = self.rules(theft)
        self.assertEqual([(i, r["status"]) for (i, _), r in failed.items()], [("rob", "broken")])

    def test_a_token_escrow_that_pays_the_wrong_person_is_not_proved(self):
        _, failed = self.rules(TOKEN_ESCROW.replace("to: mut tokens of seller", "to: mut tokens"))
        self.assertEqual([(i, r["rule"], r["status"]) for (i, _), r in failed.items()],
                         [("release", "ensure to.owner == old(deal.seller)", "broken")])
        _, failed = self.rules(TOKEN_ESCROW.replace("send deal.amount from vault to to;", "send 1 from vault to to;", 1))
        self.assertEqual([i for i, _ in failed], ["release"])

    def test_a_launch_that_can_be_drained_is_not_proved(self):
        solvent = "always lamports >= rent() + sol + creator_fees + platform_fees (curve: Curve)"
        _, failed = self.rules(LAUNCH.replace("    require curve.lamports >= rent();\n", ""))
        self.assertEqual(list(failed), [("create", solvent)])
        _, failed = self.rules(LAUNCH.replace("base_tokens() + curve.left + amount);", "base_tokens() + curve.left + amount) + 1;"))
        self.assertEqual([i for i, _ in failed], ["sell"])
        self.assertIn("base_sol() * (base_tokens() + supply())", next(iter(failed))[1])

    def once(self, *changes):
        source = (ROOT / "examples/programs/key_vault.crust").read_text(encoding="utf-8")
        for old, new in changes:
            self.assertIn(old, source)
            source = source.replace(old, new, 1)
        row = prove_program(source)
        self.assertEqual(row["bytes"]["status"], "proved")
        return next(r for r in row["rules"] if r["rule"] == "once epoch per vault")

    BUMP, GROWS = "    ensure vault.epoch == old(vault.epoch) + 1;\n", "    always epoch >= old(epoch);\n"
    END = "    once epoch per vault;\n}"

    def add(self, text):
        return self.END, f"{self.END}\n{text}"

    def test_once_holds_for_every_kind_of_counter(self):
        row = self.once()
        self.assertEqual((row["status"], row["counter"]), ("proved", "epoch"))
        # Skipping ahead is fine, and so is another instruction that only raises the counter.
        self.assertEqual(self.once(("epoch == vault.epoch;", "epoch >= vault.epoch;"), (self.BUMP, ""),
                                   ("vault.epoch = vault.epoch + 1", "vault.epoch = epoch + 1"))["status"], "proved")
        row = self.once(self.add("instruction level(a: mut Vault, b: mut Vault) { require a.epoch <= b.epoch; a.epoch = b.epoch; }"))
        self.assertEqual((row["status"], len(row["facts"])), ("proved", 3))

    def test_once_shows_a_call_that_works_twice(self):
        for changes in ([("    require epoch == vault.epoch;\n", "")],
                        [("    vault.epoch = vault.epoch + 1;\n", ""), (self.BUMP, "")]):
            row = self.once(*changes)
            self.assertEqual((row["status"], row["reason"]), ("broken", "the same call works twice in a row"))
            self.assertIn("epoch", row["example"]["values"])

    def test_once_notices_what_other_instructions_do(self):
        for text, reason in (
                ("instruction reset(v: mut Vault) { v.epoch = 0; }", "reset can lower v.epoch"),
                ("instruction swap(a: mut Vault, b: mut Vault) { let x = a.epoch; a.epoch = b.epoch; b.epoch = x; }",
                 "swap can lower a.epoch"),
                ("instruction quit(v: mut Vault, to: mut wallet) { close v to to; }", "quit can close v")):
            row = self.once((self.GROWS, ""), self.add(text))
            self.assertEqual(row["status"], "not proved")
            self.assertIn(reason, row["reason"])
            self.assertIn("example", row)

    def test_once_needs_a_counter(self):
        row = self.once((self.GROWS, ""), (self.BUMP, ""), (
            "vault.epoch = vault.epoch + 1;", "if vault.epoch > 0 { vault.epoch = vault.epoch - 1; } else { vault.epoch = 7; }"))
        self.assertEqual(row["status"], "not proved")
        self.assertIn("no field of Vault counts past epoch", row["reason"])

    def test_marked_ids_are_used_once_in_any_order(self):
        for source in (PAY_ONCE, PAY_ONCE.replace("invoice: key", "invoice: u64")):
            row, failed = self.rules(source)
            self.assertEqual((row["status"], failed), ("proved", {}))
        rule = next(r for r in row["rules"] if r["rule"] == "once invoice per fund")
        self.assertEqual(rule["theorem"], "Crust.Once.marked_never_twice")
        row = prove_program(PAY_ONCE.replace("invoice: key", "invoice: u64").replace(
            "    mark invoice per fund from owner;\n", ""))
        rule = next(r for r in row["rules"] if r["rule"] == "once invoice per fund")
        self.assertEqual((rule["status"], rule["reason"]), ("broken", "the same call works twice in a row"))

    def test_altered_marking_code_is_not_proved(self):
        build = compile_program(PAY_ONCE)
        code = Machine(build.elf, None).code
        calls = [i for i, c in enumerate(code) if c[0] == 0x85]
        derives = [k for k, i in enumerate(calls) if code[i][3] == FIND_PDA]
        self.assertEqual(len(derives), len(SYSTEM_SIZES))  # one copy of the instruction for each network
        spots, unused, tried = [], set(), 0
        for k in derives:
            derive, transfer, assign = calls[k:k + 3]
            # Around the derivation, and before the change of owner.
            spots += [*range(derive - 40, derive + 16), *range(assign - 95, assign)]
            unused |= {transfer - 4, transfer - 2}  # a pointer nothing reads: that call signs nothing
        for at in spots:
            op, regs, off, imm = code[at]
            if op in (0xb7, 0x7a, 0x07):
                new = op, regs, off, imm ^ 1
            elif op in (0x79, 0x7b):
                new = op, regs, off + 8, imm
            elif op in (0x55, 0x5d):
                new = op, regs, 0, imm
            else:
                continue
            if at in unused:
                continue
            elf, tried = bytearray(build.elf), tried + 1
            struct.pack_into("<BBhi", elf, 120 + 8 * at, *new)
            with self.assertRaises(Unproved, msg=(at, code[at])):
                prove_bytes(Build(bytes(elf), build.program, None))
        self.assertGreater(tried, 180)

    def test_no_value_is_accepted_twice_when_the_bytes_run(self):
        source = (ROOT / "examples/programs/key_vault.crust").read_text(encoding="utf-8").replace(
            "epoch == vault.epoch;", "epoch >= vault.epoch;").replace(
            "vault.epoch = vault.epoch + 1", "vault.epoch = epoch + 1").replace(self.BUMP, "")
        build, rng = compile_program(source), random.Random(5)
        rotate = build.program.instructions[1]
        m, accepted, epoch = Meaning(build.program, rotate, Bytes({})), [], 0
        at = m.at["vault"].data + m.types["vault"].offset("epoch")
        owner = {m.at["owner"].key(): 9, m.at["vault"].data + m.types["vault"].offset("owner"): 9}
        for _ in range(200):
            asked = rng.randrange(60)
            machine = Machine(build.elf, Bytes(complete(build.program, rotate, {
                **owner, at: epoch, m.ix + 8 + rotate.arg_offset("epoch"): asked})))
            machine.run()
            if machine.reg[0] == 0:
                accepted.append(asked)
                epoch = machine.final(at)
        self.assertGreater(len(accepted), 3)
        self.assertEqual(len(accepted), len(set(accepted)))

    def test_a_rule_that_starts_false_is_caught_at_creation(self):
        _, failed = self.rules(tiny("ensure x == x;", "cell: new Cell, x: u64", rules="always a > 0;"))
        self.assertEqual([r["status"] for r in failed.values()], ["broken"])

    def test_wrong_machine_code_is_not_proved(self):
        """Change one compiled instruction at a time: the proof of the bytes must fail."""
        for source, seed in ((BUDGET, 4), (ESCROW, 5), (TOKEN_ESCROW, 6)):
            self.mutate(compile_program(source), random.Random(seed))

    def mutate(self, build, rng):
        code = (len(build.elf) - 120) // 8
        flip = {0x55: 0x15, 0x15: 0x55, 0x5d: 0x1d, 0x1d: 0x5d, 0x2d: 0x3d, 0xad: 0xbd, 0x0f: 0x1f, 0x1f: 0x0f}
        changed = 0
        for index in rng.sample(range(code), 60):
            op, regs, off, imm = struct.unpack_from("<BBhi", build.elf, 120 + 8 * index)
            if op in flip and (op, regs & 15) != (0xad, 0):  # "available" is 0 at the reserve either way
                new = flip[op], regs, off, imm
            elif op in (0x79, 0x7b):  # not 0x7a: 'open' overwrites most fields it first clears
                new = op, regs, off + 8, imm
            elif op == 0xb7 and imm != 0:
                new = op, regs, off, imm + 1
            else:
                continue
            elf = bytearray(build.elf)
            struct.pack_into("<BBhi", elf, 120 + 8 * index, *new)
            changed += 1
            with self.assertRaises(Unproved, msg=(index, op)):
                prove_bytes(Build(bytes(elf), build.program, None))
        self.assertGreater(changed, 25)


@unittest.skipUnless(HAS_Z3, "needs z3-solver")
class SampledTest(unittest.TestCase):
    """The same inputs through the source meaning, the prover's machine and a real Solana VM."""
    # Numbers a program needs before most of its calls can succeed; drawn half the time.
    LIKELY = {"launch_curve.crust": (10**15, 9 * 10**14, 10**12, 10**9)}
    # Programs whose calls need several fields or arguments to agree: the chance of drawing a named field
    # from its pool of values that fit, instead of at random. A new such program is a new entry here. For a
    # key, the pool names an account of the instruction, or holds the key itself.
    FIELD_DRAWS = {"shrincs_signer.crust": (0.8, {"state": (0, 1, 2, 3), "reserved": (5,), "value": (5,), "next": (5, 6),
                                                 "released_below": (0, 5), "cap": (9,)}),
                   "rescue_refund.crust": (0.9, {"escrow": ("to",), "mint": (b"m" * 32,), "refunded": (0,), "paid": (0,),
                                                 "collateral": (1, 5), "deadline": (0, 3), "now": (0, 3, 9)})}

    def draw(self, rng, program, ins, likely=(), draws=(0, {})):
        """Mostly valid accounts and values, as (accounts, instruction data)."""
        number = lambda: rng.choice(likely) if likely and rng.random() < 0.5 else rng.choice((0, 1, 2, 3, 7, 9, 12, 100, 1000, 1 << 32, MAX, rng.randrange(1 << rng.randrange(1, 65))))
        chance, fields = draws
        named = lambda name, other: rng.choice(fields[name]) if name in fields and rng.random() < chance else other()
        odd = lambda: rng.random() < 0.04
        fixed = {"system": bytes(32), "token_program": TOKEN_PROGRAM_BYTES}
        keys = [fixed[a[1]] if a[1] in fixed else bytes([40 + i]) * 32 for i, a in enumerate(ins.accounts)]
        signers = [k for k, a in zip(keys, ins.accounts) if a[1] in ("signer", "payer", "wallet")] or [b"z" * 32]
        cash = lambda: rng.choice((0, 5, 10**6, 2 * 10**6, 10**7, 10**9, 10**9, rng.randrange(10**10)))
        key = lambda: rng.choice((*signers, *signers, b"q" * 32))
        accounts, where = [], {a[0]: k for a, k in zip(ins.accounts, keys)}
        for name, kind, _ in ins.accounts:
            if kind == "authority":
                where[name] = find_address(where[name[:-len("_authority")]], RealVm.ID)[0]
        values = lambda: {n: key() if t == "key" else struct.pack("<Q", named(n, lambda: rng.choice((number, cash))())) for n, t in ins.args}
        args = values() if ins.mark else None  # its address depends on them; others keep their usual order of draws
        if ins.mark and not odd():
            where[ins.mark.name] = mark_address(ins, where[ins.mark.account], args[ins.mark.arg])
        keys = list(where.values())
        ours = {a[0] for a in ins.accounts if a[2]}

        def token(name):
            holder = ins.holders.get(name)
            owner = key() if holder is None or odd() else find_address(where[holder], RealVm.ID)[0] if holder in ours else where[holder]
            data = (b"n" if odd() else b"m") * 32 + owner + struct.pack("<Q", number()) + bytes(36)
            return data + bytes([2 if odd() else 1]) + bytes(56)
        for k, (name, kind, typ) in zip(keys, ins.accounts):
            data = (token(name) if kind in TOKENS else bytes(rng.choice(SYSTEM_SIZES) + odd()) if kind == "system"
                    else bytes(SIZES.get(kind, 0)))
            if typ:
                data = struct.pack("<Q", 0 if kind == "new" else typ.tag + odd())
                for f, t in typ.fields:
                    if t == "key" and f in where and rng.random() < 0.8:
                        data += bytes(32) if kind == "new" else where[f]  # a field named after an account usually refers to it
                        continue
                    if t == "key" and f in fields and kind != "new" and rng.random() < chance:
                        fit = rng.choice(fields[f])
                        data += fit if isinstance(fit, bytes) else where.get(fit) or key()
                        continue
                    data += bytes(size8(t)) if kind == "new" else key() if t == "key" else struct.pack("<Q", named(f, number))
                data += bytes(8) if odd() else b""
            accounts.append({"key": k, "data": data, "signer": kind in SIGNS and not odd(),
                             "writable": kind in WRITES and not odd(), "owner": RealVm.ID if typ else TOKEN_PROGRAM_BYTES if kind in TOKENS else bytes(32),
                             "fixed": kind in fixed, "lamports": max(cash(), 10**7) if data else 0 if kind == "authority" else cash()})
            if kind == "mark" and rng.random() < 0.2:  # used before
                accounts[-1].update(owner=RealVm.ID, lamports=MARK_RENT)
        return accounts, struct.pack("<Q", ins.tag + odd()) + b"".join((values() if args is None else args).values())

    def words(self, accounts, ix, program_id):
        raw = struct.pack("<Q", len(accounts))
        for a in accounts:
            raw += bytes([255, a["signer"], a["writable"], 0]) + bytes(4) + a["key"]
            raw += a["owner"] + struct.pack("<QQ", a["lamports"], len(a["data"]))
            raw += a["data"] + bytes(-len(a["data"]) % 8 + 10240 + 8)
        raw += struct.pack("<Q", len(ix)) + ix + program_id
        return raw

    def test_three_way_agreement(self):
        for path in (*EXAMPLES, FIXTURE, SOL, TOKEN_FIXTURE):
            source = path.read_text(encoding="utf-8")
            build, rng = compile_program(source), random.Random(path.name)
            vm = RealVm(build.elf) if find_spec("solders") else None
            accepted, self.agreed = set(), 0
            for i in range(1500):
                ins = rng.choice(build.program.instructions)
                accounts, ix = self.draw(rng, build.program, ins, self.LIKELY.get(path.name, ()),
                                         self.FIELD_DRAWS.get(path.name, (0, {})))
                raw = self.words(accounts, ix, RealVm.ID)
                src = Bytes({k: struct.unpack_from("<Q", raw, k)[0] for k in range(0, len(raw), 8)})
                want = meaning(build.program, src)
                machine = Machine(build.elf, src)
                self.assertEqual(machine.run()[0], "exit")
                if not isinstance(want, Accept):
                    self.assertEqual(machine.reg[0], want.code, (path.name, ins.name))
                else:
                    accepted.add(ins.name)
                    self.assertEqual(machine.reg[0], 0)
                    self.assertEqual({k: v for k, v in machine.stores.items() if v != src.word(k)},
                                     {k: v for k, v in want.writes.items() if v != src.word(k)})
                if vm and i < 400:
                    self.check_vm(vm, accounts, ix, want, src)
            self.assertTrue(vm is None or self.agreed >= 20, (path.name, self.agreed))
            self.assertEqual(accepted, {i.name for i in build.program.instructions})

    def check_vm(self, vm, accounts, ix, want, src):
        code, after = vm.send(accounts, ix)
        if code == "rent":  # Solana refuses to leave a wallet with a few lamports; not part of the model
            return self.assertIsInstance(want, Accept)
        self.assertEqual(code, 0 if isinstance(want, Accept) else want.code)
        self.agreed += code == 0
        at, writes = 8, want.writes if isinstance(want, Accept) else {}
        for a, (data, lamports), owner in zip(accounts, after, vm.owners):
            if at + 40 in writes:
                self.assertEqual(owner, struct.pack("<4Q", *(writes[at + 40 + k] for k in range(0, 32, 8))))
            if a["fixed"]:
                self.assertEqual(len(data), len(a["data"]))  # the live size the compiler relies on
                at += 88 + len(a["data"]) + -len(a["data"]) % 8 + 10240 + 8
                continue
            self.assertEqual(lamports, writes.get(at + 72, a["lamports"]))
            if writes.get(at + 72) == 0:
                data = bytes(len(a["data"]))  # an account with no lamports is gone
            start, size = at + 88, len(a["data"])
            self.assertEqual(data, b"".join(
                struct.pack("<Q", writes.get(k, src.word(k))) for k in range(start, start + size + -size % 8, 8))[:size])
            at = start + size + -size % 8 + 10240 + 8

    @unittest.skipUnless(find_spec("solders"), "needs solders")
    def test_an_escrow_from_start_to_finish(self):
        """Create the account, pay in, fail to rob it, release: the way an app would."""
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.pubkey import Pubkey
        from solders.system_program import CreateAccountParams, create_account
        from solders.transaction import Transaction
        from solders.transaction_metadata import TransactionMetadata
        build = compile_program(ESCROW)
        vm, program = RealVm(build.elf).vm, Pubkey(RealVm.ID)
        buyer, thief, deal = (Keypair.from_seed(bytes([n]) * 32) for n in (1, 2, 3))
        seller = Pubkey(b"s" * 32)
        for k in (buyer, thief):
            vm.airdrop(k.pubkey(), 10**10)
        tags = {i.name: struct.pack("<Q", i.tag) for i in build.program.instructions}
        typ, system = build.program.accounts["Deal"], AccountMeta(Pubkey(bytes(32)), False, False)

        def send(payer, signers, *instructions):
            vm.expire_blockhash()
            result = vm.send_transaction(Transaction.new_signed_with_payer(
                list(instructions), payer.pubkey(), signers, vm.latest_blockhash()))
            return 0 if isinstance(result, TransactionMetadata) else result.err().err.code
        create = create_account(CreateAccountParams(from_pubkey=buyer.pubkey(), to_pubkey=deal.pubkey(),
                                                    lamports=typ.reserve, space=typ.size, owner=program))
        opened = Instruction(program, tags["open"] + bytes(seller) + struct.pack("<Q", 5 * 10**9), [
            AccountMeta(deal.pubkey(), True, True), AccountMeta(buyer.pubkey(), True, True), system])
        self.assertEqual(send(buyer, [buyer, deal], create, opened), 0)
        self.assertEqual(vm.get_balance(deal.pubkey()), typ.reserve + 5 * 10**9)
        release = lambda who, to: Instruction(program, tags["release"], [
            AccountMeta(deal.pubkey(), False, True), AccountMeta(who, True, True), AccountMeta(to, False, True)])
        self.assertEqual(send(thief, [thief], release(thief.pubkey(), seller)), FIRST_REQUIRE + 2)
        self.assertEqual(send(buyer, [buyer], release(buyer.pubkey(), thief.pubkey())), FIRST_REQUIRE + 3)
        self.assertEqual(send(buyer, [buyer], release(buyer.pubkey(), seller)), 0)
        self.assertEqual(vm.get_balance(seller), 5 * 10**9)
        self.assertFalse(vm.get_balance(deal.pubkey()))

    @unittest.skipUnless(find_spec("solders"), "needs solders")
    def test_a_token_escrow_from_start_to_finish(self):
        """Tokens go into the vault and out to the seller, through the real SPL Token program."""
        build = compile_program(TOKEN_ESCROW)
        vm, tags = RealVm(build.elf), {i.name: struct.pack("<Q", i.tag) for i in build.program.instructions}
        deal, buyer, seller, thief = (bytes([n]) * 32 for n in (61, 62, 63, 64))
        authority, typ = find_address(deal, RealVm.ID)[0], build.program.accounts["Deal"]
        tokens = {"fixed": True, "signer": False, "writable": False, "key": TOKEN_PROGRAM_BYTES}

        def acc(key, data=b"", owner=bytes(32), signer=False, writable=True, lamports=10**9):
            return dict(key=key, data=data, owner=owner, signer=signer, writable=writable, lamports=lamports, fixed=False)

        def tok(key, who, amount):
            return acc(key, b"m" * 32 + who + struct.pack("<Q", amount) + bytes(36) + b"\x01" + bytes(56), TOKEN_PROGRAM_BYTES)
        amount = lambda state, i: struct.unpack_from("<Q", state[i][0], 64)[0]
        data = tags["open"] + seller + struct.pack("<Q", 250)
        wallet, vault, to = tok(b"a" * 32, buyer, 1000), tok(b"b" * 32, authority, 0), tok(b"c" * 32, seller, 7)
        new = acc(deal, bytes(typ.size), RealVm.ID, signer=True)
        stolen = [new, acc(buyer, signer=True), wallet, tok(b"b" * 32, thief, 0), tokens]
        self.assertEqual(vm.send(stolen, data)[0], ERR_ACCOUNT)
        code, state = vm.send([new, acc(buyer, signer=True), wallet, vault, tokens], data)
        self.assertEqual((code, amount(state, 2), amount(state, 3)), (0, 750, 250))
        opened, full = acc(deal, state[0][0], RealVm.ID), {**vault, "data": state[3][0]}

        def release(who, pays):
            return vm.send([opened, acc(who, signer=True), acc(seller), full, pays, acc(authority, writable=False, lamports=0),
                            tokens], tags["release"])
        self.assertEqual(release(thief, to)[0], FIRST_REQUIRE + 1)
        self.assertEqual(release(buyer, tok(b"c" * 32, thief, 0))[0], ERR_ACCOUNT)
        code, state = release(buyer, to)
        self.assertEqual((code, amount(state, 3), amount(state, 4), state[0][1]), (0, 0, 257, 0))

    @unittest.skipUnless(find_spec("solders"), "needs solders")
    def test_an_invoice_is_paid_once_on_a_real_vm(self):
        for size in SYSTEM_SIZES:
            with self.subTest(system_program_bytes=size):
                self.pay_invoices(size)

    def pay_invoices(self, size):
        build = compile_program(PAY_ONCE)
        vm, pay, typ = RealVm(build.elf), build.program.instructions[2], build.program.accounts["Fund"]
        fund, owner, to = (bytes([n]) * 32 for n in (71, 72, 73))
        state = {fund: (struct.pack("<Q", typ.tag) + owner + bytes(8), 10**9, RealVm.ID), owner: (b"", 10**9, bytes(32)),
                 to: (b"", 10**9, bytes(32)), bytes(32): (bytes(size), 1, bytes(32))}

        def send(invoice, address=None):
            mark = address or mark_address(pay, fund, invoice)
            accounts = []
            for key, signs in ((fund, 0), (owner, 1), (to, 0), (mark, 0), (bytes(32), 0)):
                data, lamports, who = state.get(key, (b"", 0, bytes(32)))
                accounts.append(dict(key=key, data=data, lamports=lamports, owner=who, signer=bool(signs),
                                     writable=key != bytes(32), fixed=key == bytes(32) or (key == mark and not lamports)))
            code, after = vm.send(accounts, struct.pack("<Q", pay.tag) + invoice + struct.pack("<Q", 1000))
            if not code:
                state.update({a["key"]: (d, n, o) for a, (d, n), o in zip(accounts, after, vm.owners) if a["key"] != bytes(32)})
            return code
        first, second = b"\x11" * 32, b"\x22" * 32
        self.assertEqual(send(first), 0)
        self.assertEqual(state[mark_address(pay, fund, first)], (b"", MARK_RENT, RealVm.ID))
        self.assertEqual(send(first), ERR_USED)
        self.assertEqual(send(first, mark_address(pay, fund, second)), ERR_ACCOUNT)  # another invoice's mark
        self.assertEqual(send(first, b"\x33" * 32), ERR_ACCOUNT)
        # A stranger who sends SOL to the address first cannot block the invoice.
        state[mark_address(pay, fund, second)] = (b"", 10**6, bytes(32))
        self.assertEqual(send(second), 0)
        self.assertEqual(send(second), ERR_USED)
        self.assertEqual(state[to][1], 10**9 + 2000)

    @unittest.skipUnless(find_spec("solders"), "needs solders")
    def test_a_launch_from_start_to_finish(self):
        """Launch, trade both ways, take the fees, then sell everything back, on devnet and on mainnet."""
        build = compile_program(LAUNCH)
        for size in SYSTEM_SIZES:
            with self.subTest(system_program_bytes=size):
                self.launch(build, size)

    def launch(self, build, size):
        vm, tags = RealVm(build.elf), {i.name: struct.pack("<Q", i.tag) for i in build.program.instructions}
        vm.system(size)
        curve, creator, platform, ann, bob = (bytes([n]) * 32 for n in (71, 72, 73, 74, 75))
        authority, typ, supply, rent = find_address(curve, RealVm.ID)[0], build.program.accounts["Curve"], 10**15, 2060160
        state, sol = {}, 10**9

        def wallet(key, lamports=0):
            state[key] = dict(key=key, data=b"", owner=bytes(32), lamports=lamports, fixed=False)

        def tok(key, who, amount, mint=b"m" * 32):
            state[key] = dict(key=key, owner=TOKEN_PROGRAM_BYTES, lamports=sol, fixed=False,
                              data=mint + who + struct.pack("<Q", amount) + bytes(36) + b"\x01" + bytes(56))
        for who, lamports in ((creator, sol), (platform, sol), (ann, 1000 * sol), (bob, 1000 * sol), (authority, 0)):
            wallet(who, lamports)
        program = {name: dict(key=key, fixed=True) for name, key in (("system", bytes(32)), ("token", TOKEN_PROGRAM_BYTES))}
        held, vault, ann_tokens, bob_tokens = b"h" * 32, b"v" * 32, b"a" * 32, b"b" * 32
        tok(held, creator, supply), tok(vault, authority, 0), tok(ann_tokens, ann, 0), tok(bob_tokens, bob, 0)
        amount = lambda key: struct.unpack_from("<Q", state[key]["data"], 64)[0]
        field = lambda i: struct.unpack_from("<Q", state[curve]["data"], 136 + 8 * i)[0]

        def call(name, data, *metas):
            accounts = [{**(program[k] if k in program else state[k]), "signer": "s" in f, "writable": "w" in f} for k, f in metas]
            code, after = vm.send(accounts, tags[name] + data)
            if code == 0:
                for (key, _), (raw, lamports) in zip(metas, after):
                    if key not in program:
                        state[key] = {**state[key], "data": raw, "lamports": lamports}
                self.assertGreaterEqual(state[curve]["lamports"], rent + field(0) + field(2) + field(3))
                self.assertEqual(amount(vault), field(1))
            return code

        def create(lamports):
            state[curve] = dict(key=curve, data=bytes(typ.size), owner=RealVm.ID, lamports=lamports, fixed=False)
            return call("create", platform, (curve, "sw"), (creator, "s"), (held, "w"), (vault, "w"), ("token", ""))

        def buy(who, into, lamports, minimum=0, pays_from=vault):
            return call("buy", struct.pack("<QQ", lamports, minimum), (curve, "w"), (who, "sw"), (pays_from, "w"), (into, "w"),
                        (authority, ""), ("system", ""), ("token", ""))

        def sell(who, out_of, tokens, minimum=0):
            return call("sell", struct.pack("<QQ", tokens, minimum), (curve, "w"), (who, "sw"), (vault, "w"), (out_of, "w"),
                        ("token", ""))
        self.assertNotEqual(create(rent - 1), 0)
        self.assertEqual((create(rent), amount(held), amount(vault)), (0, 0, supply))

        # One SOL: 1% in fees, then the curve's price on what is left.
        want = 990_000_000 * 1_073_000_000_000_000 // 30_990_000_000
        self.assertNotEqual(buy(ann, ann_tokens, sol, want + 1), 0)
        self.assertEqual((buy(ann, ann_tokens, sol, want), amount(ann_tokens)), (0, want))
        self.assertEqual([field(i) for i in range(4)], [990_000_000, supply - want, 5_000_000, 5_000_000])
        tok(b"f" * 32, authority, supply)
        self.assertNotEqual(buy(ann, ann_tokens, sol, pays_from=b"f" * 32), 0)  # not this curve's vault

        rng = random.Random(7)
        for _ in range(25):
            who, tokens = rng.choice(((ann, ann_tokens), (bob, bob_tokens)))
            if rng.random() < 0.6 or not amount(tokens):
                self.assertEqual(buy(who, tokens, rng.randrange(1000, 20 * sol)), 0)
            else:
                self.assertEqual(sell(who, tokens, rng.randrange(amount(tokens) // 2, amount(tokens)) + 1), 0)

        def claim(name, who):
            return call(name, b"", (curve, "w"), (who, "w"))
        self.assertNotEqual(claim("claim_creator", ann), 0)
        for name, who, i in (("claim_creator", creator, 2), ("claim_platform", platform, 3)):
            due, before = field(i), state[who]["lamports"]
            self.assertEqual((claim(name, who), state[who]["lamports"] - before, field(i)), (0, due, 0))
            self.assertNotEqual(claim(name, who), 0)

        # Every holder can leave, and tokens from outside the curve cannot be sold into it.
        self.assertEqual([sell(w, t, amount(t)) for w, t in ((ann, ann_tokens), (bob, bob_tokens)) if amount(t)].count(0), 2)
        self.assertEqual((amount(vault), field(1)), (supply, supply))
        tok(ann_tokens, ann, 5)
        self.assertNotEqual(sell(ann, ann_tokens, 5), 0)

    @unittest.skipUnless(find_spec("solders"), "needs solders")
    def test_derived_addresses_match_solana(self):
        from solders.pubkey import Pubkey
        self.assertEqual(Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"), Pubkey(TOKEN_PROGRAM_BYTES))
        for i in range(40):
            seed = bytes([i]) * 32
            address, bump = Pubkey.find_program_address([seed], Pubkey(RealVm.ID))
            self.assertEqual(find_address(seed, RealVm.ID), (bytes(address), bump))
            address, bump = Pubkey.find_program_address([seed, b"12345678", seed[::-1]], Pubkey(RealVm.ID))
            self.assertEqual(find_address(seed + b"12345678" + seed[::-1], RealVm.ID), (bytes(address), bump))

    def test_functions_mean_the_same_as_in_the_reference_interpreter(self):
        program, rng = parse_program(FIXTURE.read_text(encoding="utf-8")), random.Random(2)
        for fn in program.functions.values():
            for _ in range(300):
                args = [rng.choice((0, 1, 2, 3, 7, 9, 101, rng.randrange(1 << 34), MAX)) for _ in fn.params]
                try:
                    want = interp._call_fn(program.functions, fn, args)
                except interp.CrustTrap:
                    want = "trap"
                m = Meaning(program, program.instructions[0], Bytes({}))
                env = {f"p{i}": a for i, a in enumerate(args)}
                call = interp.A.Call(name=fn.name, args=[interp.A.Ident(name=n) for n in env])
                try:
                    got = m.value(call, env)
                except Exception as stop:  # verify.program.Stop
                    self.assertEqual(getattr(stop, "code", None), ERR_ARITHMETIC)
                    got = "trap"
                self.assertEqual(got, want, (fn.name, args))


def mark_address(ins, account, value):
    return find_address(account + struct.pack("<Q", ins.tag) + value, RealVm.ID)[0]


def size8(typ):
    return 32 if typ == "key" else 8


class RealVm:
    ID = b"p" * 32

    def __init__(self, elf):
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        self.vm = LiteSVM().with_sigverify(False)
        self.vm.add_program(Pubkey(self.ID), elf)
        self.payer = Keypair.from_seed(b"v" * 32)
        self.vm.airdrop(self.payer.pubkey(), 10**12)

    def system(self, size):
        """Give the system program an account of this size: 14 bytes is devnet's, 21 is mainnet's."""
        from solders.account import Account
        from solders.pubkey import Pubkey
        self.vm.set_account(Pubkey(bytes(32)), Account(1, bytes(size), Pubkey.from_string(
            "NativeLoader1111111111111111111111111111111"), True, 0))

    def send(self, accounts, ix):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.message import Message
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import TransactionMetadata
        for a in accounts:
            if a["key"] == bytes(32) and "data" in a:
                self.system(len(a["data"]))
            if not a["fixed"]:  # the system and token programs are already there
                self.vm.set_account(Pubkey(a["key"]), Account(a["lamports"], a["data"], Pubkey(a["owner"]), False, 0))
        metas = [AccountMeta(Pubkey(a["key"]), a["signer"], a["writable"]) for a in accounts]
        self.vm.expire_blockhash()
        message = Message.new_with_blockhash([Instruction(Pubkey(self.ID), ix, metas)], self.payer.pubkey(),
                                             self.vm.latest_blockhash())
        result = self.vm.send_transaction(Transaction.populate(
            message, [self.payer.sign_message(bytes(message))] * message.header.num_required_signatures))
        if isinstance(result, TransactionMetadata):
            code = 0
        else:
            code = "rent" if "Rent" in repr(result.err()) else result.err().err.code
        found = [self.vm.get_account(Pubkey(a["key"])) for a in accounts]
        self.owners = [bytes(f.owner) if f else bytes(32) for f in found]
        return code, [(f.data, f.lamports) if f else (b"", 0) for f in found]


class CommandTest(unittest.TestCase):
    def crust(self, *args):
        return subprocess.run([sys.executable, "-m", "crustcli", *map(str, args)], cwd=ROOT, capture_output=True, text=True)

    @unittest.skipUnless(HAS_Z3, "needs z3-solver")
    def test_only_a_proved_program_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, out = Path(tmp) / "mine.crust", Path(tmp) / "out"
            self.assertEqual(self.crust("new", "solana-program", "--out", source).returncode, 0)
            self.assertEqual(self.crust("check", source).returncode, 0)
            self.assertEqual(self.crust("program", source, "--out-dir", out).returncode, 0)
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["agent_budget.idl.json", "agent_budget.proof.json", "agent_budget.so"])
            source.write_text(BUDGET.replace("budget.spent + amount", "budget.spent + amount + 1"), encoding="utf-8")
            run = self.crust("program", source, "--out-dir", out)
            self.assertEqual(run.returncode, 1)
            self.assertIn("BROKEN", run.stdout)
            self.assertEqual([p.name for p in out.iterdir()], ["agent_budget.proof.json"])
            self.assertEqual(json.loads((out / "agent_budget.proof.json").read_text())["status"], "not proved")

    def test_clients_can_be_generated_and_errors_have_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            built = self.crust("program", EXAMPLES[0], "--no-proof", "--out-dir", tmp)
            self.assertEqual(built.returncode, 0)
            self.assertIn("NOT PROVED", built.stderr)
            self.assertEqual(self.crust("idl-import", tmp / "agent_budget.idl.json", "--out-dir", tmp / "abi").returncode, 0)
            self.assertEqual(self.crust("client-gen", tmp / "abi/abi.json", "--out-dir", tmp / "client").returncode, 0)
            self.assertIn("set_limit", (tmp / "client/rust/src/lib.rs").read_text())
            (tmp / "bad.crust").write_text("program t;\ninstruction go(x: u64) { require x; }", encoding="utf-8")
            self.assertIn("bad.crust:2:", self.crust("program", tmp / "bad.crust").stderr)


@unittest.skipUnless(HAS_Z3, "needs z3-solver")
class OnceTheoremTest(unittest.TestCase):
    def test_the_once_theorem_is_the_checked_one(self):
        import hashlib
        import shutil
        from verify.program import ONCE_SHA256
        path = ROOT / "lean/Once.lean"
        raw = path.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), ONCE_SHA256)
        self.assertNotRegex(raw.decode(), r"\b(sorry|admit|axiom|unsafe|native_decide|implemented_by|extern)\b")
        if shutil.which("lean"):
            done = subprocess.run(["lean", str(path)], capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
