#!/usr/bin/env python3
"""Read the track's devnet transactions and programs back from the chain.

    python3 research/quantum-olympics/replay/replay.py            compare with the saved result
    python3 research/quantum-olympics/replay/replay.py --write    save a new result

Read-only: no key, wallet or funds. It stops if the endpoint is not Solana devnet, and never tries
another network. Needs solders 0.29.0. For each transaction it checks
the Ed25519 signature over the bytes itself, and takes the outcome, cost and logs from the endpoint.
"""
import argparse
import base64
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAVED = HERE / "devnet-replay.json"
DEVNET = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
LOADER = "BPFLoaderUpgradeab1e11111111111111111111111"
USED = re.compile(r"Program (\w+) consumed (\d+) of \d+ compute units")


class Wrong(Exception):
    pass


def rpc(url, method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    problem = None
    for wait in (1, 3, 6, 10, 0):                        # the public endpoint limits how often you ask
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    url, body, {"content-type": "application/json"}), timeout=20) as r:
                answer = json.load(r)
            if "result" in answer:
                return answer["result"]
            problem = answer.get("error")
        except (OSError, ValueError) as exc:
            problem = exc
        time.sleep(wait)
    raise Wrong(f"{method} failed: {problem}")


def check_signature(wire, signature, builder):
    """A version 1 transaction ends with its signatures. All of these have one, by the builder."""
    from solders.pubkey import Pubkey
    from solders.signature import Signature
    if wire[0] != 0x81 or wire[1] != 1:
        raise Wrong("expected a version 1 transaction with one signature")
    sig = Signature.from_string(signature)
    if wire[-64:] != bytes(sig) or not sig.verify(Pubkey.from_string(builder), wire[:-64]):
        raise Wrong("the builder's signature does not verify")


def transaction(got, row, builder):
    wire, meta = base64.b64decode(got["transaction"][0]), got["meta"]
    check_signature(wire, row["signature"], builder)
    if meta["err"] is not None:
        raise Wrong("the transaction failed on chain")
    calls = {}
    for line in meta["logMessages"]:
        if m := USED.fullmatch(line):
            calls.setdefault(m[1], []).append(int(m[2]))
    return {"n": row["n"], "signature": row["signature"], "slot": got["slot"], "bytes": len(wire),
            "sha256": hashlib.sha256(wire).hexdigest(), "compute_units": meta["computeUnitsConsumed"],
            "programs": dict(sorted(calls.items()))}


def program(url, key):
    """The deployed bytes. The hash covers the whole allocation, including any zeros after the ELF."""
    value = rpc(url, "getAccountInfo", [key, {"encoding": "base64", "commitment": "finalized"}])["value"]
    if value is None or value["owner"] != LOADER:
        raise Wrong(f"{key} is not an upgradeable program")
    from solders.pubkey import Pubkey
    where = str(Pubkey.from_bytes(base64.b64decode(value["data"][0])[4:36]))
    held = rpc(url, "getAccountInfo", [where, {"encoding": "base64", "commitment": "finalized"}])["value"]
    if held is None:
        raise Wrong(f"{key} has been closed")
    data = base64.b64decode(held["data"][0])
    return {"bytes": len(data) - 45, "sha256": hashlib.sha256(data[45:]).hexdigest(),
            "deployed_slot": int.from_bytes(data[4:12], "little"), "upgradeable": data[12] == 1}


def replay(url, track):
    genesis = rpc(url, "getGenesisHash", [])
    if genesis != DEVNET:
        raise Wrong(f"this endpoint is not Solana devnet (genesis {genesis})")
    rows = []
    for row in track["transactions"]:
        got = rpc(url, "getTransaction", [row["signature"], {
            "encoding": "base64", "maxSupportedTransactionVersion": 1, "commitment": "finalized"}])
        if got is None:
            raise Wrong(f"challenge {row['n']}: not found. Devnet drops old history, so this is not a failed result")
        try:
            rows.append(transaction(got, row, track["builder_key"]))
        except Wrong as exc:
            raise Wrong(f"challenge {row['n']}: {exc}") from None
    return {"schema": "crust/quantum-track-replay/v1", "network": "devnet", "genesis": genesis,
            "transactions": rows, "programs": {k: program(url, k) for k in sorted(track["programs"])}}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--rpc", default="https://api.devnet.solana.com", help="a Solana devnet endpoint")
    p.add_argument("--write", action="store_true", help="save the result")
    args = p.parse_args(argv)
    try:
        now = replay(args.rpc, json.loads((HERE / "track.json").read_text(encoding="utf-8")))
    except Wrong as exc:
        print(f"replay: {exc}", file=sys.stderr)
        return 1
    if args.write:
        SAVED.write_text(json.dumps(now, indent=2) + "\n", encoding="utf-8")
        print(f"saved {len(now['transactions'])} transactions and {len(now['programs'])} programs")
        return 0
    was, bad = json.loads(SAVED.read_text(encoding="utf-8")), 0
    for a, b in zip(was["transactions"], now["transactions"], strict=True):
        bad += a != b
        print(f"challenge {a['n']:2}: {'same' if a == b else 'DIFFERENT'}")
    for key, a in was["programs"].items():
        same = a == now["programs"].get(key)
        bad += not same
        print(f"program {key[:8]}: {'same' if same else 'DIFFERENT (it can be upgraded)'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
