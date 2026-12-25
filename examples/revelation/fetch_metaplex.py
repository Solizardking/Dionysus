"""Read Metaplex's two deployed programs from Solana mainnet and check them against pinned hashes.

    python3 examples/revelation/fetch_metaplex.py [folder]

Read-only. Metaplex can upgrade these programs. If a hash changes, this stops: review the new version first.
"""
import base64
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk/python"))
from crust_sdk.app import address  # noqa: E402

RPC = "https://api.mainnet-beta.solana.com"
CORE = "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d"
IDENTITY = "1DREGFgysWYxLnRnKQnwrxnJQeSMk2HmGaC6whw2B2p"
PINS = {"core": (CORE, "51d41542456639a01820c747e72b9d3b4ca258930a5bbb7e78db0cda133dc209"), "identity": (IDENTITY, "5fd9efad22e3b4bb4af928a2d067030180314befb66e641b07f4f54527c2c578")}


def read(key):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo", "params": [key, {"encoding": "base64"}]})
    ask = urllib.request.Request(RPC, body.encode(), {"content-type": "application/json"})
    for wait in (5, 15, 30, 60, None):
        try:
            with urllib.request.urlopen(ask, timeout=60) as answer:
                return base64.b64decode(json.load(answer)["result"]["value"]["data"][0])
        except urllib.error.HTTPError as error:
            if error.code != 429 or wait is None:       # 429: the public server asks us to slow down
                raise
            time.sleep(wait)


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, (key, want) in PINS.items():
        elf = read(address(read(key)[4:36]))[45:]       # program -> its data account -> the ELF
        got = hashlib.sha256(elf).hexdigest()
        if got != want:
            raise SystemExit(f"{name} has changed on mainnet: {got}, pinned {want}")
        (folder / f"{name}.so").write_bytes(elf)
        print(f"{name}: {len(elf)} bytes, {got}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "build/metaplex"))
