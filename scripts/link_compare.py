#!/usr/bin/env python3
"""Compare Crust's linker with Blueshift's sbpf-linker on the same modules.

    python3 scripts/link_compare.py                     run the native program only
    python3 scripts/link_compare.py --reference BUILD   build and run the reference too, in the folder BUILD
    python3 scripts/link_compare.py --reference BUILD --write   save the result

The reference is Rust generated from the same Crust modules, one crate each, linked by sbpf-linker. It
needs the versions below. Nobody needs it to use ``crust link``. Everything runs in a local VM.
"""
import argparse
import hashlib
import json
import random
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compiler.codegen_rust import generate_rust  # noqa: E402
from compiler.interp import CrustTrap, call, load_module  # noqa: E402
from compiler.link import compile_modules, link, signatures  # noqa: E402
from compiler.sbpf_wide_expr import compile_wide_expr  # noqa: E402

MODULES, ENTRY = ("payout", "fees"), "payout"
SAVED = ROOT / "examples/link/results/comparison.json"
LINKER, TOOLCHAIN = "sbpf-linker 0.3.0", "nightly-2026-12-24"
BUILTINS = "0.4.0"      # solana-compiler-builtins: SVM-tuned 128-bit division, which sbpf-linker recommends
MAX = (1 << 64) - 1
# The same payout written by hand as one function, for the existing single-function compiler.
FLAT = """fn payout(price: u64, count: u64, fee_bps: u64, referral_bps: u64) -> u64 {
    let total = price * count;
    total - muldiv(total, fee_bps, 10000) - muldiv(total, referral_bps, 10000)
}"""
FLAGS = """[unstable]
build-std = ["core"]
[target.bpfel-unknown-none]
rustflags = ["-C", "linker=sbpf-linker", "-C", "panic=abort", "-C", "relocation-model=static", "-C", "target-cpu=v4",
  "-Z", "llvm-target-feature=+allows-misaligned-mem-access", "-C", "link-arg=--llvm-args=--bpf-stack-size=4096",
  "-C", "link-arg=--llvm-args=--bpf-max-stores-per-memfunc=5", "-C", "link-arg=--cpu-features=+allows-misaligned-mem-access",
  "-C", "link-arg=--llvm-args=--disable-gotox", "-C", "link-arg=--llvm-args=--disable-ldsx",
  "-C", "link-arg=--llvm-args=--disable-movsx", "-C", "link-arg=--llvm-args=--disable-bswap",
  "-C", "link-arg=--llvm-args=--disable-gotol", "--cfg=target_os=\\"solana\\"",
  "--cfg=target_feature=\\"static-syscalls\\"", "-A", "explicit_builtin_cfgs_in_flags"]
"""
# The guards of compiler/sbpf_finance_wide.py prelude(), then the entry call.
START = """
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! { loop {} }
#[no_mangle]
pub unsafe extern "C" fn entrypoint(input: *mut u8) -> u64 {
    let word = |at: usize| *(input.add(at) as *const u64);
    if word(0) != 1 || *input.add(10) != 1 || word(88) != 48 || word(10392) != 80 { return 1; }
    if (0..4).any(|k| word(48 + 8 * k) != word(10480 + 8 * k)) { return 1; }
    match ENTRY(ARGS) {
        Some(value) => { *(input.add(96) as *mut u64) = value; 0 }
        None => 1,
    }
}
"""


def sources():
    return [(name, (ROOT / f"examples/link/{name}.crust").read_text(encoding="utf-8")) for name in MODULES]


def write_reference(modules, entry, folder):
    """One Rust crate for each module. The first holds the entry function."""
    rust = generate_rust("\n".join(source for _, source in modules))
    head, *functions = re.split(r"(?m)^(?=pub fn )", rust)
    bodies = {re.match(r"pub fn (\w+)", f)[1]: f for f in functions}
    owner = {f: name for name, source in modules for f in signatures(source)}
    names = [name for name, _ in modules]
    files = {"Cargo.toml": f'[workspace]\nmembers = {json.dumps(names)}\nresolver = "2"\n[profile.release]\npanic = "abort"\n'
                           'codegen-units = 1\nopt-level = 3\noverflow-checks = true\n', ".cargo/config.toml": FLAGS}
    for name, source in modules:
        own = [bodies[f] for f in signatures(source)]
        uses = sorted({f for f, o in owner.items() if o != name and any(re.search(rf"\b{f}\(", b) for b in own)})
        text = "#![no_std]\n#![allow(dead_code)]\n" + head
        text += "".join(f"use {owner[f]}::{f};\n" for f in uses) + "\n".join(own)
        manifest = f'[package]\nname = "{name}"\nversion = "0.0.0"\nedition = "2021"\n'
        if name == names[0]:
            count = signatures(source)[entry]
            text += START.replace("ENTRY", entry).replace("ARGS", ", ".join(f"word({10400 + 8 * k})" for k in range(count)))
            text += "use solana_compiler_builtins as _;\n"
            manifest += '[lib]\ncrate-type = ["cdylib"]\n'
        manifest += "[dependencies]\n" + "".join(f'{o} = {{ path = "../{o}" }}\n' for o in sorted({owner[f] for f in uses}))
        if name == names[0]:
            manifest += f'solana-compiler-builtins = "={BUILTINS}"\n'
        files[f"{name}/Cargo.toml"], files[f"{name}/src/lib.rs"] = manifest, text
    for path, text in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")


def build_reference(modules, entry, folder):
    version = subprocess.run(["sbpf-linker", "--version"], capture_output=True, text=True, check=True).stdout.partition("\n")[0]
    if version != LINKER:
        raise SystemExit(f"this comparison is pinned to {LINKER}, not {version}")
    write_reference(modules, entry, folder)
    subprocess.run(["cargo", f"+{TOOLCHAIN}", "build", "--release", "--target", "bpfel-unknown-none"], cwd=folder, check=True)
    return (folder / f"target/bpfel-unknown-none/release/lib{modules[0][0]}.so").read_bytes()


def cases(count=600):
    """Ordinary sales, the edges, and values that overflow or charge more than the total."""
    rng, rows = random.Random(2027), []
    edges = (0, 1, 9999, 10000, 10001, (1 << 32) - 1, 1 << 32, 1 << 63, MAX)
    rows += [(a, 1, b, c) for a in edges for b in (0, 1, 250, 10000, 10001, MAX) for c in (0, 100, 9750, MAX)]
    rows += [(MAX, 0, 1, 1), (0, MAX, 1, 1), (1 << 32, 1 << 32, 0, 0), (MAX, 2, 0, 0)]
    for _ in range(count):
        rows.append((rng.getrandbits(rng.randint(1, 40)), rng.getrandbits(rng.randint(1, 24)), rng.randint(0, 6000), rng.randint(0, 6000)))
    for _ in range(count // 2):
        rows.append(tuple(rng.getrandbits(rng.randint(1, 64)) for _ in range(4)))
    return rows


def expected(modules, entry, rows):
    module, out = load_module("\n".join(source for _, source in modules)), []
    for row in rows:
        try:
            out.append(call(module, entry, *row))
        except CrustTrap:
            out.append(None)
    return out


class VM:
    """One program in LiteSVM. ``run`` returns (value or None if it refused, compute units)."""

    def __init__(self, program):
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        self.vm, self.payer = LiteSVM(), Keypair.from_seed(bytes(range(32)))    # a made-up key, for this VM only
        self.vm.airdrop(self.payer.pubkey(), 10**12)
        self.program, self.key = Pubkey.from_bytes(bytes([42]) * 32), Pubkey.from_bytes(bytes([43]) * 32)
        self.vm.add_program(self.program, program)

    def run(self, row, data=b"\xff" * 48, size=80, writable=True, owner=None):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        self.vm.expire_blockhash()
        self.vm.set_account(self.key, Account(10_000_000, data, owner or self.program))
        ix = Instruction(self.program, struct.pack(f"<{len(row)}Q", *row).ljust(size, b"\0")[:size],
                         [AccountMeta(self.key, False, writable)])
        result = self.vm.send_transaction(Transaction.new_signed_with_payer(
            [ix], self.payer.pubkey(), [self.payer], self.vm.latest_blockhash()))
        after = bytes(self.vm.get_account(self.key).data)
        if isinstance(result, FailedTransactionMetadata):
            if after != data:
                raise AssertionError("a refused run changed the account")
            return None, result.meta().compute_units_consumed()
        if after[8:] != data[8:]:
            raise AssertionError("the program wrote outside its result")
        return struct.unpack_from("<Q", after)[0], result.compute_units_consumed()

    def refuses_bad_accounts(self, row):
        from solders.pubkey import Pubkey
        bad = ({"data": bytes(40)}, {"size": 72}, {"writable": False}, {"owner": Pubkey.from_bytes(bytes([44]) * 32)})
        return all(self.run(row, **kw)[0] is None for kw in bad)


def measure(program, rows, want):
    vm = VM(program)
    got = [vm.run(row) for row in rows]
    wrong = [row for row, (value, _), w in zip(rows, got, want, strict=True) if value != w]
    if wrong or not vm.refuses_bad_accounts((100, 1, 1, 1)):
        raise SystemExit(f"disagrees with the Crust source, first on {wrong[:1]}")
    units = sorted(cu for (value, cu) in got if value is not None)
    return {"elf_sha256": hashlib.sha256(program).hexdigest(), "elf_bytes": len(program),
            "accepted_cu": {"min": units[0], "median": units[len(units) // 2], "max": units[-1]}}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reference", type=Path, metavar="BUILD")
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    if args.write and not args.reference:
        p.error("--write needs --reference")
    modules, rows = sources(), cases()
    objects, want = compile_modules(modules), expected(modules, ENTRY, rows)
    linked = link(objects, ENTRY)
    code = {f["name"]: len(f["code"]) // 2 for o in objects for f in o["functions"]}
    merged = [n for part in linked.layout for n in part["merged"]]
    report = {"schema": "crust/link-comparison/v1", "entry": ENTRY, "cases": len(rows), "accepted": sum(w is not None for w in want),
              "native": measure(linked.elf, rows, want),
              "saved_bytes": {"merged": sum(code[n] for n in merged), "left_out": sum(code[n] for n in linked.dropped)},
              "one_function": measure(compile_wide_expr(FLAT), rows, want)}
    if args.reference:
        image = build_reference(modules, ENTRY, args.reference.resolve())
        report["reference"] = {"linker": LINKER, "toolchain": TOOLCHAIN, "solana_compiler_builtins": BUILTINS, **measure(image, rows, want)}
    print(json.dumps(report, indent=2))
    if args.write:
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        SAVED.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
