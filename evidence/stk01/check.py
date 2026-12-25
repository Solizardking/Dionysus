"""STK-01: independent replay of the synthetic Crust stake model.

Run from the root of a Crust checkout whose compiler tree is the pin named in
README.md, with z3-solver 5.5.0.0 installed:

    python3 -I -B evidence/stk01/check.py

No network access is used. Offline synthetic evidence only.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

SRC = ROOT / "research/crust-stake/stake_model.crust"
PROOF = ROOT / "research/crust-stake/stake_model.proof.json"
IDL = ROOT / "research/crust-stake/stake_model.idl.json"
ELF = HERE / "stake_model.elf"

# PR #546 committed files, 2026-12-25.
PIN_SOURCE_SHA = "69c52bc3137a20bc1f7f1ae5ac92217f13857307c5e27ec6919c1ef4c7e322e4"
PIN_ELF_SHA = "a345411dfc02d1cc5db6bcab27114fe87e3085a061e05314cd90a3c7a5ffe952"
PIN_IDL_SHA = "60f024828807450111d6ef93e0e9fbcaae5dddc097403885327c661cdd6cdb97"
PIN_ELF_BYTES = 1704
PIN_RULES = 10
PIN_COMPILER_SHA = "f9ef37227143f10508c03384b0e5c53a73ae6c1fc527ba34dd3841debbf8c57e"
PIN_COMPILER_TREE = "c8152a5c2c660a5be1d07236c2960c6a608246ef"

TAG = {
    "open": 3259688893906935012,
    "delegate_units": 3205573928562331886,
    "release_units": 12178650281625568881,
}
ERR_ACCOUNT, ERR_ARITHMETIC = 1, 2
MAX = (1 << 64) - 1
KEY = 0x0102030405060708
OWNER = [KEY] * 4
OTHER = [9, 9, 9, 9]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def reference(op, total, delegated, arg, *, owner_ok=True, new=False,
              signer=True, writable=True):
    """Integer reference: (accepted, error_code, delegated_after)."""
    if not signer or not writable:
        return False, ERR_ACCOUNT, None
    if new:
        if op != "open":
            return False, ERR_ACCOUNT, None
        return True, 0, 0
    if op == "open":
        return False, ERR_ACCOUNT, None
    if not owner_ok:
        return False, 6000 if op == "delegate_units" else 6003, None
    if arg == 0:
        return False, 6001 if op == "delegate_units" else 6004, None
    if op == "delegate_units":
        if delegated > total:
            return False, ERR_ARITHMETIC, None  # total - delegated underflows
        if arg > total - delegated:
            return False, 6002, None
        return True, 0, delegated + arg
    if arg > delegated:
        return False, 6005, None
    return True, 0, delegated - arg


def serialized(name, *, total=0, delegated=0, arg=0, owner_ok=True, new=False,
               signer=True, writable=True):
    """Serialized Solana input words for one instruction (Crust's input layout)."""
    from compiler.program_sbpf import compile_program
    from verify.program import Bytes, Meaning, complete

    prog = compile_program(SRC.read_text(encoding="utf-8")).program
    ins = next(i for i in prog.instructions if i.name == name)
    m = Meaning(prog, ins, Bytes({}))
    raw = complete(prog, ins, {m.ix + 16: arg})
    for k in range(4):
        raw[m.at["owner"].key() + 8 * k] = OWNER[k]
        raw[m.at["record"].key() + 8 * k] = 0x11 * (k + 1)
    if not new:
        T = prog.accounts["StakeRecord"]
        d = m.at["record"].data
        raw[d] = T.tag
        rw = OWNER if owner_ok else OTHER
        for k in range(4):
            raw[d + T.offset("owner") + 8 * k] = rw[k]
        raw[d + T.offset("total")] = total
        raw[d + T.offset("delegated")] = delegated
    if not signer:
        raw[m.at["owner"].at] &= ~(1 << 8)
    if not writable:
        raw[m.at["record"].at] &= ~(1 << 16)
    return raw, prog, ins, m


# Deterministic boundary fixtures: (label, op, kwargs, accepted, code, delegated_after)
FIXTURES = [
    ("open: total 0", "open", dict(new=True, total=0, arg=0), True, 0, 0),
    ("open: total 1", "open", dict(new=True, total=1, arg=1), True, 0, 0),
    ("open: total u64::MAX", "open", dict(new=True, total=MAX, arg=MAX), True, 0, 0),
    ("delegate: 1 on total 0", "delegate_units", dict(total=0, delegated=0, arg=1), False, 6002, None),
    ("delegate: exact total 1 of 1", "delegate_units", dict(total=1, delegated=0, arg=1), True, 0, 1),
    ("delegate: total-ish 2 > 1", "delegate_units", dict(total=1, delegated=0, arg=2), False, 6002, None),
    ("delegate: full 10 of 10", "delegate_units", dict(total=10, delegated=0, arg=10), True, 0, 10),
    ("delegate: 1 on full record", "delegate_units", dict(total=10, delegated=10, arg=1), False, 6002, None),
    ("delegate: exact remaining 7 of 7", "delegate_units", dict(total=10, delegated=3, arg=7), True, 0, 10),
    ("delegate: remaining+1 (8 > 7)", "delegate_units", dict(total=10, delegated=3, arg=8), False, 6002, None),
    ("delegate: 0 units", "delegate_units", dict(total=10, delegated=3, arg=0), False, 6001, None),
    ("delegate: u64::MAX already full +1", "delegate_units", dict(total=MAX, delegated=MAX, arg=1), False, 6002, None),
    ("delegate: u64::MAX-1 to u64::MAX", "delegate_units", dict(total=MAX, delegated=MAX - 1, arg=1), True, 0, MAX),
    ("delegate: u64::MAX-1, 2 units", "delegate_units", dict(total=MAX, delegated=MAX - 1, arg=2), False, 6002, None),
    ("delegate: wrong owner (record owner)", "delegate_units", dict(total=10, delegated=3, arg=4, owner_ok=False), False, 6000, None),
    ("delegate: owner not signer", "delegate_units", dict(total=10, delegated=3, arg=4, signer=False), False, ERR_ACCOUNT, None),
    ("delegate: record not writable", "delegate_units", dict(total=10, delegated=3, arg=4, writable=False), False, ERR_ACCOUNT, None),
    ("delegate: corrupted delegated > total, 0 units", "delegate_units", dict(total=5, delegated=6, arg=0), False, 6001, None),
    ("delegate: corrupted delegated > total, 1 unit", "delegate_units", dict(total=5, delegated=6, arg=1), False, ERR_ARITHMETIC, None),
    ("release: all 10 of 10 to zero", "release_units", dict(total=10, delegated=10, arg=10), True, 0, 0),
    ("release: delegated+1 (11 > 10)", "release_units", dict(total=10, delegated=10, arg=11), False, 6005, None),
    ("release: 1 of 3", "release_units", dict(total=10, delegated=3, arg=1), True, 0, 2),
    ("release: exact delegated 3 of 3", "release_units", dict(total=10, delegated=3, arg=3), True, 0, 0),
    ("release: delegated+1 (4 > 3)", "release_units", dict(total=10, delegated=3, arg=4), False, 6005, None),
    ("release: 1 with nothing delegated", "release_units", dict(total=10, delegated=0, arg=1), False, 6005, None),
    ("release: 0 units", "release_units", dict(total=10, delegated=3, arg=0), False, 6004, None),
    ("release: empty record", "release_units", dict(total=0, delegated=0, arg=1), False, 6005, None),
    ("release: wrong owner (record owner)", "release_units", dict(total=10, delegated=3, arg=1, owner_ok=False), False, 6003, None),
    ("release: owner not signer", "release_units", dict(total=10, delegated=3, arg=1, signer=False), False, ERR_ACCOUNT, None),
    ("release: record not writable", "release_units", dict(total=10, delegated=3, arg=1, writable=False), False, ERR_ACCOUNT, None),
    ("release: corrupted delegated > total, 1 unit", "release_units", dict(total=5, delegated=6, arg=1), True, 0, 5),
    ("open: owner not signer", "open", dict(new=True, total=1, arg=1, signer=False), False, ERR_ACCOUNT, None),
    ("open: record not writable", "open", dict(new=True, total=1, arg=1, writable=False), False, ERR_ACCOUNT, None),
]


def main():
    from compiler.program import idl
    from compiler.program_sbpf import compile_program
    from verify.exact import Machine
    from verify.program import Accept, Bytes, Reject, check_receipt, meaning, prove_program

    source = SRC.read_text(encoding="utf-8")
    proof = json.loads(PROOF.read_text(encoding="utf-8"))
    idl_bytes = IDL.read_bytes()
    failures = []

    # 1. Source, ELF and IDL hashes against the pinned files of PR #546.
    if sha256(source.encode()) != PIN_SOURCE_SHA:
        failures.append("source hash differs from the pinned stake_model.crust")
    build = compile_program(source)
    if sha256(build.elf) != PIN_ELF_SHA or len(build.elf) != PIN_ELF_BYTES:
        failures.append("rebuilt ELF hash or length differs from the pinned 1,704 bytes")
    if not ELF.is_file() or ELF.read_bytes() != build.elf:
        failures.append("rebuilt ELF differs from evidence/stk01/stake_model.elf")
    idl_serialized = (json.dumps(idl(build.program), indent=2) + "\n").encode()
    if sha256(idl_serialized) != PIN_IDL_SHA or idl_serialized != idl_bytes:
        failures.append("rebuilt IDL differs from the committed stake_model.idl.json")
    if proof.get("source_sha256") != PIN_SOURCE_SHA or proof.get("elf_sha256") != PIN_ELF_SHA:
        failures.append("receipt names different source or ELF hashes")
    if proof.get("elf_bytes") != PIN_ELF_BYTES:
        failures.append("receipt names a different ELF length")
    for ins in build.program.instructions:
        if ins.tag != TAG[ins.name]:
            failures.append(f"{ins.name}: tag {ins.tag} differs from the pinned tag")
        disc = next(i["discriminator"] for i in json.loads(idl_bytes)["instructions"] if i["name"] == ins.name)
        if int.from_bytes(bytes(disc), "little") != ins.tag:
            failures.append(f"{ins.name}: IDL discriminator does not encode the tag")

    # 2. The written-rule receipt: 10/10 proved, fresh re-prove matches it.
    row = prove_program(source, network="both")
    rule_pairs = [(r["instruction"], r["rule"], r["status"]) for r in row["rules"]]
    if row["status"] != "proved" or row["bytes"]["status"] != "proved":
        failures.append("fresh proof is not proved")
    if len(row["rules"]) != PIN_RULES or any(s != "proved" for _, _, s in rule_pairs):
        failures.append(f"expected {PIN_RULES} proved rules, got {sum(s == 'proved' for _, _, s in rule_pairs)}")
    if [(r["instruction"], r["rule"]) for r in row["rules"]] != [(r["instruction"], r["rule"]) for r in proof["rules"]]:
        failures.append("rule list differs from the committed receipt")
    if row["toolchain"].get("compiler_sha256") != PIN_COMPILER_SHA:
        failures.append(f"compiler tree hash {row['toolchain'].get('compiler_sha256')} is not the pin")
    differences = check_receipt(source, proof)
    if differences:
        failures.append("receipt re-check: " + "; ".join(differences))
    print(f"source {PIN_SOURCE_SHA[:12]} ELF {PIN_ELF_SHA[:12]} ({PIN_ELF_BYTES} bytes) "
          f"IDL {PIN_IDL_SHA[:12]} compiler {PIN_COMPILER_SHA[:12]}: matched")
    print(f"written rules: {sum(s == 'proved' for _, _, s in rule_pairs)}/{len(rule_pairs)} proved; receipt re-check: "
          f"{'MATCHES' if not differences else 'DIFFERS'}")

    # 3. Boundary fixtures: reference == source meaning == compiled bytes.
    machine_ok = 0
    for label, op, kw, exp_ok, exp_code, exp_del in FIXTURES:
        raw, prog, ins, m = serialized(op, **kw)
        want = meaning(prog, Bytes(raw))
        mach = Machine(build.elf, Bytes(raw))
        kind, _pc = mach.run()
        ref = reference(op, kw.get("total", 0), kw.get("delegated", 0), kw.get("arg", 0),
                        owner_ok=kw.get("owner_ok", True), new=kw.get("new", False),
                        signer=kw.get("signer", True), writable=kw.get("writable", True))
        if kind != "exit":
            failures.append(f"{label}: machine did not exit ({kind})")
            continue
        if isinstance(want, Accept):
            src_ok, src_code = True, 0
        else:
            src_ok, src_code = False, want.code
        if ref != (exp_ok, exp_code, exp_del):
            failures.append(f"{label}: reference disagrees with hand-written expectation: {ref}")
        if (src_ok, src_code) != (exp_ok, exp_code):
            failures.append(f"{label}: source meaning gives ({src_ok}, {src_code})")
        mach_ok = mach.reg[0] == 0
        mach_code = 0 if mach_ok else mach.reg[0]
        if (mach_ok, mach_code) != (exp_ok, exp_code):
            failures.append(f"{label}: compiled bytes give ({mach_ok}, {mach_code})")
        if exp_ok:
            T = prog.accounts["StakeRecord"]
            d = m.at["record"].data
            got_del = mach.final(d + T.offset("delegated"))
            got_total = mach.final(d + T.offset("total"))
            if got_del != exp_del:
                failures.append(f"{label}: delegated after = {got_del}, expected {exp_del}")
            if kw.get("new"):
                if mach.final(d) != T.tag:
                    failures.append(f"{label}: record tag not written")
            else:
                if got_total != kw.get("total", 0):
                    failures.append(f"{label}: total changed to {got_total}")
            if [mach.final(d + T.offset("owner") + 8 * k) for k in range(4)] != OWNER:
                failures.append(f"{label}: owner field changed")
        elif mach.stores:
            failures.append(f"{label}: rejected call wrote {len(mach.stores)} words")
        machine_ok += 1
    print(f"boundary fixtures: {machine_ok}/{len(FIXTURES)} matched (integer reference, source meaning and compiled bytes agree)")

    # 4. Negative controls: break one check at a time in a copy of the source.
    d0 = source.index("instruction delegate_units")
    r0 = source.index("instruction release_units")
    delegate_part, release_part = source[d0:r0], source[r0:]
    mutants = {
        "drop_delegate_remaining_check": source[:d0] + delegate_part.replace(
            "    require units <= record.total - record.delegated;\n", "", 1) + release_part,
        "break_open_ensure": source.replace("    ensure record.delegated == 0;", "    ensure record.delegated == 1;", 1),
        "drop_release_delegated_check": source[:d0] + delegate_part + release_part.replace(
            "    require units <= record.delegated;\n", "", 1),
    }
    expected_prover = {
        "drop_delegate_remaining_check": [("delegate_units", "always delegated <= total (record: StakeRecord)", "broken")],
        "break_open_ensure": [("open", "ensure record.delegated == 1", "broken")],
        "drop_release_delegated_check": [],
    }
    for name, mutant in mutants.items():
        mrow = prove_program(mutant, network="both")
        failed = [(r["instruction"], r["rule"], r["status"]) for r in mrow["rules"] if r["status"] != "proved"]
        if failed != expected_prover[name]:
            failures.append(f"negative control {name}: prover gave {failed}")
        verdict = "refuted by the prover" if mrow["status"] != "proved" else "not refuted by the prover"
        print(f"negative control {name}: {mrow['status']} ({verdict}); failed rules: {failed or 'none'}")

    # The third mutant passes the prover because no written rule bounds the
    # subtraction; the fixture catches it: releasing 4 of 3 must be code 6005,
    # the mutant wraps (arithmetic error 2).
    mb = compile_program(mutants["drop_release_delegated_check"])
    raw, prog, ins, m = serialized("release_units", total=10, delegated=3, arg=4)
    mm = Machine(mb.elf, Bytes(raw))
    mm.run()
    mwant = meaning(prog, Bytes(raw))
    if mm.reg[0] != ERR_ARITHMETIC or not (isinstance(mwant, Reject) and mwant.code == 6005):
        failures.append(f"negative control drop_release_delegated_check: source {getattr(mwant,'code',mwant)} machine {mm.reg[0]}")
    else:
        print(f"negative control drop_release_delegated_check caught by the boundary fixture: "
              f"reference/source say 6005, mutant bytes exit {mm.reg[0]}")

    if failures:
        print("FAILURES:")
        for f in failures:
            print("  -", f)
        return 1
    print("ALL STK-01 CHECKS OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
