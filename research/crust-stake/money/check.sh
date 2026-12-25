#!/bin/sh
# Prove the stake money rules again, then compare them with the Stake Program deployed on mainnet (read-only).
#   pip install --only-binary=:all: -r native/requirements-replay.txt z3-solver==5.5.0
set -eu
cd "$(dirname "$0")/../../.."
here=research/crust-stake/money
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
./crust program "$here/stake_money.crust" --jobs 2 --out-dir "$out" > "$out/log" || { cat "$out/log"; exit 1; }
tail -2 "$out/log"
python3 - "$out" <<'PY'
import json, sys
new, old = (json.load(open(p)) for p in (sys.argv[1] + "/stake_money.proof.json", "research/crust-stake/money/results/proof.json"))
for key in ("status", "source_sha256", "elf_sha256", "rules"):
    if new[key] != old[key]:
        raise SystemExit(f"{key} does not match results/proof.json")
print("matches results/proof.json:", new["elf_sha256"])
PY
python3 "$here/compare.py" --build "$out" --out "$out/compare.json"
cmp "$out/compare.json" "$here/results/compare.json"
echo "matches results/compare.json"
