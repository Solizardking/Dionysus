#!/usr/bin/env python3
"""Run the Crust AMM Arena candidate over the frozen corpus in a local
LiteSVM and gate every call against the independent integer oracle.

The harness mirrors the upstream runner's protocol (full signed
transactions, compute units from transaction metadata, the same
log-cost accounting rule) in the runtime available on this machine:
LiteSVM as bundled with solders 0.29.0 — the repo's pinned replay
dependency — with mainnet features. That is a common local VM for the
correctness gate; it is NOT the frozen LiteSVM 0.18.4 of the upstream
protocol, so the numbers recorded here are labelled with this runtime
and are not the upstream matched-runtime cell.

For every corpus call the gate compares success/failure, the custom
error code, the sol_log_64 numbers line and the full 24-byte post-state
against benchmarks/amm-arena/oracle.py. Boundary fixtures then probe
the entrypoint check order and refusal paths with crafted accounts.

No network, no keys beyond a fixed local payer seed, no deploy:
synthetic fixtures only.

usage: replay.py [--receipt PATH] [--elf-out PATH]
"""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import oracle  # noqa: E402
from compiler.sbpf_arena_amm import compile_arena_amm  # noqa: E402

SOURCE = ROOT / "native" / "examples" / "arena_amm.crust"
MASK64 = (1 << 64) - 1


def _custom_code(failed):
    try:
        err = failed.err()
    except TypeError:
        err = failed.err
    m = re.search(r"Custom\((\d+)\)", str(err))
    return int(m.group(1)) if m else None


def _meta(result):
    meta = result.meta() if callable(getattr(result, "meta", None)) else result
    return meta


def _units(meta):
    u = meta.compute_units_consumed
    return u() if callable(u) else u


def _logs(meta):
    logs = meta.logs
    return logs() if callable(logs) else logs


def log_cu(logs):
    """The upstream runner's accounting rule: each `Program log:` line
    costs 100 if it is a sol_log_64 numbers line (starts with 0x), else
    the larger of 100 and the message length."""
    total = 0
    for line in logs:
        if line.startswith("Program log: "):
            m = line[len("Program log: "):]
            total += 100 if m.startswith("0x") else max(100, len(m))
    return total


def numbers_of(logs):
    """Parse the first sol_log_64 numbers line into a tuple of ints."""
    for line in logs:
        if line.startswith("Program log: 0x"):
            return tuple(int(h, 16) for h in re.findall(r"0x[0-9a-fA-F]+", line))
    return None


class Harness:
    def __init__(self, image):
        from solders.account import Account
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey

        self.Account = Account
        self.vm = LiteSVM().with_mainnet_features()
        self.payer = Keypair.from_seed(bytes(range(32)))
        self.vm.airdrop(self.payer.pubkey(), 10**12)
        self.pid = Pubkey.from_bytes(bytes([0xA0]) * 32)
        self.vm.add_program(self.pid, image)
        self.pool = Pubkey.from_bytes(bytes([7]) * 32)
        self.other = Pubkey.from_bytes(bytes([8]) * 32)

    def rent(self, n):
        return self.vm.minimum_balance_for_rent_exemption(n)

    def set_pool(self, data, owner=None, key=None):
        self.vm.set_account(key or self.pool,
                            self.Account(self.rent(len(data)), data,
                                         owner or self.pid))

    def state(self, key=None):
        data = bytes(self.vm.get_account(key or self.pool).data)
        return struct.unpack("<3Q", data[:24]) if len(data) >= 24 else data

    def call(self, tag, a, b, key=None, writable=True, extra_metas=(),
             data_override=None, metas_override=None):
        from solders.instruction import AccountMeta, Instruction
        from solders.transaction import Transaction
        from solders.transaction_metadata import TransactionMetadata

        key = key or self.pool
        if metas_override is not None:
            metas = metas_override
        else:
            metas = [AccountMeta(key, False, writable), *extra_metas]
        data = data_override if data_override is not None \
            else struct.pack("<3Q", tag, a, b)
        self.vm.expire_blockhash()
        ix = Instruction(self.pid, data, metas)
        tx = Transaction.new_signed_with_payer(
            [ix], self.payer.pubkey(), [self.payer], self.vm.latest_blockhash())
        r = self.vm.send_transaction(tx)
        ok = isinstance(r, TransactionMetadata)
        meta = r if ok else _meta(r)
        logs = list(_logs(meta))
        return {"ok": ok,
                "code": None if ok else _custom_code(r),
                "cu": _units(meta),
                "logs": logs,
                "log_cu": log_cu(logs),
                "numbers": numbers_of(logs)}


def stats(xs):
    s = sorted(xs)
    n = len(s)
    if not n:
        return {}
    mid = n // 2
    median = s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2
    return {"count": n, "mean": round(sum(s) / n, 4), "median": median,
            "min": s[0], "p95": s[min(n - 1, int(round(0.95 * (n - 1))))],
            "max": s[-1]}


def run(receipt_path=None, elf_out=None):
    from solders import __version__ as solders_version

    source = SOURCE.read_text(encoding="utf-8")
    image = compile_arena_amm(source)
    if elf_out:
        Path(elf_out).write_bytes(image)
    h = Harness(image)
    failures = []

    # ---- frozen corpus -----------------------------------------------------
    h.set_pool(bytes(24))
    records = []
    swap_cu, swap_acct = [], []
    init_cu = None
    for want in oracle.corpus():
        got = h.call(want["tag"], want["a"], want["b"])
        state = h.state()
        passed = (got["ok"] == (want["code"] == 0)
                  and got["code"] == (None if want["code"] == 0 else want["code"])
                  and got["numbers"] == want["numbers"]
                  and tuple(state) == tuple(want["state"]))
        if want["name"] == "init":
            init_cu = got["cu"]
        if want["name"].startswith("swap ") and want["name"] != "swap before init":
            swap_cu.append(got["cu"])
            swap_acct.append(got["cu"] - got["log_cu"])
        records.append({"name": want["name"], "tag": want["tag"],
                        "a": want["a"], "b": want["b"], "ok": got["ok"],
                        "code": got["code"], "cu": got["cu"],
                        "log_cu": got["log_cu"], "numbers": got["numbers"],
                        "state": list(state), "pass": passed})
        if not passed:
            failures.append(
                f"corpus {want['name']}: got ok={got['ok']} code={got['code']} "
                f"numbers={got['numbers']} state={state}; want code={want['code']} "
                f"numbers={want['numbers']} state={want['state']}")

    # ---- boundary fixtures ---------------------------------------------------
    from solders.instruction import AccountMeta

    def fixture(name, setup, call_kwargs, expect_code=None, expect_abort=False,
                expect_state=None):
        setup()
        got = h.call(**call_kwargs)
        if expect_abort:
            passed = not got["ok"] and got["code"] is None
            want_desc = "abort"
        else:
            passed = got["code"] == (None if expect_code == 0 else expect_code) \
                and got["ok"] == (expect_code == 0)
            want_desc = f"code={expect_code}"
        if expect_state is not None:
            passed = passed and tuple(h.state()) == tuple(expect_state)
        records.append({"name": f"fixture: {name}", "ok": got["ok"],
                        "code": got["code"], "cu": got["cu"],
                        "numbers": got["numbers"], "pass": passed})
        if not passed:
            failures.append(f"fixture {name}: got ok={got['ok']} "
                            f"code={got['code']}; want {want_desc}")

    def fresh(data=bytes(24), owner=None):
        return lambda: h.set_pool(data, owner=owner)

    def via_oracle(state, tag, a, b):
        try:
            code, new_state, _ = oracle.process(state, tag, a, b)
            return {"expect_code": code, "expect_state": new_state}
        except oracle.Abort:
            return {"expect_abort": True, "expect_state": state}

    fixture("wrong owner", fresh(owner=h.other),
            {"tag": 0, "a": 1, "b": 1}, expect_code=oracle.NOT_OWNED)
    fixture("read-only pool", fresh(),
            {"tag": 0, "a": 1, "b": 1, "writable": False},
            expect_code=oracle.BAD_INPUT)
    fixture("two accounts", fresh(),
            {"tag": 0, "a": 1, "b": 1,
             "extra_metas": [AccountMeta(h.other, False, True)]},
            expect_code=oracle.BAD_INPUT)
    fixture("zero accounts", fresh(),
            {"tag": 0, "a": 1, "b": 1, "metas_override": []},
            expect_code=oracle.BAD_INPUT)
    fixture("short instruction", fresh(),
            {"tag": 0, "a": 1, "b": 1, "data_override": struct.pack("<2Q", 0, 1)},
            expect_code=oracle.BAD_INPUT)
    fixture("long instruction", fresh(),
            {"tag": 0, "a": 1, "b": 1,
             "data_override": struct.pack("<4Q", 0, 1, 1, 0)},
            expect_code=oracle.BAD_INPUT)
    fixture("short pool data", fresh(bytes(16)),
            {"tag": 0, "a": 1, "b": 1}, expect_code=oracle.BAD_INPUT)
    fixture("pool data 25 bytes", fresh(bytes(25)),
            {"tag": 0, "a": 1000, "b": 2000},
            **via_oracle((0, 0, 0), 0, 1000, 2000))
    fixture("pool data 32 bytes", fresh(bytes(32)),
            {"tag": 0, "a": 1000, "b": 2000},
            **via_oracle((0, 0, 0), 0, 1000, 2000))
    fixture("unknown tag, no pool", fresh(),
            {"tag": 7, "a": 1, "b": 1}, **via_oracle((0, 0, 0), 7, 1, 1))
    fixture("swap y before init", fresh(),
            {"tag": 2, "a": 10, "b": 0}, **via_oracle((0, 0, 0), 2, 10, 0))
    fixture("init with a = 0", fresh(),
            {"tag": 0, "a": 0, "b": 5}, **via_oracle((0, 0, 0), 0, 0, 5))
    fixture("init with b = 0", fresh(),
            {"tag": 0, "a": 5, "b": 0}, **via_oracle((0, 0, 0), 0, 5, 0))
    live = struct.pack("<3Q", 1, 100, 200)
    fixture("unknown tag, live pool", fresh(live),
            {"tag": 7, "a": 1, "b": 1}, **via_oracle((1, 100, 200), 7, 1, 1))
    tiny = struct.pack("<3Q", 1, 5, 5)
    fixture("quote rounds to zero", fresh(tiny),
            {"tag": 1, "a": 1, "b": 0}, **via_oracle((1, 5, 5), 1, 1, 0))
    mid = struct.pack("<3Q", 1, 100, 100)
    fixture("min_out equal to quote", fresh(mid),
            {"tag": 1, "a": 10, "b": 9}, **via_oracle((1, 100, 100), 1, 10, 9))
    fixture("min_out one above quote", fresh(mid),
            {"tag": 1, "a": 10, "b": 10}, **via_oracle((1, 100, 100), 1, 10, 10))
    big = struct.pack("<3Q", 1, 10**12, 5 * 10**12)
    fixture("u64max amount aborts", fresh(big),
            {"tag": 1, "a": MASK64, "b": 0},
            **via_oracle((1, 10**12, 5 * 10**12), 1, MASK64, 0))
    odd = struct.pack("<3Q", 7, 0, 0)
    fixture("nonzero flag is initialized", fresh(odd),
            {"tag": 0, "a": 1, "b": 1}, **via_oracle((7, 0, 0), 0, 1, 1))

    corpus_records = [r for r in records if not r["name"].startswith("fixture:")]
    fixture_records = [r for r in records if r["name"].startswith("fixture:")]
    mean_cu = round(sum(swap_cu) / len(swap_cu)) if swap_cu else 0
    mean_log = round(sum(r["log_cu"] for r in corpus_records
                         if r["name"].startswith("swap ")
                         and r["name"] != "swap before init") / len(swap_cu)) \
        if swap_cu else 0
    receipt = {
        "schema": "crust/amm-arena-replay/v1",
        "scope": "offline synthetic replay; no deploy, no network, no real accounts",
        "runtime": {
            "vm": "LiteSVM (solders bundled core), mainnet features",
            "solders_version": solders_version,
            "frozen_protocol_runtime": "LiteSVM 0.18.4 (upstream runner) — "
                                       "not available on this machine; this "
                                       "receipt is not the matched-runtime cell",
        },
        "candidate": {
            "implementation": "Crust (native, sbpf-arena-amm)",
            "source": "native/examples/arena_amm.crust",
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "elf_bytes": len(image),
            "elf_sha256": hashlib.sha256(image).hexdigest(),
        },
        "corpus": {
            "calls": len(corpus_records),
            "passed": sum(r["pass"] for r in corpus_records),
            "sha256": hashlib.sha256(json.dumps(
                [{k: c[k] for k in ("name", "tag", "a", "b")}
                 for c in oracle.corpus()], sort_keys=True).encode()).hexdigest(),
        },
        "fixtures": {
            "calls": len(fixture_records),
            "passed": sum(r["pass"] for r in fixture_records),
        },
        "measurements": {
            "init_cu": init_cu,
            "swap_cu": stats(swap_cu),
            "swap_cu_without_log_syscalls": stats(swap_acct),
            "upstream_shaped_row": {
                "program": "amm",
                "implementation": "Crust (native, sbpf-arena-amm)",
                "key": "crust",
                "size": len(image),
                "cu": mean_cu,
                "log_syscall_cu": mean_log,
                "cu_without_log_syscalls": mean_cu - mean_log,
                "init_cu": init_cu,
                "swap_cu_min": min(swap_cu) if swap_cu else None,
                "swap_cu_max": max(swap_cu) if swap_cu else None,
                "runtime_note": "measured in the local VM above, not LiteSVM 0.18.4",
            },
        },
        "records": records,
        "failures": failures,
        "all_pass": not failures,
    }
    if receipt_path:
        Path(receipt_path).write_text(json.dumps(receipt, indent=1) + "\n",
                                      encoding="utf-8")
    return receipt


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--receipt", type=Path)
    p.add_argument("--elf-out", type=Path)
    args = p.parse_args()
    receipt = run(args.receipt, args.elf_out)
    m = receipt["measurements"]
    print(f"corpus: {receipt['corpus']['passed']}/{receipt['corpus']['calls']} passed; "
          f"fixtures: {receipt['fixtures']['passed']}/{receipt['fixtures']['calls']} passed")
    print(f"elf: {receipt['candidate']['elf_bytes']} bytes "
          f"sha256 {receipt['candidate']['elf_sha256'][:16]}…")
    print(f"swap CU (local VM): mean {m['swap_cu'].get('mean')} "
          f"min {m['swap_cu'].get('min')} max {m['swap_cu'].get('max')}; "
          f"without log syscalls: mean {m['swap_cu_without_log_syscalls'].get('mean')}; "
          f"init {m['init_cu']} CU")
    for f in receipt["failures"]:
        print("FAIL:", f)
    if receipt["failures"]:
        raise SystemExit(1)
    print("OK: candidate agrees with the oracle on every gated call")


if __name__ == "__main__":
    main()
