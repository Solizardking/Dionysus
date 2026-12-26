"""Crust client CLI (see crustcli/__init__.py for the contract)."""
import argparse
import difflib
import json
import shlex
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compiler.errors import CompileError

ROOT = Path(__file__).resolve().parent.parent

START = """Crust: write a Solana program and prove its rules.

Start here:
  crust new solana-program --out my_program.crust   create a starter program
  crust program my_program.crust --out-dir build    compile it and prove its rules
  crust studio my_program.crust                     do the same in a browser

Next steps:
  crust check FILE.crust    parse and type-check a file
  crust templates           list the other starters
  crust --help              list every command

Guide: https://github.com/Solizardking/Crust/blob/main/docs/FIVE-MINUTES.md"""


def _hint_other_command(path, used) -> None:
    """After a parse error, name the command that takes this kind of file, if another one does."""
    from compiler.program import is_program
    from compiler.spec import is_spec_source
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return
    if is_program(source):
        kind, command = "a program", "program"
    elif is_spec_source(source):
        kind, command = "a chain spec", "prove"
    else:
        return
    if command == used or (used == "explain" and command == "prove"):
        return                                  # the right command; the error is in the file itself
    print(f"hint: this file is {kind}. Try: crust {command} {shlex.quote(str(path))}", file=sys.stderr)


def _cmd_check(args) -> int:
    from compiler.__main__ import _load, _load_spec
    from compiler.spec import is_spec_source
    try:
        source = args.source.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"crust: cannot read {args.source}: {exc}", file=sys.stderr)
        return 3
    from compiler.program import is_program, parse_program
    try:
        if is_program(source):
            parse_program(source)
        elif is_spec_source(source):
            _load_spec(args.source)
        else:
            _load(args.source)
    except CompileError as exc:
        print(exc.format(str(args.source)), file=sys.stderr)
        return 2
    print(f"{args.source}: ok")
    return 0


def _cmd_explain(args) -> int:
    from chains import get_chain
    from compiler.__main__ import _load_spec
    try:
        spec, _ = _load_spec(args.source)
    except CompileError as exc:
        print(exc.format(str(args.source)), file=sys.stderr)
        _hint_other_command(args.source, "explain")
        return 2
    report = {
        "chain": spec.chain,
        "spec": spec.name,
        "fidelity": "model-level",
        "verdict": "not_checked",
        "proof_goals": [o.name for o in spec.obligations],
        "not_modeled": get_chain(spec.chain).ABSTRACTS,
        "checked_u64_helpers_preserved": False if spec.helpers else None,
        "bytecode_verified": False,
        "on_chain_verified": False,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f"{spec.name} ({spec.chain}): model-level; no proof run")
        for goal in report["proof_goals"]:
            print(f"  Pending check: {goal}")
        print(f"Outside this model: {report['not_modeled']}.")
        if spec.helpers:
            print("Helpers use unbounded Nat in Lean, not checked u64.")
        print("No bytecode or on-chain verification.")
    return 0


def _compact_snapshot(source):
    from compiler.compact import compact_source
    compacted = compact_source(source)
    return {
        "status": "ok",
        "source_bytes": len(source.encode("utf-8")),
        "compact_bytes": len(compacted.encode("utf-8")),
        "source": compacted,
    }


def _watch_compact(path, interval=0.2):
    last = None
    while True:
        try:
            raw = path.read_bytes()
            current = ("source", raw)
        except OSError as exc:
            current = ("unavailable", str(exc))
        if current != last:
            last = current
            try:
                if current[0] == "unavailable":
                    report = {"status": "unavailable", "error": current[1]}
                else:
                    report = _compact_snapshot(current[1].decode("utf-8"))
            except (CompileError, UnicodeError) as exc:
                diagnostic = exc.format(str(path)) if isinstance(exc, CompileError) else str(exc)
                report = {"status": "invalid", "error": diagnostic}
            yield report
        time.sleep(interval)


def _cmd_compact(args) -> int:
    if args.watch:
        try:
            for report in _watch_compact(args.source):
                print(json.dumps(report, ensure_ascii=True), flush=True)
        except KeyboardInterrupt:
            return 0
    try:
        report = _compact_snapshot(args.source.read_bytes().decode("utf-8"))
    except CompileError as exc:
        print(exc.format(str(args.source)), file=sys.stderr)
        return 2
    except UnicodeError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(report, ensure_ascii=True))
    else:
        sys.stdout.buffer.write(report["source"].encode("utf-8"))
    return 0


def _sbpf_emitters():
    from compiler.sbpf_canary import compile_sbpf
    from compiler.program_sbpf import compile_program_elf
    from compiler.sbpf_hello import compile_hello
    from compiler.sbpf_counter import compile_counter
    from compiler.sbpf_anton import compile_anton
    from compiler.sbpf_token import compile_token
    from compiler.sbpf_supply import compile_supply
    from compiler.sbpf_lifecycle import compile_lifecycle
    from compiler.sbpf_pda_cpi import compile_pda_cpi
    from compiler.sbpf_finance import compile_finance
    from compiler.sbpf_finance_full import compile_finance_full
    from compiler.sbpf_vault import compile_vault
    from compiler.sbpf_payment import compile_payment
    from compiler.sbpf_wide_expr import compile_wide_expr
    from compiler.sbpf_draft_amm import compile_draft_amm
    from compiler.sbpf_schedule_b import compile_schedule_b
    from compiler.sbpf_x402_release import compile_x402_release
    from compiler.sbpf_pq_gate import compile_pq_gate
    from compiler.sbpf_pq_registry_gate import compile_pq_registry_gate

    def _emit_lifecycle(src_text):
        supply_path = Path(__file__).resolve().parent.parent / "stdlib" / "token_supply.crust"
        return compile_lifecycle(src_text, supply_path.read_text(encoding="utf-8"))

    return {
        "sbpf-canary": compile_sbpf,
        "sbpf-hello": compile_hello,
        "sbpf-program": compile_program_elf,
        "sbpf-counter": compile_counter,
        "sbpf-anton": compile_anton,
        "sbpf-token": compile_token,
        "sbpf-token-supply": compile_supply,
        "sbpf-lifecycle": _emit_lifecycle,
        "sbpf-pda-cpi": compile_pda_cpi,
        "sbpf-finance": compile_finance,
        "sbpf-wide-expr": compile_wide_expr,
        "sbpf-finance-full": compile_finance_full,
        "sbpf-payment": compile_payment,
        "sbpf-ctc1-vault": compile_vault,
        "sbpf-draft-amm": compile_draft_amm,
        "sbpf-schedule-b": compile_schedule_b,
        "sbpf-x402-release": compile_x402_release,
        "sbpf-pq-gate": compile_pq_gate,
        "sbpf-pq-registry-gate": compile_pq_registry_gate,
    }


def _emit_sbpf(target, source, out, network="both") -> int:
    emit = _sbpf_emitters()[target]
    try:
        if target == "sbpf-program":
            from compiler.program_sbpf import compile_program_elf
            artifact = compile_program_elf(source.read_text(encoding="utf-8"), network)
        else:
            artifact = emit(source.read_text(encoding="utf-8"))
        # Exclusive creation avoids replacing input or an existing build.
        with out.open("xb") as dest:
            dest.write(artifact)
    except CompileError as exc:
        print(exc.format(str(source)), file=sys.stderr)
        return 2
    except (OSError, UnicodeError) as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    if target in ("sbpf-payment", "sbpf-ctc1-vault", "sbpf-draft-amm", "sbpf-schedule-b",
                  "sbpf-x402-release", "sbpf-pq-gate", "sbpf-pq-registry-gate"):
        print("Local fixture only. Do not deploy or fund.", file=sys.stderr)
    print(f"{out}: {len(artifact)} bytes (experimental sBPF v3: {target})")
    return 0


NEEDS_Z3 = ("crust: proofs need the pinned Z3 solver: python3 -m pip install --only-binary=:all: --require-hashes "
            "-r native/requirements-install.lock (from a checkout), or pass --no-proof")


def _version() -> str:
    """The version, with the commit when the installer recorded one."""
    from compiler.version import __version__
    mark = ROOT.parent / ".crust-install"
    try:
        commit = mark.read_text(encoding="utf-8").strip() if ROOT.name == "src" else ""
    except (OSError, UnicodeError):
        commit = ""
    return f"crust {__version__}" + (f" ({commit})" if commit else "")


def _cmd_python(arguments) -> int:
    """Run a script with this toolchain's Python, so ``import crust_sdk`` works."""
    import os
    import subprocess
    if getattr(sys, "frozen", False):
        print("crust: 'crust python' needs an installed checkout, not the single-file binary", file=sys.stderr)
        return 3
    paths = [str(ROOT / "sdk/python"), str(ROOT)] + [p for p in [os.environ.get("PYTHONPATH")] if p]
    return subprocess.run([sys.executable, *arguments], env=dict(os.environ, PYTHONPATH=os.pathsep.join(paths))).returncode


def _cmd_studio(args) -> int:
    """Run Studio on this machine and open it, with FILE in the editor."""
    import base64
    import threading
    import webbrowser
    import zlib
    if getattr(sys, "frozen", False):
        print("crust: 'crust studio' needs an installed checkout, not the single-file binary. "
              "Use https://studio.crust.trade", file=sys.stderr)
        return 3
    if not 1 <= args.port <= 65535:
        print("crust: --port must be between 1 and 65535", file=sys.stderr)
        return 2
    url = f"http://127.0.0.1:{args.port}/"
    if args.file:
        from urllib.parse import quote
        try:
            source = Path(args.file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"crust: cannot read {args.file}: {exc}", file=sys.stderr)
            return 3
        if len(source) > 16384:
            print("crust: Studio opens files of up to 16384 characters", file=sys.stderr)
            return 2
        packed = base64.urlsafe_b64encode(zlib.compress(source.encode())).decode().rstrip("=")
        url += f"#name={quote(Path(args.file).name)}&code={packed}"
    from studio.__main__ import LocalHandler, StudioServer
    try:
        server = StudioServer(("127.0.0.1", args.port), LocalHandler)
    except OSError as exc:
        print(f"crust: cannot use port {args.port}: {exc}. Try --port {args.port % 65535 + 1}", file=sys.stderr)
        return 3
    server.public_mode, server.site = False, "studio"
    print(f"Crust Studio: {url}\nOnly this machine can open it. Press Ctrl+C to stop.", flush=True)
    if not args.no_open:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()
    return 0


def _check_program_receipt(args, source) -> int:
    """Prove the program again and compare it with a saved receipt."""
    try:
        from verify.program import check_receipt
    except ImportError:
        print(NEEDS_Z3, file=sys.stderr)
        return 3
    try:
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"crust: cannot read {args.receipt}: {exc}", file=sys.stderr)
        return 3
    wrong = check_receipt(source, receipt)
    if args.json:
        print(json.dumps({"matches": not wrong, "differences": wrong}, indent=2))
    elif wrong:
        print("\n".join(["DOES NOT MATCH", *(f"  {w}" for w in wrong)]))
    else:
        print(f"MATCHES: proved again, {len(receipt['rules'])} rules, the same {receipt['elf_bytes']} bytes\n"
              f"  program {receipt['elf_sha256']}")
    return 1 if wrong else 0


def _cmd_program(args) -> int:
    """Compile your own program, prove it, and write the results only if the proof holds."""
    from compiler.program import idl
    from compiler.program_sbpf import compile_program
    try:
        source = args.source.read_text(encoding="utf-8")
        if args.receipt:
            if args.out_dir or args.no_proof or args.optimize or args.network != "both":
                print("crust: --receipt takes the network and --optimize from the receipt and writes nothing", file=sys.stderr)
                return 2
            return _check_program_receipt(args, source)
        build = compile_program(source, args.network, args.optimize)
    except CompileError as exc:
        print(exc.format(str(args.source)), file=sys.stderr)
        _hint_other_command(args.source, "program")
        return 2
    except (OSError, UnicodeError) as exc:
        print(f"crust: cannot read {args.source}: {exc}", file=sys.stderr)
        return 3
    name, row = build.program.name, None
    if not args.no_proof:
        try:
            from verify.program import prove_program, report
        except ImportError:
            print(NEEDS_Z3, file=sys.stderr)
            return 3
        row = prove_program(source, build, args.network, max(1, args.jobs), args.optimize)
        print(json.dumps(row, indent=2) if args.json else report(row, str(args.source)))
    proved = row is None or row["status"] == "proved"
    if args.out_dir:
        files = {}
        if row:
            files[f"{name}.proof.json"] = (json.dumps(row, indent=2) + "\n").encode()
        if proved:
            files[f"{name}.so"] = build.elf
            files[f"{name}.idl.json"] = (json.dumps(idl(build.program), indent=2) + "\n").encode()
        try:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            for stale in (f"{name}.so", f"{name}.idl.json", f"{name}.proof.json"):
                (args.out_dir / stale).unlink(missing_ok=True)
            for file, data in files.items():
                (args.out_dir / file).write_bytes(data)
        except OSError as exc:
            print(f"crust: {exc}", file=sys.stderr)
            return 3
        if not args.json:
            print(f"Wrote {', '.join(sorted(files))} to {args.out_dir}")
    if row is None:
        print(f"{name}: {len(build.elf)} bytes, NOT PROVED (--no-proof)", file=sys.stderr)
    return 0 if proved else 1


def _cmd_link(args) -> int:
    """Link Crust modules into one native program, prove it, and write it only if the proof holds."""
    from compiler.link import LinkError, build_receipt, compile_modules, link
    modules, names = [], set()
    for path in args.sources:
        if path.stem in names:
            print(f"crust: two modules are named {path.stem}", file=sys.stderr)
            return 2
        names.add(path.stem)
        try:
            modules.append((path.stem, path.read_text(encoding="utf-8")))
        except (OSError, UnicodeError) as exc:
            print(f"crust: cannot read {path}: {exc}", file=sys.stderr)
            return 3
    try:
        objects = compile_modules(modules)
        linked = link(objects, args.entry)
    except (CompileError, LinkError) as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    try:
        from verify.linked import prove
        from verify.wide_expr import Unproved
    except ImportError:
        print(NEEDS_Z3, file=sys.stderr)
        return 3
    try:
        proof = prove([source for _, source in modules], args.entry, linked.elf)
    except Unproved as exc:
        print(f"crust: NOT PROVED: {exc}. Nothing was written.", file=sys.stderr)
        return 1
    # Path counts can differ between solver versions, so they stay out of the receipt.
    receipt = build_receipt(modules, objects, linked, {k: v for k, v in proof.items() if k != "paths"})
    text = json.dumps(receipt, indent=2) + "\n"
    try:
        if args.check and json.loads(args.check.read_text(encoding="utf-8")) != receipt:
            print(f"crust: this build does not match {args.check}. Nothing was written.", file=sys.stderr)
            return 1
        for path, data in ((args.out, linked.elf), (args.receipt, text.encode())):
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
    except (OSError, ValueError) as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(text, end="")
        return 0
    print(f"PROVED {args.entry}: {len(linked.elf)} bytes, sha256 {receipt['elf_sha256']}")
    for part in linked.layout:
        also = f" (also {', '.join(part['merged'])})" if part["merged"] else ""
        print(f"  {part['offset']:6} {part['bytes']:6}  {part['symbol']}{also}")
    if linked.dropped:
        print(f"  left out: {', '.join(linked.dropped)}")
    if args.check:
        print(f"Matches {args.check}")
    return 0


def _cmd_bitcoin(args) -> int:
    """Compile a spending policy to a Bitcoin script, prove it, and write the results only if the proof holds."""
    from bitcoin.prove import prove
    from prover.engine import find_lean
    keys = {}
    for item in args.key:
        name, _, value = item.partition("=")
        if not value or name in keys:
            print("crust: give each key once, as --key NAME=PUBLIC_KEY", file=sys.stderr)
            return 2
        keys[name] = value
    lean = find_lean()
    if not lean:
        print("crust: this needs Lean. Set CRUST_LEAN or install elan (https://elan.lean-lang.org)", file=sys.stderr)
        return 3
    try:
        artifact, receipt = prove(args.source.read_text(encoding="utf-8"), keys, args.network, lean)
    except CompileError as exc:
        print(exc.format(str(args.source)), file=sys.stderr)
        return 2
    except (OSError, UnicodeError) as exc:
        print(f"crust: cannot read {args.source}: {exc}", file=sys.stderr)
        return 3
    name, proved = artifact["policy"], receipt["status"] == "proved"
    if args.out_dir:
        files = {f"{name}.bitcoin.json": artifact, f"{name}.proof.json": receipt}
        try:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            for file, data in files.items():
                (args.out_dir / file).unlink(missing_ok=True)
                if proved or data is receipt:
                    (args.out_dir / file).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"crust: {exc}", file=sys.stderr)
            return 3
    if args.json:
        print(json.dumps({"artifact": artifact if proved else None, "proof": receipt}, indent=2))
    elif proved:
        print(f"{name}: PROVED. {artifact['witness_script_bytes']}-byte Bitcoin script, for {args.network} only")
        for s in artifact["spends"]:
            who = f"{s['signatures']} of {', '.join(s['keys'])}" if len(s["keys"]) > 1 else s["keys"][0]
            wait = f", once the coin is {s['after_blocks']} blocks old" if s["after_blocks"] else ""
            print(f"  {s['name']}: signed by {who}{wait}")
        print(f"  nobody else can spend it\n  address {artifact['address']}")
    else:
        print(f"{name}: NOT PROVED: {receipt['reason']}", file=sys.stderr)
    return 0 if proved else 1


def _cmd_compile(args) -> int:
    from .sbpf_targets import SBPF_TARGET_NAMES
    if args.target in SBPF_TARGET_NAMES or args.target in ("sbpf-schedule-b", "sbpf-x402-release",
                                                             "sbpf-pq-gate", "sbpf-pq-registry-gate", "sbpf-program"):
        return _emit_sbpf(args.target, args.source, args.out, args.network)
    import compiler.__main__ as compiler_cli
    argv = ["compile", str(args.source)]
    if args.with_compact:
        argv.append("--with-compact")
    if args.chain:
        argv += ["--chain", args.chain]
        if args.out_dir:
            argv += ["--out-dir", str(args.out_dir)]
    else:
        argv += ["--target", args.target, "--out", str(args.out)]
    try:
        return {0: 0, 1: 2}.get(compiler_cli.main(argv), 3)
    except SystemExit as exc:  # argparse usage errors -> invalid
        return 2 if exc.code else 0


def _import_rootbit_abi(args) -> int:
    """Import ``rootbit-abi-1`` as a Crust manifest.

    The native wire is packed inputs, so this path does not emit an Anchor
    ``.crust`` skeleton or a discriminator-prefixed replay stub.
    """
    from compiler.abi_manifest import load_manifest
    from compiler.anchor_idl import AnchorIdlError
    profile = getattr(args, "profile", "compat")
    try:
        manifest = load_manifest(args.idl, abi_format="rootbit-abi-1", profile=profile)
    except AnchorIdlError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(manifest, indent=2))
        if not args.out_dir:
            return 0
    if args.check and not args.out_dir:
        ix = manifest["instructions"][0]
        label = "rootbit-abi-1" if profile == "compat" else f"rootbit-abi-1, profile {profile}"
        print(f"{args.idl}: ok ({label}, {len(manifest['instructions'])} instructions, "
              f"{len(ix['accounts'])} accounts, {len(manifest.get('errors') or [])} errors)")
        return 0
    if not args.out_dir:
        print("crust: idl-import requires --out-dir unless --check or --json",
              file=sys.stderr)
        return 2
    out = args.out_dir / "abi.json"
    if out.exists() and not args.force:
        print(f"crust: refusing to overwrite {out}", file=sys.stderr)
        return 2
    try:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    print(f"{args.idl}: wrote {out} "
          "(rootbit-abi-1 manifest; no .crust skeleton)")
    return 0


def _cmd_idl_import(args) -> int:
    from compiler.abi_manifest import load_json
    from compiler.anchor_idl import AnchorIdlError, load_idl
    from compiler.anchor_skeleton import write_skeleton
    from compiler.rootbit_abi import looks_like_rootbit_abi
    if getattr(args, "profile", "compat") == "abi-1.0":
        return _import_rootbit_abi(args)
    try:
        data = load_json(args.idl)
    except AnchorIdlError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    if looks_like_rootbit_abi(data):
        return _import_rootbit_abi(args)
    try:
        abi = load_idl(args.idl)
    except AnchorIdlError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(abi.to_manifest(), indent=2))
        if not args.out_dir:
            return 0
    if args.check and not args.out_dir:
        print(f"{args.idl}: ok ({len(abi.instructions)} instructions, "
              f"{len(abi.accounts)} accounts, {len(abi.errors)} errors)")
        return 0
    if not args.out_dir:
        print("crust: idl-import requires --out-dir unless --check or --json",
              file=sys.stderr)
        return 2
    try:
        written = write_skeleton(abi, args.out_dir, force=args.force)
    except AnchorIdlError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    print(f"{args.idl}: wrote {written['crust']}, {written['abi']}, {written['replay']}")
    return 0


def _cmd_idl_export(args) -> int:
    from compiler.abi_manifest import load_manifest
    from compiler.anchor_idl import AnchorIdlError
    from compiler.idl_export import dumps, export_idl
    try:
        manifest = load_manifest(
            args.abi,
            abi_format=getattr(args, "abi_format", None),
            profile=getattr(args, "profile", "compat"),
        )
        payload = export_idl(manifest, args.format)
    except AnchorIdlError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    text = dumps(payload)
    if args.out:
        try:
            if args.out.exists() and not args.force:
                print(f"crust: refusing to overwrite {args.out}", file=sys.stderr)
                return 2
            args.out.write_text(text, encoding="utf-8")
        except OSError as exc:
            print(f"crust: {exc}", file=sys.stderr)
            return 3
        print(f"{args.abi}: wrote {args.format} IDL -> {args.out}")
        return 0
    sys.stdout.write(text)
    return 0


def _cmd_client_gen(args) -> int:
    from compiler.abi_manifest import load_manifest
    from compiler.anchor_idl import AnchorIdlError
    from compiler.client_gen import write_clients
    try:
        manifest = load_manifest(
            args.abi,
            abi_format=getattr(args, "abi_format", None),
            profile=getattr(args, "profile", "compat"),
        )
        written = write_clients(manifest, args.out_dir, force=args.force)
    except AnchorIdlError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    print(f"{args.abi}: wrote {written['rust_lib']}, {written['cpi_lib']}, {written['ts_client']}")
    return 0


def _parse_against(values) -> dict:
    against = {}
    for item in values or []:
        if "=" not in item:
            raise ValueError(f"--against expects name=elf, got {item!r}")
        name, path = item.split("=", 1)
        if not name or not path:
            raise ValueError(f"--against expects name=elf, got {item!r}")
        against[name] = Path(path)
    return against


def _cmd_bench(args) -> int:
    from native.bench import BenchError, dumps, markdown_table, run_bench
    try:
        against = _parse_against(args.against)
        receipt = run_bench(args.demo, against=against, manifest_path=args.manifest)
    except (BenchError, ValueError) as exc:
        print(f"crust bench: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"crust bench: {exc}", file=sys.stderr)
        return 3
    except OSError as exc:
        print(f"crust bench: {exc}", file=sys.stderr)
        return 3
    if args.elf_out:
        # Recompile the demo ELF for the caller; comparison ELFs stay inputs.
        from native.bench import _compile_demo
        image, _, _ = _compile_demo(receipt["demo"])
        try:
            if args.elf_out.exists() and not args.force:
                print(f"crust bench: refusing to overwrite {args.elf_out}", file=sys.stderr)
                return 2
            args.elf_out.write_bytes(image)
        except OSError as exc:
            print(f"crust bench: {exc}", file=sys.stderr)
            return 3
    payload = dumps(receipt)
    if args.out:
        try:
            if args.out.exists() and not args.force:
                print(f"crust bench: refusing to overwrite {args.out}", file=sys.stderr)
                return 2
            args.out.write_text(payload, encoding="utf-8")
            print(f"receipt -> {args.out}", file=sys.stderr)
        except OSError as exc:
            print(f"crust bench: {exc}", file=sys.stderr)
            return 3
    if args.json:
        sys.stdout.write(payload)
    else:
        sys.stdout.write(markdown_table(receipt))
    if not receipt.get("same_vm_comparable"):
        return 2
    return 0


def _cmd_prove(args) -> int:
    from prover.engine import ProverError, prove_spec, receipt_bytes
    try:
        receipt = prove_spec(args.source)
    except ProverError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        _hint_other_command(args.source, "prove")
        return 2
    except OSError as exc:
        print(f"crust: {exc}", file=sys.stderr)
        return 3
    for record in receipt["obligations"]:
        line = (f"{record['name']}: {record['status']}"
                + (f" via {record['backend']}" if record["backend"] else ""))
        if record["reason"]:
            line += f" — {record['reason']}"
        print(line)
    summary = receipt["summary"]
    if args.out:
        args.out.write_bytes(receipt_bytes(receipt))
        print(f"receipt -> {args.out}")
    if summary["verified"]:
        print(f"VERIFIED: {summary['proved']}/{summary['total']} "
              "obligations proved (model-level)")
        return 0
    print(f"NOT VERIFIED: {summary['proved']}/{summary['total']} proved, "
          f"{summary['failed']} failed, "
          f"{summary['not_attempted']} not attempted (model-level)")
    return 3


def _cmd_verify(args) -> int:
    from prover.engine import verify_receipt
    try:
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"crust: cannot read receipt: {exc}", file=sys.stderr)
        return 3
    code, messages = verify_receipt(receipt)
    stream = sys.stdout if code == 0 else sys.stderr
    for message in messages:
        print(message, file=stream)
    return code


def _cmd_verify_artifact(args) -> int:
    from verify.abi import AbiError
    from verify.artifact import receipt_bytes, verdict_exit_code, verify_artifact
    try:
        receipt = verify_artifact(
            args.elf,
            abi=args.abi,
            spec=args.spec,
            vectors=args.vectors,
            opcode=args.opcode,
            crust_spec=args.crust_spec,
            timeout_ms=args.timeout_ms,
            replay=not args.no_replay,
            symbolic=not args.no_symbolic,
        )
    except AbiError as exc:
        print(f"crust verify-artifact: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"crust verify-artifact: {exc}", file=sys.stderr)
        return 3
    except OSError as exc:
        print(f"crust verify-artifact: {exc}", file=sys.stderr)
        return 3
    payload = receipt_bytes(receipt)
    if args.out:
        args.out.write_bytes(payload)
        print(f"receipt -> {args.out}", file=sys.stderr)
    if args.json or not args.out:
        sys.stdout.write(payload.decode("utf-8"))
    else:
        print(f"ELF {receipt['elf_sha256']}")
        print(f"replay: {receipt['replay']['status']}"
              + (f" ({receipt['replay']['reason']})" if receipt["replay"].get("reason") else ""))
        symbolic = receipt["symbolic"]
        line = f"symbolic: {symbolic['status']}"
        if symbolic.get("reason"):
            line += f" ({symbolic['reason']})"
        print(line)
        print(receipt["claim"])
        print("bytecode_verified:", receipt["bytecode_verified"])
        print("on_chain_verified: false")
    return verdict_exit_code(receipt, require_proved=args.require_proved)


def _cmd_gate(args) -> int:
    from prover.gate import run_gate
    return 0 if run_gate() == 0 else 3


def _cmd_pq(args) -> int:
    from .pq import payload_for, verify
    try:
        statement, payload = payload_for(args.artifact, args.network)
        if args.pq_command == "payload":
            with args.out.open("xb") as f:
                f.write(payload)
            print(json.dumps(statement, sort_keys=True))
            return 0
        result = verify(statement, payload, args.trusted_key, args.signature)
        print(json.dumps(result, sort_keys=True))
        return 0 if result["signature_verified"] else 2
    except (ImportError, OSError, ValueError) as exc:
        print(f"crust pq: {exc}", file=sys.stderr)
        return 3


def _cmd_omni(args) -> int:
    from compiler.omnichain import compile_omni
    try:
        report = compile_omni(args.source.read_text(encoding="utf-8"), args.out_dir)
    except CompileError as exc:
        print(exc.format(str(args.source)), file=sys.stderr)
        return 2
    except (OSError, UnicodeError) as exc:
        print(f"crust omni: {exc}", file=sys.stderr)
        return 3
    print(json.dumps(report, sort_keys=True))
    return 0


def _cmd_templates(args) -> int:
    from .codegen import list_templates
    items = list_templates()
    if args.json:
        print(json.dumps(items, indent=2))
    else:
        for t in items:
            print(f"{t['id']:18s} [{t['chain']:8s} | {t['target']:18s}] {t['title']}")
    return 0


def _cmd_build(args) -> int:
    from .sbpf_targets import list_sbpf_targets, resolve_sbpf_target
    if args.list_targets:
        items = list_sbpf_targets()
        if args.json:
            print(json.dumps(items, indent=2))
        else:
            print("Native sBPF v3 targets (experimental; not a general Solana compiler)")
            print(f"{'target':18s} {'kind':16s} source shape")
            for item in items:
                print(f"{item['name']:18s} {item['kind']:16s} {item['source_shape']}")
                print(f"{'':18s} {'':16s} example: {item['example_source']}")
        return 0
    try:
        target = resolve_sbpf_target(args.target, args.kernel)
    except ValueError as exc:
        print(f"crust build: {exc}", file=sys.stderr)
        return 2
    return _emit_sbpf(target, args.source, args.out, args.network)


def _cmd_new(args) -> int:
    from .codegen import generate_code
    params = {}
    if args.greeting:
        params["greeting"] = args.greeting
    if args.seed:
        params["seed"] = args.seed
    if args.amount:
        params["amount"] = args.amount
    if args.name:
        params["policy_name"] = args.name
    try:
        generated = generate_code(args.template, params)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(generated["source"], encoding="utf-8")
            print(f"generated {args.out} ({generated['target']})")
        else:
            sys.stdout.write(generated["source"])
        return 0
    except ValueError as exc:
        print(f"crust new: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"crust new: {exc}", file=sys.stderr)
        return 3


def _cmd_solana(args) -> int:
    from .solana_ops import (
        cluster_info,
        deploy_program,
        generate_keypair,
        get_balance,
        inspect_elf,
        request_airdrop,
    )
    try:
        if args.solana_command == "info":
            print(json.dumps(cluster_info(args.cluster, args.rpc_url), indent=2))
            return 0
        if args.solana_command == "keygen":
            kp = generate_keypair()
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(kp["secret_key_array"]) + "\n", encoding="utf-8")
                try:
                    args.out.chmod(0o600)
                except OSError:
                    pass
                print(json.dumps({"pubkey": kp["pubkey"], "keypair_path": str(args.out)}, indent=2))
            else:
                print(json.dumps({"pubkey": kp["pubkey"], "secret_key_array": kp["secret_key_array"]}, indent=2))
            return 0
        if args.solana_command == "balance":
            print(json.dumps(get_balance(args.cluster, args.pubkey, args.rpc_url), indent=2))
            return 0
        if args.solana_command == "airdrop":
            print(json.dumps(request_airdrop(args.cluster, args.pubkey, args.sol, args.rpc_url), indent=2))
            return 0
        if args.solana_command == "inspect":
            print(json.dumps(inspect_elf(args.program.read_bytes()), indent=2))
            return 0
        if args.solana_command == "deploy":
            kp_data = args.keypair.read_text(encoding="utf-8") if args.keypair else None
            prog_kp = args.program_keypair.read_text(encoding="utf-8") if args.program_keypair else None
            res = deploy_program(
                elf_bytes=args.program.read_bytes(),
                cluster=args.cluster,
                keypair=kp_data,
                program_keypair=prog_kp,
                confirm_mainnet=args.confirm_mainnet,
                rpc_url_override=args.rpc_url,
            )
            print(json.dumps(res, indent=2))
            return 0
    except ValueError as exc:
        print(f"crust solana: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"crust solana: {exc}", file=sys.stderr)
        return 3
    return 2


def _cmd_github(args) -> int:
    from .github_ops import push_to_github, scaffold_repo_files, write_scaffold
    try:
        source = args.source.read_text(encoding="utf-8")
        files = scaffold_repo_files(
            name=args.name,
            source=source,
            target=args.target,
            chain=args.chain,
            cluster=args.cluster,
        )
        if args.github_command == "scaffold":
            written = write_scaffold(args.out_dir, files)
            print(json.dumps({"out_dir": str(args.out_dir), "files": written}, indent=2))
            return 0
        if args.github_command == "push":
            res = push_to_github(
                files=files,
                repo=args.repo,
                branch=args.branch,
                private=args.private,
                trigger_workflow=args.trigger_workflow,
            )
            print(json.dumps(res, indent=2))
            return 0
    except ValueError as exc:
        print(f"crust github: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"crust github: {exc}", file=sys.stderr)
        return 3
    return 2


def _cmd_ctc1_preview(args) -> int:
    from native.ctc1_developer_preview import preview
    try:
        receipt = preview(
            args.out_dir,
            agave=args.agave,
            validator=args.validator,
            lean=args.lean,
        )
    except Exception as exc:
        print(f"crust ctc1-preview: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(receipt, indent=2))
    return 0


def _cmd_x402_preview(args) -> int:
    from native.x402_preview import PreviewError, preview
    try:
        preview(args.out_dir, agave=args.agave or bool(args.validator), validator=args.validator)
    except (PreviewError, OSError) as exc:
        print(f"crust x402-preview: {exc}", file=sys.stderr)
        return 1
    return 0


def _cmd_cu_report(args) -> int:
    from verify.cu_report import (
        CuReportError,
        analyze_elf,
        compare_reports,
        dumps,
        format_compare,
        format_report,
    )

    def load(path):
        try:
            return path.read_bytes()
        except OSError as exc:
            print(f"crust cu-report: cannot read {path}: {exc}", file=sys.stderr)
            return None

    left_bytes = load(args.elf_path)
    if left_bytes is None:
        return 3
    right_bytes = None
    if args.compare is not None:
        right_bytes = load(args.compare)
        if right_bytes is None:
            return 3
    try:
        left = analyze_elf(left_bytes, path=str(args.elf_path), include_asm=args.asm)
        if right_bytes is None:
            report = left
            text = format_report(left, asm=args.asm)
        else:
            right = analyze_elf(right_bytes, path=str(args.compare), include_asm=args.asm)
            report = compare_reports(left, right)
            text = format_compare(report, asm=args.asm)
    except CuReportError as exc:
        print(f"crust cu-report: {exc}", file=sys.stderr)
        return 2
    if args.json:
        sys.stdout.write(dumps(report))
    else:
        sys.stdout.write(text)
    return 0


def _cmd_check_c(args) -> int:
    from crust_c.cli import cmd_check_c
    return cmd_check_c(args)


def _cmd_prove_c(args) -> int:
    from crust_c.cli import cmd_prove_c
    return cmd_prove_c(args)


def _cmd_verify_c(args) -> int:
    from crust_c.cli import cmd_verify_c
    return cmd_verify_c(args)


def _cmd_note(args) -> int:
    from .note import (NoteError, PROFILE, check_note, init_note, validate_receipt,
                       write_outputs)
    if args.note_command == "init":
        try:
            written = init_note(args.dir, chain=args.chain, note_id=args.id,
                                title=args.title, force=args.force)
        except NoteError as exc:
            print(f"crust note: {exc}", file=sys.stderr)
            return 2
        except (OSError, FileExistsError) as exc:
            print(f"crust note: {exc}", file=sys.stderr)
            return 3
        for name in written:
            print(f"{args.dir / name}")
        print(f"{PROFILE} note scaffolded; run ./check.sh quick in {args.dir}")
        return 0
    if args.note_command == "validate":
        try:
            receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print(f"crust note: cannot read receipt: {exc}", file=sys.stderr)
            return 3
        errors = validate_receipt(receipt, note_dir=args.note)
        for e in errors:
            print(e, file=sys.stderr)
        if errors:
            return 2
        print(f"{args.receipt}: valid {PROFILE} receipt, verdict {receipt['verdict']}")
        return 0
    try:
        receipt = check_note(args.dir, mode=args.mode, online=args.online)
    except NoteError as exc:
        print(f"crust note: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"crust note: {exc}", file=sys.stderr)
        return 3
    out = write_outputs(args.dir, receipt, out=args.out, soundness=not args.no_soundness)
    if args.json:
        sys.stdout.write(json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    else:
        for cls, items in receipt["evidence"].items():
            print(f"[{cls}]")
            for item in items:
                line = f"  {item['id']} ({item['kind']}): {item['label']}"
                if item.get("reason"):
                    line += f" - {item['reason']}"
                print(line)
        for c in receipt["claims"]:
            print(f"{c['id']} [{c['class']}]: {c['status']}")
        for e in receipt["structure_errors"]:
            print(f"structure: {e}")
        print(f"receipt -> {out}")
        print(f"verdict: {receipt['verdict']} ({args.mode})")
    if receipt["verdict"] == "fail":
        return 2
    if receipt["verdict"] == "incomplete" and args.mode == "full":
        return 3
    return 0


def _cmd_eval(args) -> int:
    """Run one function under the SDK sandbox (sdk/crust-native/sandbox).

    The per-run receipt (schema crust/sdk-sandbox-receipt/v1) is the
    default output, so every client-side evaluation ships a verifiable
    record of exactly what ran: source/IR digests, typed inputs, limits,
    fuel consumed, and the outcome. --value-only prints just the outcome
    value for scripting. Exit codes mirror the SDK's own offline CLI
    (sandbox-run.py): 0 ok, 1 typed sandbox error (receipt still
    printed), 2 bad ARGS, 3 unreadable source.
    """
    sdk_dir = Path(__file__).resolve().parent.parent / "sdk" / "crust-native"
    if str(sdk_dir) not in sys.path:
        sys.path.insert(0, str(sdk_dir))
    from sandbox import run
    try:
        source = args.source.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"crust: cannot read {args.source}: {exc}", file=sys.stderr)
        return 3
    try:
        call_args = json.loads(args.args)
        if not isinstance(call_args, list):
            raise ValueError("ARGS must be a JSON array")
    except ValueError as exc:
        print(f"crust: bad ARGS: {exc}", file=sys.stderr)
        return 2
    result = run(source, args.function, call_args, fuel=args.fuel,
                 memory=args.memory, max_depth=args.max_depth)
    if args.value_only:
        if result.ok:
            print(json.dumps(result.value, ensure_ascii=False))
            return 0
        print(json.dumps(result.error.to_outcome(), sort_keys=True),
              file=sys.stderr)
        return 1
    print(json.dumps(result.receipt, sort_keys=True, indent=2))
    return 0 if result.ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="crust",
        description="Crust toolchain client: generate, check, compile, prove, "
                    "verify, check-c, prove-c, verify-c, verify-artifact, profile sBPF CU, "
                    "run the CTC1 Rust preview, "
                    "run E2B sandboxes, and deploy to Solana/GitHub.")
    parser.add_argument("--version", action="version", version=_version())
    # Without a metavar, argparse repeats every command name in each usage line.
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    p = sub.add_parser("python", help="run a Python script that uses crust_sdk")
    p.add_argument("arguments", nargs="*", help="the script and its arguments, passed on as they are")
    p = sub.add_parser("studio", help="open the browser editor on this machine")
    p.add_argument("file", nargs="?", help="a .crust file to open in it")
    p.add_argument("--port", type=int, default=8040)
    p.add_argument("--no-open", action="store_true", help="print the address instead of opening a browser")
    p.set_defaults(func=_cmd_studio)
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["python"] and argv[1:2] not in (["-h"], ["--help"]):
        return _cmd_python(argv[1:])            # before argparse, which would read the script's own options
    p = sub.add_parser("check", help="parse and type-check a .crust file")
    p.add_argument("source", type=Path)
    p.set_defaults(func=_cmd_check)
    p = sub.add_parser("explain", help="show proof goals and model limits without running proofs")
    p.add_argument("source", type=Path)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_explain)
    p = sub.add_parser("compact", help="strip source trivia without changing tokens")
    p.add_argument("source", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true")
    mode.add_argument("--watch", action="store_true", help="emit JSON lines as the file is saved")
    p.set_defaults(func=_cmd_compact)
    from .sbpf_targets import SBPF_FAMILY, SBPF_KERNELS, SBPF_TARGET_NAMES
    p = sub.add_parser("compile", help="compile a .crust file")
    p.add_argument("source", type=Path)
    p.add_argument("--target", choices=[
        "python", "ir-json", *SBPF_TARGET_NAMES, "sbpf-schedule-b", "sbpf-x402-release",
        "sbpf-pq-gate", "sbpf-pq-registry-gate", "sbpf-program",
    ])
    p.add_argument("--out", type=Path)
    p.add_argument("--chain",
                   choices=["solana", "bitcoin", "ethereum", "zcash", "cardano"])
    p.add_argument("--out-dir", type=Path)
    p.add_argument("--with-compact", action="store_true", help="also emit compact source for chain specs")
    p.add_argument("--network", choices=["devnet", "mainnet", "both"], default="both",
                   help="compile-time target for --target sbpf-program: emit only that network's "
                        "System Program account layout (default both)")
    p.set_defaults(func=_cmd_compile)
    p = sub.add_parser("program", help="compile your own Solana program and prove its rules")
    p.add_argument("source", type=Path)
    p.add_argument("--out-dir", type=Path, help="write the .so, IDL and proof receipt here")
    p.add_argument("--no-proof", action="store_true", help="compile only")
    p.add_argument("--receipt", type=Path, help="prove again and compare with this saved receipt")
    p.add_argument("--jobs", type=int, default=1, help="prove this many rules at a time (default 1)")
    p.add_argument("--json", action="store_true", help="print the full proof receipt")
    p.add_argument("--network", choices=["devnet", "mainnet", "both"], default="both",
                   help="compile and prove only this network's System Program account layout "
                        "(default both); the proof receipt names the target")
    p.add_argument("--optimize", action="store_true",
                   help="keep values in registers for fewer compute units; the proof covers the optimized bytes")
    p.set_defaults(func=_cmd_program)
    p = sub.add_parser("link", help="link Crust modules into one native program and prove the final bytes")
    p.add_argument("sources", nargs="+", type=Path, metavar="MODULE")
    p.add_argument("--entry", required=True, help="the function the program runs")
    p.add_argument("--out", type=Path, help="write the program here")
    p.add_argument("--receipt", type=Path, help="write the linking receipt here")
    p.add_argument("--check", type=Path, metavar="RECEIPT", help="fail unless this build matches a saved receipt")
    p.add_argument("--json", action="store_true", help="print the receipt")
    p.set_defaults(func=_cmd_link)
    p = sub.add_parser("bitcoin", help="compile a spending policy to a Bitcoin script and prove it (prototype, test network only)")
    p.add_argument("source", type=Path)
    p.add_argument("--key", action="append", default=[], metavar="NAME=PUBLIC_KEY", help="the public key for each key in the policy")
    p.add_argument("--network", choices=["regtest"], required=True, help="only Bitcoin's local test network for now")
    p.add_argument("--out-dir", type=Path, help="write the script, address and proof receipt here")
    p.add_argument("--json", action="store_true", help="print the artifact and the proof receipt")
    p.set_defaults(func=_cmd_bitcoin)
    p = sub.add_parser(
        "build",
        help="build a native sBPF v3 ELF; list targets with --list-targets",
    )
    p.add_argument("source", nargs="?", type=Path)
    p.add_argument(
        "--target",
        choices=[SBPF_FAMILY, *SBPF_TARGET_NAMES],
        help="sbpf family, or one specific sbpf-* target (same names as compile)",
    )
    p.add_argument(
        "--kernel",
        choices=[*SBPF_KERNELS, *SBPF_TARGET_NAMES],
        help="kernel name when --target sbpf (token, finance-full, ...)",
    )
    p.add_argument("--out", type=Path)
    p.add_argument("--list-targets", action="store_true",
                   help="list the 14 native sBPF targets and accepted source shapes")
    p.add_argument("--json", action="store_true", help="JSON output for --list-targets")
    p.add_argument("--network", choices=["devnet", "mainnet", "both"], default="both",
                   help="compile-time target for the sbpf-program kernel: emit only that network's "
                        "System Program account layout (default both)")
    p.set_defaults(func=_cmd_build)
    p = sub.add_parser("prove", help="compile and prove a chain spec")
    p.add_argument("source", type=Path)
    p.add_argument("--out", type=Path, help="write the receipt JSON here")
    p.set_defaults(func=_cmd_prove)
    p = sub.add_parser("verify", help="re-check a toolchain receipt")
    p.add_argument("receipt", type=Path)
    p.set_defaults(func=_cmd_verify)
    p = sub.add_parser("verify-artifact",
                       help="replay and symbolically check an sBPF ELF against an ABI profile")
    p.add_argument("elf", type=Path, help="sBPF .so or ELF path")
    p.add_argument("--abi", required=True,
                   help="built-in profile (finance, counter, checked-debit, hello) or layout JSON")
    p.add_argument("--spec", default=None,
                   help="built-in spec name, JSON predicate, or matching .crust profile")
    p.add_argument("--crust-spec", type=Path, default=None,
                   help="optional Crust source whose filename selects a built-in profile")
    p.add_argument("--vectors", type=Path, default=None, help="optional replay vectors JSON")
    p.add_argument("--opcode", type=int, default=None, help="opcode or discriminator word to fix")
    p.add_argument("--timeout-ms", type=int, default=60_000)
    p.add_argument("--out", type=Path, default=None, help="write the JSON receipt here")
    p.add_argument("--json", action="store_true", help="print the JSON receipt")
    p.add_argument("--no-replay", action="store_true")
    p.add_argument("--no-symbolic", action="store_true")
    p.add_argument("--require-proved", action="store_true",
                   help="exit 3 unless the symbolic verdict is proved")
    p.set_defaults(func=_cmd_verify_artifact)
    p = sub.add_parser("gate", help="run the frozen corpus gate")
    p.set_defaults(func=_cmd_gate)
    p = sub.add_parser(
        "eval",
        help="run one function in the SDK sandbox; prints the run receipt",
        epilog="Exit codes: 0 ok, 1 typed sandbox error (receipt still "
               "printed), 2 bad ARGS, 3 unreadable source.")
    p.add_argument("source", type=Path)
    p.add_argument("function", help="function name to run")
    p.add_argument("args", nargs="?", default="[]",
                   help="JSON array of arguments (default '[]')")
    p.add_argument("--fuel", type=int, default=100_000)
    p.add_argument("--memory", type=int, default=10_000)
    p.add_argument("--max-depth", type=int, default=100)
    p.add_argument("--value-only", action="store_true",
                   help="print only the outcome value instead of the receipt")
    p.set_defaults(func=_cmd_eval)
    p = sub.add_parser(
        "ctc1-preview",
        help="build CTC1, run the Rust LiteSVM fixtures, and write a scoped receipt",
    )
    p.add_argument("--out-dir", required=True, type=Path,
                   help="new directory for the ELF, logs, and receipt")
    p.add_argument("--agave", action="store_true",
                   help="also replay the same fixtures on solana-test-validator")
    p.add_argument("--validator", default=None,
                   help="path to solana-test-validator for --agave")
    p.add_argument("--lean", action="store_true",
                   help="run the CTC1 Lean exact-ELF certificate (about 10 minutes)")
    p.set_defaults(func=_cmd_ctc1_preview)
    p = sub.add_parser(
        "x402-preview",
        help="build the x402 escrow release, prove the binary, and replay it from Rust and TypeScript",
    )
    p.add_argument("--out-dir", required=True, type=Path,
                   help="new directory for the program, logs, and receipt")
    p.add_argument("--agave", action="store_true",
                   help="also replay on a local solana-test-validator")
    p.add_argument("--validator", default=None,
                   help="path to solana-test-validator; implies --agave")
    p.set_defaults(func=_cmd_x402_preview)
    from .rootbit_ops import (
        cmd_rootbit_audit,
        cmd_rootbit_compare,
        cmd_rootbit_compile,
        cmd_rootbit_pack,
        cmd_rootbit_peep,
        cmd_rootbit_unpack,
    )
    p = sub.add_parser(
        "rootbit-compile",
        help="lower supported Rootbit source or JSON IR through a Crust sBPF kernel",
    )
    p.add_argument("source", type=Path)
    p.add_argument("--kernel", choices=[
        "token", "counter", "draft-amm", "finance", "finance-full", "wide-expr",
    ])
    p.add_argument("--out", type=Path, help="output .so path")
    p.add_argument("--out-dir", type=Path, help="directory for .so, .crust, and receipt")
    p.add_argument("--crust-out", type=Path, help="write the emitted .crust source here")
    p.add_argument("--receipt", type=Path, help="write the JSON compile receipt here")
    p.add_argument("--fixtures", type=Path, help="LiteSVM fixture JSON")
    p.add_argument("--baseline", type=Path, help="baseline .so for size/CU delta")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_rootbit_compile)
    p = sub.add_parser(
        "rootbit-audit",
        help="audit an sBPF ELF and/or Rootbit source for lowering bottlenecks, including 32-bit limb splits",
    )
    p.add_argument("elf", nargs="?", type=Path)
    p.add_argument("--source", type=Path, help="optional Rootbit source or JSON IR")
    p.add_argument("--compare", type=Path, help="optional second ELF")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_rootbit_audit)
    p = sub.add_parser(
        "rootbit-compare",
        help="replay frozen inputs on two ELFs in LiteSVM, including rejections",
    )
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    p.add_argument("--profile", choices=["vault-coverage", "add-liquidity", "finance-full"],
                   required=True)
    p.add_argument("--seed", type=int, default=4242)
    p.add_argument("--generated", type=int, default=32)
    p.add_argument("--out", type=Path)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_rootbit_compare)
    p = sub.add_parser(
        "rootbit-peep",
        help="report or apply join-aware sBPF peephole rewrites",
    )
    p.add_argument("elf", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--verify", action="store_true",
                   help="LiteSVM differential check after the rewrite")
    p.add_argument("--profile", choices=["vault-coverage", "add-liquidity", "finance-full"],
                   default="finance-full")
    p.add_argument("--seed", type=int, default=4242)
    p.add_argument("--generated", type=int, default=16)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_rootbit_peep)
    p = sub.add_parser(
        "rootbit-pack",
        help="gzip an sBPF ELF for download size; does not change runtime CU",
    )
    p.add_argument("elf", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--receipt", type=Path)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_rootbit_pack)
    p = sub.add_parser(
        "rootbit-unpack",
        help="restore a packed ELF using the independently known raw SHA-256",
    )
    p.add_argument("gzip", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--expected-raw-sha256", required=True)
    p.set_defaults(func=cmd_rootbit_unpack)
    p = sub.add_parser("cu-report", help="static sBPF ELF CU profile and disassembly")
    p.add_argument("elf_path", type=Path)
    p.add_argument("--compare", type=Path, default=None, metavar="OTHER_ELF",
                   help="side-by-side diff against another sBPF ELF")
    p.add_argument("--json", action="store_true", help="deterministic JSON report")
    p.add_argument("--asm", action="store_true", help="include decoded sBPF disassembly")
    p.set_defaults(func=_cmd_cu_report)
    p = sub.add_parser(
        "idl-import",
        help="import an Anchor IDL or rootbit-abi-1 JSON into a Crust ABI manifest")
    p.add_argument("idl", type=Path)
    p.add_argument("--out-dir", type=Path)
    p.add_argument("--check", action="store_true",
                   help="validate discriminators and layouts without writing files")
    p.add_argument("--json", action="store_true", help="print the recovered ABI manifest")
    p.add_argument("--force", action="store_true", help="overwrite files in --out-dir")
    p.add_argument("--profile", choices=("compat", "abi-1.0"), default="compat",
                   help="validation profile for rootbit-abi-1 input (default compat; "
                        "use abi-1.0 for strict Rootbit ABI 1.0 parity)")
    p.set_defaults(func=_cmd_idl_import)
    p = sub.add_parser(
        "anchor-skeleton",
        help="alias for idl-import: Anchor IDL to Crust target skeleton")
    p.add_argument("idl", type=Path)
    p.add_argument("--out-dir", type=Path)
    p.add_argument("--check", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--profile", choices=("compat", "abi-1.0"), default="compat",
                   help="validation profile for rootbit-abi-1 input (default compat; "
                        "use abi-1.0 for strict Rootbit ABI 1.0 parity)")
    p.set_defaults(func=_cmd_idl_import)
    p = sub.add_parser(
        "idl-export",
        help="export abi.json, an Anchor IDL, or rootbit-abi-1 JSON as Anchor IDL or Codama JSON")
    p.add_argument("abi", type=Path,
                   help="crust/anchor-abi/v1 manifest, Anchor IDL, or rootbit-abi-1 JSON")
    p.add_argument("--format", choices=("anchor", "codama"), default="anchor")
    p.add_argument("--abi-format", choices=("auto", "rootbit-abi-1", "anchor"),
                   default="auto",
                   help="input ABI kind; auto detects rootbit-abi-1 from the format field")
    p.add_argument("--profile", choices=("compat", "abi-1.0"), default="compat",
                   help="validation profile for rootbit-abi-1 input (default compat; "
                        "use abi-1.0 for strict Rootbit ABI 1.0 parity)")
    p.add_argument("--out", type=Path, help="write the exported JSON here")
    p.add_argument("--force", action="store_true", help="overwrite --out")
    p.set_defaults(func=_cmd_idl_export)
    p = sub.add_parser(
        "client-gen",
        help="generate typed Rust, no_std CPI helpers, and TypeScript from abi.json or rootbit-abi-1")
    p.add_argument("abi", type=Path,
                   help="crust/anchor-abi/v1 manifest, Anchor IDL, or rootbit-abi-1 JSON")
    p.add_argument("--abi-format", choices=("auto", "rootbit-abi-1", "anchor"),
                   default="auto",
                   help="input ABI kind; auto detects rootbit-abi-1 from the format field")
    p.add_argument("--profile", choices=("compat", "abi-1.0"), default="compat",
                   help="validation profile for rootbit-abi-1 input (default compat; "
                        "use abi-1.0 for strict Rootbit ABI 1.0 parity)")
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=_cmd_client_gen)
    p = sub.add_parser(
        "bench",
        help="replay same-ABI sBPF ELFs in LiteSVM and write a verifiable receipt")
    p.add_argument("demo", nargs="?", choices=("draft-amm", "schedule-b"),
                   help="ready-to-run demo; omit when --manifest is set")
    p.add_argument("--manifest", type=Path, help="JSON bench manifest")
    p.add_argument("--against", action="append", default=[],
                   metavar="NAME=ELF",
                   help="comparison ELF sharing the demo ABI; repeatable")
    p.add_argument("--out", type=Path, help="write the JSON receipt here")
    p.add_argument("--elf-out", type=Path, help="write the compiled Crust ELF here")
    p.add_argument("--json", action="store_true", help="print the JSON receipt")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=_cmd_bench)
    from .pq import NETWORKS
    p = sub.add_parser("pq", help="offline ML-DSA-44 publisher-attestation tools")
    pq = p.add_subparsers(dest="pq_command", required=True)
    for name in ("payload", "verify"):
        a = pq.add_parser(name)
        a.add_argument("artifact", type=Path)
        a.add_argument("--network", choices=tuple(NETWORKS), required=True)
        if name == "payload":
            a.add_argument("--out", type=Path, required=True)
        else:
            a.add_argument("--trusted-key", type=Path, required=True)
            a.add_argument("--signature", type=Path, required=True)
        a.set_defaults(func=_cmd_pq)
    p = sub.add_parser("omni", help="compile an omni spec for Solana and Ethereum models")
    p.add_argument("source", type=Path)
    p.add_argument("--out-dir", type=Path, required=True)
    p.set_defaults(func=_cmd_omni)

    p = sub.add_parser("templates", help="list Crust code-generation templates across chains")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_templates)

    p = sub.add_parser("new", help="generate a .crust source file from a starter template")
    p.add_argument("template", help="template id (run `crust templates` to list)")
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--greeting", default=None)
    p.add_argument("--seed", default=None)
    p.add_argument("--amount", default=None)
    p.add_argument("--name", default=None)
    p.set_defaults(func=_cmd_new)

    p = sub.add_parser("solana", help="inspect and deploy native Crust sBPF programs to Solana EdgeNet/Devnet/Mainnet")
    sol = p.add_subparsers(dest="solana_command", required=True)
    a = sol.add_parser("info", help="fetch live cluster info and EdgeNet info.json telemetry")
    a.add_argument("--cluster", choices=["edgenet", "devnet", "mainnet-beta"], default="edgenet")
    a.add_argument("--rpc-url", default=None)
    a.set_defaults(func=_cmd_solana)
    a = sol.add_parser("keygen", help="generate a Solana Ed25519 keypair")
    a.add_argument("--out", type=Path, default=None)
    a.set_defaults(func=_cmd_solana)
    a = sol.add_parser("balance", help="check account balance on a Solana cluster")
    a.add_argument("pubkey")
    a.add_argument("--cluster", choices=["edgenet", "devnet", "mainnet-beta"], default="edgenet")
    a.add_argument("--rpc-url", default=None)
    a.set_defaults(func=_cmd_solana)
    a = sol.add_parser("airdrop", help="request faucet SOL on EdgeNet or Devnet")
    a.add_argument("pubkey")
    a.add_argument("--sol", type=float, default=2.0)
    a.add_argument("--cluster", choices=["edgenet", "devnet"], default="edgenet")
    a.add_argument("--rpc-url", default=None)
    a.set_defaults(func=_cmd_solana)
    a = sol.add_parser("inspect", help="inspect a compiled sBPF ELF .so binary")
    a.add_argument("program", type=Path)
    a.set_defaults(func=_cmd_solana)
    a = sol.add_parser("deploy", help="deploy a compiled sBPF .so binary to Solana")
    a.add_argument("program", type=Path)
    a.add_argument("--cluster", choices=["edgenet", "devnet", "mainnet-beta"], default="edgenet")
    a.add_argument("--keypair", type=Path, default=None)
    a.add_argument("--program-keypair", type=Path, default=None)
    a.add_argument("--rpc-url", default=None)
    a.add_argument("--confirm-mainnet", action="store_true")
    a.set_defaults(func=_cmd_solana)

    from .e2b_ops import cmd_e2b
    from e2b_runtime.runtime import OPS as E2B_OPS, REV as E2B_REV
    p = sub.add_parser("e2b", help="build and run isolated E2B Crust sandboxes and Crust Computer desktops")
    e2b_sub = p.add_subparsers(dest="e2b_command", required=True)
    a = e2b_sub.add_parser("status", help="check E2B runtime configuration")
    a.set_defaults(func=cmd_e2b)
    a = e2b_sub.add_parser("build-template", help="build a private E2B Crust template")
    a.add_argument("--alias", required=True)
    a.add_argument("--rev", default=E2B_REV)
    a.add_argument("--with-solana-cli", action="store_true")
    a.add_argument("--confirm-build", action="store_true")
    a.set_defaults(func=cmd_e2b)
    a = e2b_sub.add_parser("run", help="run an isolated Crust job in an E2B sandbox")
    a.add_argument("operation", choices=E2B_OPS)
    a.add_argument("--template", required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--source", type=Path, default=None)
    a.add_argument("--target", default=None)
    a.add_argument("--confirm-run", action="store_true")
    a.set_defaults(func=cmd_e2b)
    a = e2b_sub.add_parser("computer", help="launch a live E2B Crust Computer desktop with VNC browser stream")
    a.add_argument("--resolution", default="1280x720")
    a.add_argument("--timeout", type=int, default=600)
    a.add_argument("--url", default=None)
    a.set_defaults(func=cmd_e2b)

    p = sub.add_parser("github", help="scaffold and push Crust repos with E2B + Solana GitHub Actions workflows")
    gh_sub = p.add_subparsers(dest="github_command", required=True)
    for subname in ("scaffold", "push"):
        a = gh_sub.add_parser(subname)
        a.add_argument("source", type=Path)
        a.add_argument("--name", required=True)
        a.add_argument("--target", default="sbpf-token")
        a.add_argument("--chain", default="solana")
        a.add_argument("--cluster", choices=["edgenet", "devnet", "mainnet-beta"], default="edgenet")
        if subname == "scaffold":
            a.add_argument("--out-dir", type=Path, required=True)
        else:
            a.add_argument("--repo", required=True, help="owner/repo")
            a.add_argument("--branch", default="main")
            a.add_argument("--private", action="store_true")
            a.add_argument("--trigger-workflow", default=None)
        a.set_defaults(func=_cmd_github)

    p = sub.add_parser(
        "check-c",
        help="lower a strict C11 fixed-width file to crust/c-ir/v1")
    p.add_argument("source", type=Path)
    p.add_argument("--spec", type=Path, default=None,
                   help="optional crust/c-spec/v1 JSON")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_check_c)
    p = sub.add_parser(
        "prove-c",
        help="discharge C11-subset obligations with Lean 4 and gcc witness replay")
    p.add_argument("source", type=Path)
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--out", type=Path, default=None,
                   help="write the crust/c-verification-receipt/v1 receipt here")
    p.add_argument("--obligations-out", type=Path, default=None,
                   help="write the crust/c-obligations/v1 manifest here")
    p.set_defaults(func=_cmd_prove_c)
    p = sub.add_parser(
        "verify-c",
        help="re-check a crust/c-verification-receipt/v1 receipt")
    p.add_argument("receipt", type=Path)
    p.add_argument("--json", action="store_true",
                   help="print a crust/c-receipt-check/v1 report")
    p.set_defaults(func=_cmd_verify_c)

    p = sub.add_parser(
        "note",
        help="crypto-notes-style SVM research notes (crust-svm-research/v1): init, check, validate")
    note_sub = p.add_subparsers(dest="note_command", required=True)
    a = note_sub.add_parser("init", help="scaffold a note directory")
    a.add_argument("dir", type=Path)
    a.add_argument("--chain", required=True, help="solana (the only chain of this profile)")
    a.add_argument("--id", default=None)
    a.add_argument("--title", default=None)
    a.add_argument("--force", action="store_true")
    a.set_defaults(func=_cmd_note)
    a = note_sub.add_parser("check", help="run every evidence item and write the receipt")
    a.add_argument("dir", type=Path)
    a.add_argument("--mode", choices=["quick", "full"], default="quick",
                   help="full exits 3 unless every check ran")
    a.add_argument("--online", action="store_true",
                   help="also compare deployed programs with their pinned hashes (reads a public "
                        "RPC, or CRUST_NOTE_RPC_URL)")
    a.add_argument("--out", type=Path, default=None,
                   help="receipt path (default <dir>/results/receipt.json)")
    a.add_argument("--no-soundness", action="store_true", help="do not regenerate SOUNDNESS.md")
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=_cmd_note)
    a = note_sub.add_parser("validate", help="re-check a receipt without running anything")
    a.add_argument("receipt", type=Path)
    a.add_argument("--note", type=Path, default=None,
                   help="note directory whose files must still match the receipt's hashes")
    a.set_defaults(func=_cmd_note)

    from crustcli import lab
    lab.add_parser(sub)

    if not argv:
        print(START)
        return 2                                # no command was run, as before
    if not argv[0].startswith("-") and argv[0] not in sub.choices:
        close = difflib.get_close_matches(argv[0], sub.choices, n=1)
        print(f"crust: unknown command {argv[0]!r}."
              + (f" Did you mean: crust {close[0]}?" if close else "")
              + " Run crust --help to list every command.", file=sys.stderr)
        return 2
    args = parser.parse_args(argv)
    if args.command == "compile" and not args.chain and not args.target:
        parser.error("compile requires --target or --chain")
    if args.command == "compile" and args.with_compact and not args.chain:
        parser.error("--with-compact requires --chain")
    if args.command == "compile" and args.chain and args.target:
        parser.error("choose --chain or --target, not both")
    if args.command == "compile" and args.chain and not args.out_dir:
        parser.error("--chain compilation requires --out-dir")
    if args.command == "compile" and not args.chain and not args.out:
        parser.error("--target compilation requires --out")
    if args.command == "bench" and not args.demo and not args.manifest:
        parser.error("bench requires a demo name or --manifest")
    if args.command == "build":
        if args.json and not args.list_targets:
            parser.error("--json is only valid with --list-targets")
        if not args.list_targets:
            if args.source is None:
                parser.error("build requires a source file, or --list-targets")
            if not args.target:
                parser.error("build requires --target sbpf or a specific sbpf-* target")
            if not args.out:
                parser.error("build requires --out")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())


