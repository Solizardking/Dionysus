#!/bin/sh
# Prove Revelation again, compare with the saved receipt, then run it beside Metaplex's deployed programs.
#   pip install --only-binary=:all: -r native/requirements-replay.txt z3-solver==5.5.0
#   examples/revelation/check.sh             (add --offline to skip the read-only mainnet download)
set -eu
cd "$(dirname "$0")/../.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
./crust program examples/revelation/revelation.crust --jobs 2 --out-dir "$out" | tail -2
python3 - "$out" <<'PY'
import json, sys
new, old = (json.load(open(p)) for p in (sys.argv[1] + "/revelation.proof.json", "examples/revelation/results/proof.json"))
for key in ("status", "source_sha256", "elf_sha256", "rules"):
    if new[key] != old[key]:
        raise SystemExit(f"{key} does not match results/proof.json")
print("matches results/proof.json:", new["elf_sha256"])
PY
if [ "${1:-}" = "--offline" ]; then
    python3 examples/revelation/walk.py --build "$out"
else
    python3 examples/revelation/fetch_metaplex.py "$out/metaplex"
    python3 examples/revelation/walk.py --build "$out" --metaplex "$out/metaplex" --out "$out/walk.json"
    cmp "$out/walk.json" examples/revelation/results/walk.json
    echo "matches results/walk.json"
fi
