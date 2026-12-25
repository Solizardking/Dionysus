"""Run Revelation in a local Solana VM, attack it, then run it under Metaplex's own deployed programs.

    python3 examples/revelation/walk.py --build build [--metaplex build/metaplex] [--out FILE]

No network, wallet or real key. The VM does not check signatures, so an attack passes the attacker's
address where a signer goes. Core's `execute` still decides who may use an asset's signer.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "sdk/python"), str(HERE)]
from crust_sdk.app import TOKEN_PROGRAM, AccountMeta, Instruction, address, address_bytes  # noqa: E402
from crust_sdk.programs import Build  # noqa: E402
from crust_sdk.vm import LocalVm  # noqa: E402
from resolve import CORE, IDENTITY, asset_signer, identity_record, resolve  # noqa: E402
from solders.pubkey import Pubkey  # noqa: E402

CORE_REFUSES = "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d failed: custom program error: 0x1a"  # NoApprovals
SOL, SUPPLY, SYSTEM = 10**9, 10**15, "1" * 32
BASE_SOL, BASE_TOKENS = 30 * SOL, 73 * 10**12


def h(text):
    return address(hashlib.sha256(text.encode()).digest())


class Walk:
    def __init__(self, build):
        self.vm, self.rows = LocalVm(build), []
        self.app = self.vm.app

    def step(self, group, what, *instructions, want=None):
        """`want` is None for success, or part of the reason it must be refused."""
        r = self.vm.send(*instructions)
        if want == CORE_REFUSES:        # Core must say no itself, before Revelation is ever called
            right = not r.ok and CORE_REFUSES in " ".join(r.logs) and f"{self.app.program_id} invoke" not in " ".join(r.logs)
        else:
            # Under Core the failing instruction is Core's, so take the code from our own program's log line.
            ours = re.search(rf"{self.app.program_id} failed: custom program error: 0x([0-9a-f]+)", " ".join(r.logs))
            right = r.ok if want is None else bool(ours) and want in self.app.explain(int(ours[1], 16))
        assert right, f"{what}: {r.error}\n" + "\n".join(r.logs)
        self.rows.append({"group": group, "step": what, "result": "ok" if r.ok else f"refused: {want}", "compute_units": r.units})
        return r

    def mint(self, name, supply=SUPPLY, frozen_by=None, minted_by=None):
        option = lambda k: struct.pack("<I", 1) + address_bytes(k) if k else bytes(36)
        self.vm._put(self.vm.address(name), 1_461_600, option(minted_by) + struct.pack("<QBB", supply, 6, 1) + option(frozen_by),
                     TOKEN_PROGRAM)
        return self.vm.address(name)

    def register(self, name, authority, payer, asset):
        agent = self.vm.address(name)
        return agent, [self.app.create("Agent", agent, payer=payer), self.app.instruction(
            "register", {"agent": agent, "authority": authority}, {"asset": asset, "profile": h("profile.json")})]

    def job(self, name, agent, client, price):
        job = self.vm.address(name)
        return job, [self.app.create("Job", job, payer=client), self.app.instruction(
            "post_job", {"job": job, "agent": agent, "client": client}, {"task": h(name), "price": price})]


def service(w):
    """Registry, treasury and jobs, for an agent whose authority is a plain wallet."""
    vm, ix, s = w.vm, w.app.instruction, lambda *a, **k: w.step("service", *a, **k)
    owner, op, client, thief, shop = (vm.wallet(n, 100 * SOL) for n in ("owner", "operator", "client", "thief", "shop"))
    agent, steps = w.register("agent", owner, owner, h("asset"))
    s("register an agent", *steps)
    s("a stranger edits the profile", ix("publish", {"agent": agent, "authority": thief}, {"profile": h("x"), "evidence": h("x")}),
      want="authority == agent.authority")
    s("publish a proof receipt", ix("publish", {"agent": agent, "authority": owner}, {"profile": h("v2"), "evidence": h("receipt")}))
    s("a stranger names an operator", ix("set_operator", {"agent": agent, "authority": thief}, {"operator": thief, "allowance": SOL}),
      want="authority == agent.authority")
    s("name an operator with a 0.5 SOL budget",
      ix("set_operator", {"agent": agent, "authority": owner}, {"operator": op, "allowance": SOL // 2}))

    job, steps = w.job("job", agent, client, 2 * SOL)
    s("a client posts a 2 SOL job", *steps)
    accept = ix("accept", {"job": job, "agent": agent, "client": client}, {})
    s("accept before delivery", accept, want="job.stage == 1")
    s("a stranger cancels it", ix("cancel", {"job": job, "client": thief}, {}), want="job.client == client")
    s("a stranger delivers", ix("deliver", {"job": job, "agent": agent, "operator": thief}, {"result": h("r")}), want="operator == agent.operator")
    s("the operator delivers", ix("deliver", {"job": job, "agent": agent, "operator": op}, {"result": h("result")}))
    s("the operator swaps the result", ix("deliver", {"job": job, "agent": agent, "operator": op}, {"result": h("other")}), want="job.stage == 0")
    s("the client cancels after delivery", ix("cancel", {"job": job, "client": client}, {}), want="job.stage == 0")
    s("a stranger accepts", ix("accept", {"job": job, "agent": agent, "client": thief}, {}), want="job.client == client")
    other, steps = w.register("rival", thief, thief, h("asset"))
    s("a second record names the same asset (allowed, and resolves as unlinked)", *steps)
    s("the payment is pointed at another agent", ix("accept", {"job": job, "agent": other, "client": client}, {}), want="job.agent == agent.address")
    before = vm.lamports(agent)
    s("the client accepts and the agent is paid", accept)
    assert vm.lamports(agent) - before == 2 * SOL and vm.lamports(job) == 0
    s("the client accepts twice", accept, want="account")
    record = vm.read("Agent", agent)
    assert (record["jobs_paid"], record["earned"], record["version"]) == (1, 2 * SOL, 1)

    for name, act in (("job2", "cancel"), ("job3", "refund")):
        start = vm.lamports(client)
        job, steps = w.job(name, agent, client, SOL)
        s(f"post {name}", *steps)
        if act == "cancel":
            s("the client cancels an open job", ix("cancel", {"job": job, "client": client}, {}))
        else:
            s("deliver job3", ix("deliver", {"job": job, "agent": agent, "operator": op}, {"result": h("bad")}))
            s("the refund is pointed at a thief", ix("refund", {"job": job, "agent": agent, "authority": owner, "client": thief}, {}),
              want="client == job.client")
            s("the agent refunds delivered work", ix("refund", {"job": job, "agent": agent, "authority": owner, "client": client}, {}))
        assert vm.lamports(client) == start, "the client did not get everything back"

    spend = lambda who, n: ix("spend", {"agent": agent, "operator": who, "to": shop}, {"amount": n})
    s("the operator spends 0.4 SOL", spend(op, 4 * SOL // 10))
    s("the operator goes over budget", spend(op, 2 * SOL // 10), want="amount > 0 && amount <= agent.allowance")
    s("a stranger spends", spend(thief, 1), want="operator == agent.operator")
    s("pause the agent", ix("set_active", {"agent": agent, "authority": owner}, {"active": 0}))
    s("the operator spends while paused", spend(op, 1), want="agent.active == 1")
    s("a client posts to a paused agent", *w.job("job4", agent, client, SOL)[1], want="agent.active == 1")
    s("a stranger withdraws", ix("withdraw", {"agent": agent, "authority": thief}, {"amount": 1}), want="authority == agent.authority")
    s("the owner withdraws", ix("withdraw", {"agent": agent, "authority": owner}, {"amount": SOL}))
    short = vm.address("short job")
    create = w.app.create("Job", short, payer=client)
    lamports = int.from_bytes(create.data[4:12], "little")
    create = Instruction(create.program_id, create.accounts, create.data[:4] + struct.pack("<Q", lamports - 1) + create.data[12:])
    s("unpause", ix("set_active", {"agent": agent, "authority": owner}, {"active": 1}))
    s("a job account one lamport short of its rent", create, ix("post_job", {"job": short, "agent": agent, "client": client},
      {"task": h("t"), "price": SOL}), want="job.lamports >= job_rent()")


def token(w, agent, authority, group, wrap=lambda i: i, trades=2000):
    """One curve: launch, attacks, then random trades against an independent integer model."""
    vm, ix, s = w.vm, w.app.instruction, lambda *a, **k: w.step(group, *a, **k)
    p, protocol = group, vm.wallet(group + "protocol")
    payer = vm.wallet(p + "launcher")

    def launch(coin, tag, amount=SUPPLY):
        curve = vm.address(p + tag)
        held = vm.tokens(p + tag + "held", authority, amount, mint=coin)
        vault = vm.tokens(p + tag + "vault", w.app.authority(curve), mint=coin)
        go = ix("launch", {"curve": curve, "agent": agent, "authority": authority, "coin": vm.address(coin), "from": held, "vault": vault},
                {"protocol": protocol})
        return curve, vault, [w.app.create("Curve", curve, payer=payer), wrap(go)]

    w.mint(p + "minty", minted_by=payer)
    s("launch a mint that can still grow", *launch(p + "minty", "c1")[2], want="account")
    w.mint(p + "freezy", frozen_by=payer)
    s("launch a mint that can be frozen", *launch(p + "freezy", "c2")[2], want="account")
    w.mint(p + "small", supply=SUPPLY - 1)
    s("launch less than the full supply", *launch(p + "small", "c3")[2], want="coin.supply == supply()")
    coin = p + "coin"
    w.mint(coin)
    curve, vault, steps = launch(coin, "curve")
    s("launch the agent's token", *steps)
    w.mint(p + "second")
    s("launch a second token for the same agent", *launch(p + "second", "c4")[2], want="agent.launched == 0")
    assert vm.read("Agent", agent)["mint"] == vm.address(coin)

    who = [vm.wallet(f"{p}trader{i}", 2000 * SOL) for i in range(4)]
    bags = [vm.tokens(f"{p}bag{i}", t, mint=coin) for i, t in enumerate(who)]
    wrong = vm.tokens(p + "fake vault", w.app.authority(curve), SUPPLY, mint=coin)
    trade = lambda act, i, n, least=0, v=vault: ix(act, {"curve": curve, "vault": v, **(
        {"buyer": who[i], "to": bags[i]} if act == "buy" else {"seller": who[i], "from": bags[i]})}, {"amount": n, "minimum": least})
    s("buy 1 SOL", trade("buy", 0, SOL))
    s("buy from a fake vault", trade("buy", 1, SOL, v=wrong), want="vault.address == curve.vault")
    s("buy with a minimum above the quote", trade("buy", 1, SOL, 10**15), want="out > 0 && out >= minimum")
    s("sell more than was ever sold", trade("sell", 0, SUPPLY), want="amount > 0 && amount <= supply() - curve.left")
    s("sell everything back", trade("sell", 0, vm.token_amount(bags[0])))

    row = vm.read("Curve", curve)
    sol, left, fees = row["sol"], row["left"], row["agent_fees"]
    rng, done, refused, units = random.Random(592), 0, 0, {"buy": [], "sell": []}
    for _ in range(trades):
        i, act = rng.randrange(4), rng.choice(("buy", "sell"))
        held = vm.token_amount(bags[i])
        if act == "buy":
            n = rng.choice((rng.randrange(0, 400), rng.randrange(1, 60 * SOL)))
            fee, net = n // 200, n - 2 * (n // 200)
            out = net * (BASE_TOKENS + left) // (BASE_SOL + sol + net)
            ok, new = 0 < out <= left, (sol + net, left - out)
        else:
            n = held if rng.random() < .1 else rng.randrange(0, max(held, 1) + 2)
            gross = n * (BASE_SOL + sol) // (BASE_TOKENS + left + n)
            fee = gross // 200
            out = gross - 2 * fee
            ok, new = 0 < n <= held and out > 0, (sol - gross, left + n)
        cash = vm.lamports(who[i])
        r = vm.send(trade(act, i, n))
        if act == "buy" and n > cash:
            ok = False
        assert r.ok == ok, (act, n, r.error)
        if not ok:
            refused += 1
            continue
        (sol, left), fees, done = new, fees + fee, done + 1
        units[act].append(r.units)
        got = (vm.token_amount(bags[i]) - held, cash - vm.lamports(who[i])) if act == "buy" else (vm.lamports(who[i]) - cash, held - vm.token_amount(bags[i]))
        assert got == (out, n), (act, n, got, out)
    row = vm.read("Curve", curve)
    assert (row["sol"], row["left"], row["agent_fees"], row["protocol_fees"]) == (sol, left, fees, fees)
    assert sum(map(vm.token_amount, bags)) + vm.token_amount(vault) == SUPPLY
    # Everyone leaves: every holder can sell every token, whatever the order.
    for i in rng.sample(range(4), 4):
        n = vm.token_amount(bags[i])
        if n * (BASE_SOL + sol) // (BASE_TOKENS + left + n) > 0:
            s(f"exit: trader {i} sells everything", trade("sell", i, n))
            row = vm.read("Curve", curve)
            sol, left = row["sol"], row["left"]
    before, record = vm.lamports(agent), vm.read("Agent", agent)
    owed = vm.read("Curve", curve)["agent_fees"]
    rival = vm.address("rival")
    if vm.lamports(rival):
        s("fees are pointed at another agent", ix("claim_agent_fees", {"curve": curve, "agent": rival}, {}), want="agent.address == curve.agent")
    s("anyone pushes the agent's fees to its treasury", ix("claim_agent_fees", {"curve": curve, "agent": agent}, {}))
    assert vm.lamports(agent) - before == owed and vm.read("Agent", agent)["earned"] == record["earned"]
    s("the protocol's fees go to its wallet", ix("claim_protocol_fees", {"curve": curve, "protocol": protocol}, {}))
    median = lambda a: sorted(a)[len(a) // 2]
    return {"random_trades": trades, "accepted": done, "refused": refused, "differences": 0,
            "median_compute_units": {k: median(v) for k, v in units.items()}}


def metaplex(w, folder):
    """The same program, driven through MPL Core's `execute` by whoever holds the NFT."""
    from solders.litesvm import LiteSVM  # noqa: F401  (a clear error here if the VM is missing)
    vm, s = w.vm, lambda *a, **k: w.step("metaplex", *a, **k)
    core, ident = str(CORE), str(IDENTITY)
    hashes = {}
    for name, key in (("core", CORE), ("identity", IDENTITY)):
        elf = (folder / f"{name}.so").read_bytes()
        vm._vm.add_program(key, elf)
        hashes[name] = {"program": str(key), "sha256": hashlib.sha256(elf).hexdigest()}
    alice, bob, op, thief, client = (vm.wallet("mpl " + n, 100 * SOL) for n in ("alice", "bob", "operator", "thief", "client"))
    asset = vm.address("mpl asset")
    pk = Pubkey.from_string(asset)
    signer, record = str(asset_signer(pk)), str(identity_record(pk))
    m, text = AccountMeta, lambda t: struct.pack("<I", len(t)) + t.encode()
    none = m(core, False, False)                    # Metaplex's way to leave out an optional account

    def execute(who, inner):
        """What a wallet sends so that the asset's signer signs `inner`."""
        metas = tuple(m(a.address, a.signer and a.address != signer, a.writable) for a in inner.accounts)
        return Instruction(core, (m(asset, False, True), none, m(signer, False, False), m(who, True, True), m(who, True, False),
                                  m(SYSTEM, False, False), m(inner.program_id, False, False)) + metas,
                           b"\x1f" + struct.pack("<I", len(inner.data)) + inner.data)

    transfer = lambda a, b: Instruction(core, (m(asset, False, True), none, m(a, True, True), m(a, True, False), m(b, False, False),
                                               m(SYSTEM, False, False), none), b"\x0e\0")
    s("Metaplex Core creates the agent NFT for Alice", Instruction(core, (
        m(asset, True, True), none, none, m(alice, True, True), m(alice, False, False), none, m(SYSTEM, False, False), none),
        b"\x14\0" + text("Revelation test agent") + text("https://example.invalid/agent.json") + b"\0\0"))
    s("Metaplex registers its identity", Instruction(ident, (
        m(record, False, True), m(asset, False, True), m(ident, False, False), m(alice, True, True), m(ident, False, False),
        m(core, False, False), m(SYSTEM, False, False)), bytes(8) + text("https://example.invalid/agent.json")))

    agent, steps = w.register("mpl agent", signer, alice, asset)
    s("a thief registers through Alice's NFT", steps[0], execute(thief, steps[1]), want=CORE_REFUSES)
    s("Alice registers in Revelation, signed by the NFT", steps[0], execute(alice, steps[1]))
    fake, fakes = w.register("mpl fake", thief, thief, asset)
    s("a thief makes a record that names the same NFT", *fakes)

    def look(key):
        a, i = (vm._vm.get_account(Pubkey.from_string(k)) for k in (asset, record))
        return resolve(vm.read("Agent", key), str(a.owner), bytes(a.data), str(i.owner), bytes(i.data))
    assert look(agent).linked and look(agent).owner == alice
    assert not look(fake).linked

    ix = w.app.instruction
    name_op = lambda who, n: execute(who, ix("set_operator", {"agent": agent, "authority": signer}, {"operator": op, "allowance": n}))
    s("Alice names an operator", name_op(alice, SOL))
    job, steps = w.job("mpl job", agent, client, 3 * SOL)
    s("a client posts a job", *steps)
    s("the operator delivers", ix("deliver", {"job": job, "agent": agent, "operator": op}, {"result": h("mpl result")}))
    s("the client accepts", ix("accept", {"job": job, "agent": agent, "client": client}, {}))
    trades = token(w, agent, signer, "metaplex token", wrap=lambda i: execute(alice, i), trades=200)

    s("Alice sells the NFT to Bob", transfer(alice, bob))
    assert look(agent).owner == bob
    s("Alice tries to raise the budget after the sale", name_op(alice, 50 * SOL), want=CORE_REFUSES)
    spend = lambda n: ix("spend", {"agent": agent, "operator": op, "to": thief}, {"amount": n})
    s("KNOWN GAP: Alice's operator still spends until Bob replaces it", spend(SOL // 10))
    s("Bob clears the operator", execute(bob, ix("set_operator", {"agent": agent, "authority": signer}, {"operator": bob, "allowance": 0})))
    s("the old operator spends", spend(1), want="operator == agent.operator")
    before = vm.lamports(signer)
    take = ix("withdraw", {"agent": agent, "authority": signer}, {"amount": 2 * SOL})
    s("Alice withdraws the treasury", execute(alice, take), want=CORE_REFUSES)
    s("Bob withdraws to the NFT's own wallet", execute(bob, take))
    assert vm.lamports(signer) - before == 2 * SOL
    return hashes, trades


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--build", type=Path, default=Path("build"))
    ask.add_argument("--metaplex", type=Path)
    ask.add_argument("--out", type=Path)
    a = ask.parse_args()
    elf = (a.build / "revelation.so").read_bytes()
    receipt = json.loads((a.build / "revelation.proof.json").read_text())
    assert receipt["elf_sha256"] == hashlib.sha256(elf).hexdigest(), "the proof is for other bytes"
    build = Build("revelation", (HERE / "revelation.crust").read_text(), elf, json.loads((a.build / "revelation.idl.json").read_text()), receipt=receipt)
    w = Walk(build)
    service(w)
    result = {"schema": "crust/revelation-walk/v1", "program_sha256": hashlib.sha256(elf).hexdigest(),
              "source_sha256": hashlib.sha256((HERE / "revelation.crust").read_bytes()).hexdigest(),
              "curve": token(w, w.vm.address("agent"), w.vm.address("owner"), "token")}
    if a.metaplex:
        result["metaplex_programs"], result["curve_under_metaplex"] = metaplex(w, a.metaplex)
    passed = sum(r["result"] == "ok" for r in w.rows)
    result |= {"steps_passed": passed, "attacks_refused": len(w.rows) - passed, "steps": w.rows,
               "evidence_level": "local LiteSVM execution, no network and no real funds"}
    if a.out:
        a.out.write_text(json.dumps(result, indent=1) + "\n")
    print(f"{passed} steps passed, {len(w.rows) - passed} attacks refused" + ("" if a.metaplex else " (Metaplex part skipped)"))
    print(json.dumps({k: v for k, v in result.items() if k.startswith("curve")}))


if __name__ == "__main__":
    main()
