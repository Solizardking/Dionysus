"""Local-only runner for the Crust GitHub composite action."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


SECRETS = ("DEPLOYER_KEYPAIR", "PROGRAM_KEYPAIR", "RPC_URL")
# Inputs that would otherwise be ignored without a word in another mode.
ONLY = {"PROGRAMS": ("receipt",), "CHECKS": ("receipt",), "FILES": ("receipt",), "NETWORK": ("program",),
        "OUT_DIR": ("program",), "CLUSTER": ("deploy",), "PROGRAM_ID": ("deploy",), "EXPECTED_SHA256": ("deploy",)}


def _workspace_file(workspace, relative, suffixes, label):
    if not relative or Path(relative).is_absolute():
        raise ValueError(f"{label} must be workspace-relative")
    source = (workspace / relative).resolve()
    if not source.is_relative_to(workspace) or not source.is_file():
        raise ValueError(f"{label} must be an existing file inside the workspace")
    if suffixes and source.suffix not in suffixes:
        raise ValueError(f"{label} must be an existing {'/'.join(sorted(suffixes))} file inside the workspace")
    return source


def _lines(value):
    return [line.strip() for line in value.splitlines() if line.strip()]


def _receipt(env):
    """Record a build. The caller's checks run in its own environment, with the job's own time limit."""
    import build_receipt
    for name in ("SPEC", "CHAIN", "ARTIFACT", "ABI", "VECTORS", "OPCODE"):
        if env.get(f"CRUST_ACTION_{name}"):
            raise ValueError(f"{name.lower()} is not used in receipt mode")
    receipt = build_receipt.create(env["GITHUB_WORKSPACE"], _lines(env.get("CRUST_ACTION_PROGRAMS", "")),
                                   _lines(env.get("CRUST_ACTION_CHECKS", "")),
                                   _lines(env.get("CRUST_ACTION_FILES", "")), env)
    data = build_receipt.encode(receipt)
    path = Path(env["RUNNER_TEMP"]) / "crust-build-receipt.json"
    path.write_bytes(data)
    digest = build_receipt.sha256(data)
    print(f"receipt digest {digest}")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"fidelity=build-record-only\npackage-dir=\nreceipt={path}\ndigest={digest}\n")
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(build_receipt.summary(receipt, digest))
    # The receipt is written even when a check fails, so the failure is on record.
    return 1 if any(c["exit_code"] for c in receipt["checks"]) else 0


def main():
    mode = os.environ.get("CRUST_ACTION_MODE", "check")
    # Take the secrets out of the environment first, so that no command started here can inherit them.
    secrets = {name: os.environ.pop(f"CRUST_ACTION_{name}", "") for name in SECRETS}
    if mode != "deploy" and any(secrets.values()):
        raise ValueError("deployer-keypair, program-keypair and rpc-url are only used in deploy mode")
    for name, modes in ONLY.items():
        if os.environ.get(f"CRUST_ACTION_{name}") and mode not in modes:
            raise ValueError(f"{name.lower().replace('_', '-')} is only used in {' or '.join(modes)} mode")
    if mode == "receipt":
        return _receipt(os.environ)
    if mode in ("program", "deploy"):
        import action_program
        if mode == "deploy":
            return action_program.deploy(os.environ, secrets, _workspace_file)
        return action_program.program(os.environ, _workspace_file)
    if mode not in {"check", "compile", "gate", "verify-artifact"}:
        raise ValueError("mode must be check, compile, gate, program, deploy, verify-artifact, or receipt")
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    for name in ("CRUST_PROVER_URL", "CRUST_PROVER_API_KEY", "CRUST_ARISTOTLE_LIVE",
                 "PYTHONPATH", "PYTHONHOME"):
        env.pop(name, None)
    command = [sys.executable, "-E", "-s", str(root / "crust"), mode]
    spec = env.get("CRUST_ACTION_SPEC", "")
    chain = env.get("CRUST_ACTION_CHAIN", "")
    package = ""
    receipt = ""
    if mode == "gate":
        if spec or chain:
            raise ValueError("gate only runs the bundled corpus; omit spec and chain")
        lean = env.get("CRUST_LEAN", "lean")
        output = subprocess.check_output([lean, "--version"], cwd=root, env=env, text=True,
                                         encoding="utf-8", timeout=15)
        if not re.search(r"\bversion 4\.36\.0(?:,|\s|$)", output):
            raise ValueError("gate requires Lean 4.36.0 on PATH or at CRUST_LEAN")
        fidelity = "model-level"
    elif mode == "verify-artifact":
        if chain:
            raise ValueError("chain is only valid in compile mode")
        workspace = Path(env["GITHUB_WORKSPACE"]).resolve()
        artifact = _workspace_file(
            workspace, env.get("CRUST_ACTION_ARTIFACT", ""),
            {".so", ".elf", ""}, "artifact")
        abi = env.get("CRUST_ACTION_ABI", "")
        if not abi:
            raise ValueError("verify-artifact mode requires abi")
        abi_path = Path(abi)
        if abi_path.suffix == ".json" or "/" in abi or "\\" in abi:
            abi = str(_workspace_file(workspace, abi, {".json"}, "abi"))
        command = [sys.executable, "-E", "-s", str(root / "crust"),
                   "verify-artifact", str(artifact), "--abi", abi]
        if spec:
            spec_file = _workspace_file(workspace, spec, {".crust", ".json"}, "spec")
            command += ["--spec", str(spec_file)]
        vectors = env.get("CRUST_ACTION_VECTORS", "")
        if vectors:
            command += ["--vectors", str(_workspace_file(workspace, vectors, {".json"}, "vectors"))]
        opcode = env.get("CRUST_ACTION_OPCODE", "")
        if opcode:
            command += ["--opcode", str(int(opcode))]
        require = env.get("CRUST_ACTION_REQUIRE_PROVED", "false").strip().lower()
        if require in {"1", "true", "yes"}:
            command.append("--require-proved")
        receipt = str(Path(env["RUNNER_TEMP"]) / "crust-verify-artifact.json")
        command += ["--out", receipt]
        fidelity = "artifact-receipt"
    else:
        workspace = Path(env["GITHUB_WORKSPACE"]).resolve()
        if not spec or Path(spec).is_absolute():
            raise ValueError("spec must be workspace-relative")
        source = (workspace / spec).resolve()
        if not source.is_relative_to(workspace) or source.suffix != ".crust" or not source.is_file():
            raise ValueError("spec must be an existing .crust file inside the workspace")
        command.append(str(source))
        fidelity = "source-check-only"
        if mode == "compile":
            if chain not in {"solana", "bitcoin", "ethereum", "zcash", "cardano"}:
                raise ValueError("compile mode requires a supported chain")
            package = tempfile.mkdtemp(prefix="crust-action-", dir=env["RUNNER_TEMP"])
            command += ["--chain", chain, "--out-dir", package, "--with-compact"]
            fidelity = "model-package-not-proved"
        elif chain:
            raise ValueError("chain is only valid in compile mode")
    rc = subprocess.run(command, cwd=root, env=env, timeout=600).returncode
    if rc:
        return rc
    if mode == "verify-artifact" and receipt:
        import json
        report = json.loads(Path(receipt).read_text(encoding="utf-8"))
        symbolic = report.get("symbolic", {}).get("status")
        replay = report.get("replay", {}).get("status")
        if symbolic == "proved":
            fidelity = "artifact-proved-model"
        elif replay == "passed":
            fidelity = "artifact-replay-only"
        else:
            fidelity = "artifact-unknown"
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"fidelity={fidelity}\npackage-dir={package}\nreceipt={receipt}\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Crust action: {exc}", file=sys.stderr)
        raise SystemExit(2)
