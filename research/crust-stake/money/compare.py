"""Run the same operations on the Crust model and on the Stake Program deployed on Solana mainnet.

    python3 research/crust-stake/money/compare.py --build BUILD [--program stake.so] [--out FILE]

Both programs start from the same amounts and owners. Each must accept or refuse, and accepted runs must
leave the same SOL and the same delegated stake in every account. All of it runs in a local VM. Without
--program, the deployed program is read from mainnet (read-only) and must match the pinned hash.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import random
import struct
import sys
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "sdk/python"))
from crust_sdk.app import AccountMeta, Instruction, address, address_bytes  # noqa: E402
from crust_sdk.programs import Build, build as crust_build  # noqa: E402
from crust_sdk.vm import LocalVm  # noqa: E402
from solders.pubkey import Pubkey  # noqa: E402

STAKE = "Stake11111111111111111111111111111111111111"
CLOCK, HISTORY = "SysvarC1ock11111111111111111111111111111111", "SysvarStakeHistory1111111111111111111111111"
PIN = "3d2d39c596ce8be2d47816b4ee5db9fc759d80fde54b08c930ad0b6daed64c2c"
RESERVE, LEAST, SOL, FOREVER = 2_282_880, 10**9, 10**9, 2**64 - 1


def deployed():
    def read(key):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo", "params": [key, {"encoding": "base64"}]})
        ask = urllib.request.Request("https://api.mainnet-beta.solana.com", body.encode(), {"content-type": "application/json"})
        for wait in (5, 15, 30, 60, None):
            try:
                with urllib.request.urlopen(ask, timeout=60) as answer:
                    return base64.b64decode(json.load(answer)["result"]["value"]["data"][0])
            except urllib.error.HTTPError as error:
                if error.code != 429 or wait is None:
                    raise
                time.sleep(wait)
    return read(address(read(STAKE)[4:36]))[45:]


class Pair:
    """The two programs side by side, with one account of each kind for every name."""

    def __init__(self, build, elf):
        self.vm = LocalVm(build)
        self.vm._vm.add_program(Pubkey.from_string(STAKE), elf)
        self.ix = self.vm.app.instruction
        self.tag = bytes(next(a for a in build.idl["accounts"] if a["name"] == "Stake")["discriminator"])
        self.who = {n: self.vm.wallet(n) for n in ("staker", "withdrawer", "thief")}
        self.voters = [self.vm.address("voter a"), self.vm.address("voter b")]
        self.names = {k: (self.vm.address("crust " + k), self.vm.address("real " + k)) for k in ("source", "dest")}
        self.to = {side: self.vm.wallet("to " + side) for side in ("crust", "real")}

    def put(self, name, sol, stake, voter=0, owner="withdrawer", empty=False, stale=False):
        """Fully active when stake > 0. The real program treats activation epoch 2^64-1 as active at once."""
        mine, real = self.names[name]
        staker, withdrawer = address_bytes(self.who["staker"]), address_bytes(self.who[owner])
        v = address_bytes(self.voters[voter]) if stake else bytes(32)
        credits = 7 if stake else 0
        # `deactivate` leaves the old voter in the model's account, so an undelegated one may still name it.
        kept = v if stake else address_bytes(self.voters[voter]) if stale else v
        body = bytes(120) if empty else self.tag + staker + withdrawer + kept + struct.pack("<QQ", stake, 7 if stale else credits)
        self.vm._put(mine, sol, body.ljust(120, b"\0"), self.vm.app.program_id)
        meta = struct.pack("<Q", RESERVE) + staker + withdrawer + struct.pack("<qQ", 0, 0) + bytes(32)
        data = (bytes(4) if empty else struct.pack("<I", 1) + meta if not stake else
                struct.pack("<I", 2) + meta + v + struct.pack("<QQQQQ", stake, FOREVER, FOREVER, 0, credits))
        self.vm._put(real, sol, data.ljust(200, b"\0"), STAKE)

    def look(self, name):
        out = []
        for side, key in enumerate(self.names[name]):
            data, sol = self.vm.data(key), self.vm.lamports(key)
            if not sol or not any(data):
                out.append((sol, None))
            elif side == 0:
                f = self.vm.app.decode("Stake", data)
                out.append((sol, f["stake"], f["staker"], f["withdrawer"], f["voter"] if f["stake"] else None))
            else:
                kind, stake = struct.unpack_from("<I", data)[0], struct.unpack_from("<Q", data, 156)[0]
                stake = stake if kind == 2 else 0
                out.append((sol, stake, address(data[12:44]), address(data[44:76]), address(data[124:156]) if stake else None))
        return out

    def real(self, number, value, *accounts):
        data = struct.pack("<I", number) + (b"" if value is None else struct.pack("<Q", value))
        return Instruction(STAKE, tuple(AccountMeta(*a) for a in accounts), data)

    def run(self, op, amount, signer="staker"):
        (cs, rs), (cd, rd), who = self.names["source"], self.names["dest"], self.who[signer]
        R, W, sign = (False, False), (False, True), (who, True, False)
        sysvars = ((CLOCK, *R), (HISTORY, *R))
        if op == "split":
            mine = self.ix("split", {"source": cs, "dest": cd, "staker": who}, {"amount": amount})
            real = self.real(3, amount, (rs, *W), (rd, *W), sign)
        elif op == "merge":
            mine = self.ix("merge", {"dest": cd, "source": cs, "staker": who}, {})
            real = self.real(7, None, (rd, *W), (rs, *W), *sysvars, sign)
        elif op in ("move_stake", "move_lamports"):
            mine = self.ix(op, {"source": cs, "dest": cd, "staker": who}, {"amount": amount})
            real = self.real(16 if op == "move_stake" else 17, amount, (rs, *W), (rd, *W), sign)
        else:
            full = amount == self.vm.lamports(cs)       # the real program closes the account on a full withdrawal
            mine = self.ix("withdraw_all" if full else "withdraw", {"position": cs, "withdrawer": who, "to": self.to["crust"]},
                           {} if full else {"amount": amount})
            real = self.real(4, amount, (rs, *W), (self.to["real"], *W), *sysvars, sign)
        paid = [self.vm.lamports(self.to[s]) for s in ("crust", "real")]
        a, b = self.vm.send(mine), self.vm.send(real)
        assert a.ok == b.ok, (op, amount, signer, a.error, b.error, b.logs)
        for name in ("source", "dest"):
            x, y = self.look(name)
            assert x == y, (op, amount, name, x, y)
        gained = [self.vm.lamports(self.to[s]) - p for s, p in zip(("crust", "real"), paid)]
        assert gained[0] == gained[1], (op, amount, gained)
        return a, b


def amounts(rng, sol, stake):
    """Mostly the edges, where the two programs would disagree if they could."""
    edge = rng.choice((0, LEAST, stake, stake - LEAST, sol, sol - RESERVE, sol - RESERVE - stake, RESERVE, sol // 2, stake // 2,
                       rng.randrange(1, sol + 2)))
    return max(0, edge + rng.choice((-1, 0, 0, 0, 1)))


OPS = ("split", "merge", "move_stake", "move_lamports", "withdraw")
MISTAKES = {
    "split": ("source.stake - amount >= least()", "source.stake - amount > least()"),
    "merge": ("(source.stake == 0) == (dest.stake == 0)", "source.stake == 0 || dest.stake > 0"),
    "move_stake": ("dest.stake > 0 || amount >= least()", "dest.stake > 0 || amount > least()"),
    "move_lamports": ("amount <= source.lamports - reserve()", "amount < source.lamports - reserve()"),
    "withdraw": ("amount <= position.lamports - reserve()", "amount < position.lamports - reserve()"),
}


def compare(pair, op, runs):
    rng = random.Random("stake:" + op)
    ok, units = 0, ([], [])
    for _ in range(runs):
        made = []
        for name in ("source", "dest"):
            stake = rng.choice((0, rng.randrange(LEAST, 50 * SOL), LEAST, 2 * LEAST))
            extra = rng.choice((0, 0, 1, rng.randrange(3 * SOL)))
            fresh = name == "dest" and op == "split"
            if fresh:
                stake, extra = 0, rng.choice((0, 0, extra))
            sol = RESERVE + stake + extra
            pair.put(name, sol, stake, voter=rng.random() < .15, owner="thief" if name == "dest" and rng.random() < .05 else "withdrawer",
                     empty=fresh, stale=rng.random() < .5)
            made.append((sol, stake))
        n = amounts(rng, *made[0])
        if op == "split" and n == made[0][0]:
            n -= 1                                  # a full split is not in the model
        signer = "thief" if rng.random() < .05 else "withdrawer" if op == "withdraw" else "staker"
        x, y = pair.run(op, n, signer)
        if x.ok:
            ok += 1
            units[0].append(x.units)
            units[1].append(y.units)
    median = lambda v: sorted(v)[len(v) // 2]
    return {"runs": runs, "both_accepted": ok, "both_refused": runs - ok, "differences": 0,
            "median_compute_units": {"crust_model": median(units[0]), "deployed_program": median(units[1])}}


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--build", type=Path, required=True)
    ask.add_argument("--program", type=Path)
    ask.add_argument("--runs", type=int, default=2000, help="for each operation")
    ask.add_argument("--out", type=Path)
    a = ask.parse_args()
    elf = a.program.read_bytes() if a.program else deployed()
    if hashlib.sha256(elf).hexdigest() != PIN:
        raise SystemExit("this is not the pinned Stake Program: review the new version first")
    mine = (a.build / "stake_money.so").read_bytes()
    receipt = json.loads((a.build / "stake_money.proof.json").read_text())
    source = (HERE / "stake_money.crust").read_text()
    assert receipt["elf_sha256"] == hashlib.sha256(mine).hexdigest(), "the proof is for other bytes"
    pair = Pair(Build("stake_money", source, mine, json.loads((a.build / "stake_money.idl.json").read_text()), receipt=receipt), elf)
    table = {op: compare(pair, op, a.runs) for op in OPS}
    for op, row in table.items():
        print(op, row)
    # A comparison that cannot fail proves nothing: plant one small mistake per operation and require it to be found.
    for op, (right, wrong) in MISTAKES.items():
        start = source.index(f"instruction {op}(")
        assert right in source[start:]
        broken = crust_build(source[:start] + source[start:].replace(right, wrong, 1))
        try:
            compare(Pair(broken, elf), op, a.runs)
        except AssertionError:
            continue
        raise SystemExit(f"the comparison missed a planted mistake in {op}")
    print(f"{len(MISTAKES)} of {len(MISTAKES)} planted mistakes found")
    if a.out:
        a.out.write_text(json.dumps({
            "schema": "crust/stake-money-compare/v1", "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "crust_elf_sha256": receipt["elf_sha256"], "stake_program": STAKE, "stake_program_sha256": PIN, "operations": table,
            "planted_mistakes_found": len(MISTAKES),
            "note": "The compute units are not a like-for-like speed test: the deployed program also reads clock, stake history and lockups.",
            "evidence_level": "local LiteSVM execution, no network and no real funds"}, indent=1) + "\n")


if __name__ == "__main__":
    main()
