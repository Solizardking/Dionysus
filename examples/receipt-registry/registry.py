"""Prepare or find a build receipt's record. Never holds a key, signs or sends.

    crust python examples/receipt-registry/registry.py prepare receipt.json --program ID --record NEW --publisher WALLET
    crust python examples/receipt-registry/registry.py find receipt.json --program ID [--publisher WALLET]

`prepare` works offline. It prints two unsigned instructions for your own wallet, to send in one transaction.
`find` reads Solana devnet. Anyone can publish any digest, so a record means something only if you already
know the publisher's address. Exit codes: 0 found, 1 not found or revoked, 2 could not check.
"""
import argparse
import base64
import json
import sys
import urllib.request
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for folder in (ROOT, ROOT / "sdk/python", ROOT / "scripts"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import build_receipt  # noqa: E402
import crust_sdk as sdk  # noqa: E402

SOURCE = HERE / "receipt_registry.crust"
DEVNET = "https://api.devnet.solana.com"
DEVNET_GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
READS = {"getGenesisHash", "getProgramAccounts"}
PUBLISHER_AT, DIGEST_AT = 8, 40  # after the 8-byte account tag


def rpc(method, params, url=DEVNET):
    if method not in READS:
        raise ValueError(f"{method} is not a read method used here")
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "crust"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        answer = json.loads(reply.read())
    if "result" not in answer:
        raise ValueError(f"RPC error: {json.dumps(answer.get('error'))[:200]}")
    return answer["result"]


def app_at(program):
    return sdk.App(sdk.build(SOURCE).idl, program)


def digest_key(digest):
    """The program stores the 32 digest bytes as a `key`, so clients show it in base58."""
    return sdk.address(bytes.fromhex(digest))


def prepare(app, digest, record, publisher):
    return [app.create("Record", record, payer=publisher),
            app.instruction("publish", {"record": record, "publisher": publisher}, {"digest": digest_key(digest)})]


def find(app, digest, publisher=None, call=rpc):
    """Every devnet record of a digest: [{record, publisher, revoked}]."""
    if call("getGenesisHash", []) != DEVNET_GENESIS:
        raise ValueError("the RPC is not Solana devnet")
    key = digest_key(digest)
    filters = [{"dataSize": app.space("Record")}, {"memcmp": {"offset": DIGEST_AT, "bytes": key}}]
    if publisher:
        filters.append({"memcmp": {"offset": PUBLISHER_AT, "bytes": publisher}})
    found = []
    for item in call("getProgramAccounts", [app.program_id, {"encoding": "base64", "commitment": "finalized",
                                                             "filters": filters}]):
        # Don't rely on the RPC to have applied the filters.
        if item["account"]["owner"] != app.program_id:
            raise ValueError("the RPC returned another program's account")
        fields = app.decode("Record", base64.b64decode(item["account"]["data"][0], validate=True))
        if fields["digest"] != key or (publisher and fields["publisher"] != publisher):
            raise ValueError("the RPC returned a record that was not asked for")
        found.append({"record": item["pubkey"], "publisher": fields["publisher"], "revoked": bool(fields["revoked"])})
    return sorted(found, key=lambda r: r["record"])


def main(argv=None, call=rpc):
    parser = argparse.ArgumentParser(description="Prepare or find a build receipt's record. Never signs or sends.")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("prepare", help="print unsigned instructions")
    look = commands.add_parser("find", help="read records from devnet")
    for command in (make, look):
        command.add_argument("receipt")
        command.add_argument("--program", required=True, help="the registry's address")
        command.add_argument("--publisher", required=command is make)
    make.add_argument("--record", required=True, help="the address of a new, empty account that will also sign")
    args = parser.parse_args(argv)
    digest = build_receipt.load(args.receipt)[1]
    for address in (args.program, args.publisher):
        if address:
            sdk.address_bytes(address)
    app = app_at(args.program)
    if args.command == "prepare":
        print(json.dumps({"network": "devnet", "digest": digest, "signers": [args.publisher, args.record],
                          "instructions": [{**asdict(i), "data": i.data.hex()}
                                           for i in prepare(app, digest, args.record, args.publisher)]}, indent=2))
        return 0
    records = find(app, digest, args.publisher, call)
    print(f"digest {digest}")
    for r in records:
        print(f"{'revoked  ' if r['revoked'] else 'published'} by {r['publisher']} in {r['record']}")
    if not records:
        print("no record found")
    elif not args.publisher:
        print("Anyone can publish a digest. Pass --publisher with an address you already trust.")
    # From the publisher you trust, one revoked copy counts, even if another copy is still live.
    if args.publisher and any(r["revoked"] for r in records):
        return 1
    return 0 if any(not r["revoked"] for r in records) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"receipt registry: {exc}", file=sys.stderr)
        raise SystemExit(2)
