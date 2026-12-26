"""RAY-01: compare a Crust exact-out quote with Raydium cp-swap's own code.

    python3 evidence/ray01-exact-out/run.py          # writes results.json

Needs Python 3.10+, git, cargo and rustc. The first run downloads and compiles Raydium's crate; set
CARGO_TARGET_DIR to keep that build. After it nothing uses the network. No keys, no accounts, no
transactions: synthetic numbers only.
"""
import argparse
import hashlib
import json
import multiprocessing
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from compiler.codegen_py import generate_python  # noqa: E402
from compiler.codegen_rust import generate_rust  # noqa: E402
from compiler.interp import CrustTrap, call, load_module  # noqa: E402

SEED, U, RATE = 20261226, (1 << 64) - 1, 10 ** 6
CRATE = ROOT / "sdk/raydium-cpmm-reference"      # its manifest, lock file and toolchain are used as they are
PORT = (HERE / "exact_out.crust").read_text(encoding="utf-8")
FEES = (HERE / "exact_out_fees.crust").read_text(encoding="utf-8")
CONTROLS = sorted(p.stem for p in (HERE / "controls").glob("*.crust"))
NAMES = ("x", "y", "out", "trade_rate", "creator_rate", "protocol_rate", "fund_rate", "creator_on_input", "maximum")
SMALL_RATES = [(0, 0), (1, 0), (0, 1), (2_500, 500), (100_000, 50_000), (333_333, 333_333), (0, 999_999), (999_998, 1)]
EDGE_RATES = [(0, 0), (1, 1), (100, 10_000), (2_500, 0), (2_500, 500), (999_999, 0), (499_999, 500_000)]
BAD_RATES = [(RATE, 0), (0, RATE), (500_000, 500_000), (RATE + 1, 0), (0, RATE + 1), (U, 0), (0, U), (U, 1), (U, U),
             (999_999, 1), (999_999, 999_999)]


def small():
    for x in range(21):
        for y in range(21):
            for out in range(y + 2):
                for trade, creator in SMALL_RATES:
                    for on_input in (0, 1):
                        yield (x, y, out, trade, creator, 120_000, 40_000, on_input, U)


def edges():
    sizes = [1, 2, 999_999, RATE, RATE + 1, (1 << 32) - 1, 1 << 32, (1 << 63) - 1, 1 << 63, U // RATE, U - 1, U]
    for x in sizes:
        for y in sizes:
            for out in sorted({1, 2, y // 3, y // 2, max(y - 2, 0), y - 1, y, min(y + 1, U), U}):
                for trade, creator in EDGE_RATES:
                    for on_input in (0, 1):
                        yield (x, y, out, trade, creator, 120_000, 40_000, on_input, U)


def bad_rates():
    for x, y, out in ((1, 2, 1), (1_000, 1_000, 10), (10 ** 9, 10 ** 9, 12_345), (U, U, 1), (U, U, U - 1)):
        for trade, creator in BAD_RATES:
            for on_input in (0, 1):
                yield (x, y, out, trade, creator, 120_000, 40_000, on_input, U)


def everyday(rng, count):
    for _ in range(count):
        x, y = rng.randint(10 ** 6, 10 ** 12), rng.randint(10 ** 6, 10 ** 12)
        yield (x, y, rng.randint(1, y // 5), rng.choice((100, 500, 2_500, 10_000, 20_000, 40_000)),
               rng.choice((0, 0, 500, 1_000, 10_000)), 120_000, 40_000, rng.randrange(2), U)


def wide(rng, count):
    def bits():
        return rng.getrandbits(rng.randint(1, 64)) or 1
    for _ in range(count):
        x, y, trade = bits(), bits(), rng.randrange(RATE)
        out = rng.randint(1, y) if rng.random() < .8 else min(bits(), y)
        protocol = rng.randrange(RATE + 1)
        yield (x, y, out, trade, rng.randrange(RATE - trade), protocol, rng.randrange(RATE + 1 - protocol),
               rng.randrange(2), U)


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def build_reference(folder):
    """Raydium's crate at the pinned commit, with the manifest and lock file the repository already has."""
    crate = folder / "reference"
    (crate / "src").mkdir(parents=True)
    for name in ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml"):
        shutil.copyfile(CRATE / name, crate / name)
    shutil.copyfile(HERE / "reference.rs", crate / "src/main.rs")
    target = Path(os.environ.get("CARGO_TARGET_DIR", crate / "target")).resolve()
    subprocess.run(["cargo", "build", "--release", "--locked"], cwd=crate, check=True,
                   env={**os.environ, "CARGO_TARGET_DIR": str(target)})
    name = "raydium-cpmm-reference" + (".exe" if os.name == "nt" else "")
    shutil.copy(target / "release" / name, folder / name)
    return folder / name


def build_host(folder):
    for name, source in {"port": PORT, "fees": FEES, **{
            n: (HERE / "controls" / f"{n}.crust").read_text(encoding="utf-8") for n in CONTROLS}}.items():
        (folder / f"{name}.rs").write_text(generate_rust(source), encoding="utf-8", newline="\n")
    shutil.copyfile(HERE / "host.rs", folder / "host.rs")
    subprocess.run(["rustc", "--edition", "2021", "-C", "opt-level=3", "-A", "dead_code", "-A", "unused_variables",
                    "-o", "host", "host.rs"], cwd=folder, check=True)
    return folder / "host"


def text_of(cases):
    return "".join(" ".join(map(str, c)) + "\n" for c in cases)


def ask(binary, cases):
    done = subprocess.run([binary], input=text_of(cases), capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


def port_line(answer):
    """What the port must print for one reference answer: the quote, the fees and the output reserve."""
    words = answer.split()
    if words[0] != "ok":
        return "refused"
    gross, trade, protocol, fund, creator, _, y_after = words[1:8]
    return " ".join((gross, trade, protocol, fund, creator, y_after))


def in_python(cases):
    """The same lines from the reference interpreter and from the generated Python."""
    price, fees, out = load_module(PORT), load_module(FEES), ([], [])
    spaces = []
    for module in (price, fees):
        spaces.append({})
        exec(generate_python(module, {}), spaces[-1])
    runs = ((lambda f, *a: call(price if f == "exact_out" else fees, f, *a)),
            (lambda f, *a: spaces[f != "exact_out"][f](*a)))
    traps = (CrustTrap, spaces[0]["CrustTrap"], spaces[1]["CrustTrap"])
    for x, y, want, trade, creator, protocol, fund, on, maximum in cases:
        for lines, run in zip(out, runs):
            try:
                gross = run("exact_out", x, y, want, trade, creator, on, maximum)
            except traps:
                lines.append("refused")
                continue
            fee = run("trade_fee", x, y, want, trade, creator, on == 1)
            lines.append(" ".join(map(str, (
                gross, fee, run("fee_share", fee, protocol), run("fee_share", fee, fund),
                run("creator_fee", x, y, want, trade, creator, on == 1),
                run("output_reserve_after", y, want, creator, on == 1)))))
    return out


def compare(cases, answers, want, got):
    wrong = [i for i, (w, g) in enumerate(zip(want, got, strict=True)) if w != g]
    result = {"cases": len(want), "mismatches": len(wrong)}
    if wrong:
        i = min(wrong, key=lambda i: (sum(cases[i][:3]), i))
        result["smallest"] = {**dict(zip(NAMES, cases[i])), "reference": answers[i], "got": got[i]}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jobs", type=int, default=min(3, os.cpu_count() or 1))
    jobs = parser.parse_args().jobs
    rng = random.Random(SEED)
    groups = {
        "every pool with reserves 0 to 20 and every output up to one past the reserve, 8 rate pairs": list(small()),
        "limits of u64 and of the rate scale, 7 rate pairs": list(edges()),
        "rates of 100% and more": list(bad_rates()),
        "seeded, everyday sizes": list(everyday(rng, 100_000)),
        "seeded, random bit lengths and rates": list(wide(rng, 100_000)),
    }
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        reference, host = build_reference(tmp), build_host(tmp)
        cases = [c for part in groups.values() for c in part]
        answers = ask(reference, cases)
        # The maximum: one below the quote must be refused, the quote itself accepted.
        accepted = [(c, int(a.split()[1])) for c, a in zip(cases, answers) if a.startswith("ok")]
        limits = [(*c[:8], gross - less) for c, gross in accepted[::4] for less in (1, 0)]
        groups["every fourth accepted case again, with the maximum one below the quote and equal to it"] = limits
        cases, answers = cases + limits, answers + ask(reference, limits)
        (tmp / "cases.txt").write_text(text_of(cases), encoding="ascii", newline="\n")
        subprocess.run([host, tmp / "cases.txt", tmp], check=True)
        native = {n: (tmp / f"{n}.txt").read_text().splitlines() for n in ("port", *CONTROLS)}
        generated = {n: sha((tmp / f"{n}.rs").read_bytes()) for n in ("port", "fees")}
    want = [port_line(a) for a in answers]
    size = -(-len(cases) // (jobs * 8))
    with multiprocessing.Pool(jobs) as pool:
        slices = pool.map(in_python, [cases[i:i + size] for i in range(0, len(cases), size)])
    port = {"native": native["port"], "interpreter": [x for s in slices for x in s[0]],
            "generated Python": [x for s in slices for x in s[1]]}

    outcomes, paid = {}, {"accepted": 0, "exact_in_pays_less_than_asked": 0, "one_unit_less_input_is_enough": 0,
                          "exact_in_pays_exactly_what_was_asked": 0, "largest_surplus_paid": 0,
                          "input_reserve_would_pass_u64": 0}
    for c, a in zip(cases, answers):
        kind = a if a.startswith("err") else "ok"
        outcomes[kind] = outcomes.get(kind, 0) + 1
        if kind == "ok":
            words = list(map(int, a.split()[1:]))
            paid["accepted"] += 1
            paid["exact_in_pays_less_than_asked"] += words[7] < c[2]
            paid["one_unit_less_input_is_enough"] += words[8] >= c[2]
            paid["exact_in_pays_exactly_what_was_asked"] += words[7] == c[2]
            paid["largest_surplus_paid"] = max(paid["largest_surplus_paid"], words[7] - c[2])
            paid["input_reserve_would_pass_u64"] += words[5] > U
    prices = [w.split()[0] for w in want]
    result = {
        "schema": "crust/ray01-exact-out/v1",
        "seed": SEED,
        "reference": {"repository": "https://github.com/raydium-io/raydium-cp-swap",
                      "commit": "3d69122790e97cd6aff24e8ba95940793773f58c", "license": "Apache-2.0"},
        "groups": {name: len(part) for name, part in groups.items()},
        "cases": len(cases),
        "distinct_cases": len(set(cases)),
        "sha256": {
            **{n: sha((HERE / n).read_text(encoding="utf-8")) for n in ("exact_out.crust", "exact_out_fees.crust",
                                                                       "reference.rs", "host.rs")},
            "sdk/raydium-cpmm-reference/Cargo.lock": sha((CRATE / "Cargo.lock").read_text(encoding="utf-8")),
            "generated Rust, exact_out": generated["port"], "generated Rust, exact_out_fees": generated["fees"],
            "cases": sha(text_of(cases)), "reference answers": sha("\n".join(answers) + "\n"),
        },
        "reference_outcomes": dict(sorted(outcomes.items())),
        "round_trip_in_raydium_code": paid,
        "port": {name: compare(cases, answers, want, got) for name, got in port.items()},
        "controls": {name: compare(cases, answers, prices, native[name]) for name in CONTROLS},
    }
    (HERE / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    for name, r in {**result["port"], **{"control " + k: v for k, v in result["controls"].items()}}.items():
        print(f"{name:34} {r['cases']:>8} cases {r['mismatches']:>8} mismatches")
    print(json.dumps({"outcomes": outcomes, "round trip": paid}, indent=1))
    good = (all(r["mismatches"] == 0 for r in result["port"].values())
            and all(r["mismatches"] > 0 for r in result["controls"].values()) and "err product" not in outcomes
            and paid["exact_in_pays_less_than_asked"] == paid["one_unit_less_input_is_enough"] == 0)
    print("ok" if good else "FAILED")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
