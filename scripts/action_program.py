"""The action's program and deploy modes.

program: compile and prove .crust programs, and write the files an app needs. No key, wallet or RPC.
deploy:  send one proved program to a Solana test network, then read it back and compare the bytes.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_receipt  # noqa: E402
from crustcli import solana_ops as ops  # noqa: E402

# Which builds run on which network: the System Program account holds 14 bytes on devnet and 21 on mainnet and EdgeNet.
# Mainnet is not here: Crust is unaudited.
NETWORKS = {"localnet": ("both", "devnet"), "devnet": ("both", "devnet"), "edgenet": ("both", "mainnet")}
# Events that only someone with write access can start, on code that is already in the repository.
DEPLOY_EVENTS = ("workflow_dispatch", "push", "release")
DEPLOY_SCHEMA = "crust/deploy-receipt/v1"
LIMITS = [
    "The network was asked for the program's bytes once, right after the deployment.",
    "Whoever holds the upgrade authority can replace the program later.",
    "The proof covers the rules written in the program, under the limits in its proof receipt. It is not an audit.",
    "Test networks only. Not for real funds.",
]


def lines(value):
    return [line.strip() for line in value.splitlines() if line.strip()]


def write_outputs(env, **values):
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for name, value in values.items():
            if "\n" in str(value):
                raise ValueError(f"the {name} output cannot span lines")
            out.write(f"{name.replace('_', '-')}={value}\n")


def write_summary(env, text):
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(text + "\n")


def _flag(value, name):
    value = (value or "false").strip().lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"


# ---- program -----------------------------------------------------------------------------------

def _prover_python(env):
    """A Python with the pinned solver: this one if it has it, or a private one with hash-checked packages."""
    from compiler.version import Z3_VERSION, z3_version
    if z3_version() == Z3_VERSION:
        return sys.executable
    folder = Path(env["RUNNER_TEMP"]) / "crust-prover"
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        print(f"Installing the pinned Z3 {Z3_VERSION}", flush=True)
        subprocess.run([sys.executable, "-m", "venv", str(folder)], check=True, timeout=300)
        subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary=:all:",
                        "--require-hashes", "-r", str(ROOT / "native/requirements-install.lock")], check=True, timeout=600)
    return str(python)


def program(env, workspace_file):
    from compiler.program import parse_program
    workspace = Path(env["GITHUB_WORKSPACE"]).resolve()
    names = lines(env.get("CRUST_ACTION_SPEC", ""))
    if not names:
        raise ValueError("program mode needs spec: the .crust programs to build, one per line")
    sources = {}
    for name in names:
        path = workspace_file(workspace, name, {".crust"}, "spec")
        try:
            built = parse_program(path.read_text(encoding="utf-8")).name
        except Exception as exc:  # a CompileError has the line and column, and the file name belongs with it
            raise ValueError(exc.format(name) if hasattr(exc, "format") else f"{name}: {exc}") from None
        if built in sources:
            raise ValueError(f"two sources are both named {built}: {sources[built][0]} and {name}")
        sources[built] = (name, path)
    network = env.get("CRUST_ACTION_NETWORK") or "both"
    if network not in ("both", "devnet", "mainnet"):
        raise ValueError("network must be both, devnet or mainnet")
    optimize = _flag(env.get("CRUST_ACTION_OPTIMIZE"), "optimize")
    folder = env.get("CRUST_ACTION_OUT_DIR") or "target/deploy"
    out = (workspace / folder).resolve()
    if Path(folder).is_absolute() or not out.is_relative_to(workspace) or out == workspace:
        raise ValueError("out-dir must be a folder inside the workspace")
    python = _prover_python(env)
    child = {k: v for k, v in env.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    crust = [python, "-E", "-s", str(ROOT / "crust")]
    rows, proved = [], []
    for built, (name, path) in sources.items():
        command = [*crust, "program", str(path), "--out-dir", str(out), "--network", network, "--jobs", str(os.cpu_count() or 1)]
        proof_file, elf = out / f"{built}.proof.json", out / f"{built}.so"
        proof_file.unlink(missing_ok=True)  # never report a proof from an earlier run
        elf.unlink(missing_ok=True)
        code = subprocess.run(command + (["--optimize"] if optimize else []), cwd=ROOT, env=child).returncode
        proof = json.loads(proof_file.read_text(encoding="utf-8")) if proof_file.is_file() else {}
        good = code == 0 and proof.get("status") == "proved" and elf.is_file()
        if good:
            made = subprocess.run([*crust, "client-gen", str(out / f"{built}.idl.json"), "--out-dir", str(out / "clients" / built),
                                   "--force"], cwd=ROOT, env=child, timeout=120).returncode
            if made:  # client-gen does not cover every program yet, and that says nothing about the proof
                shutil.rmtree(out / "clients" / built, ignore_errors=True)
                print(f"::warning::No client was generated for {built}. The program itself is proved")
            proved.append(elf.relative_to(workspace).as_posix())
        held = sum(rule.get("status") == "proved" for rule in proof.get("rules", []))
        rows.append((name, good, held, len(proof.get("rules", [])), proof.get("elf_bytes"), proof.get("elf_sha256")))
    code_ = build_receipt._code
    table = ["### Crust programs", "", "| Source | Result | Rules | Bytes | SHA-256 |", "| --- | --- | --- | --- | --- |"]
    table += [f"| {code_(name)} | {'proved' if good else '**not proved**'} | {held} of {total} | {size or ''} | {code_(sha or 'none')} |"
              for name, good, held, total, size, sha in rows]
    table += ["", "A proof covers the rules written in each program, for the bytes above. It is not an audit."]
    write_summary(env, "\n".join(table) + "\n")
    if len(proved) != len(sources):
        write_outputs(env, fidelity="program-not-proved", package_dir=out, receipt="", digest="", program="", sha256="")
        print("Crust action: not every program was proved", file=sys.stderr)
        return 1
    receipt = build_receipt.encode(build_receipt.create(workspace, proved, files=[name for name, _ in sources.values()], env=env))
    path = out / "crust-build-receipt.json"
    path.write_bytes(receipt)
    one = len(proved) == 1
    write_outputs(env, fidelity="program-proved", package_dir=out, receipt=path, digest=build_receipt.sha256(receipt),
                  program=proved[0] if one else "", sha256=rows[0][5] if one else "")
    return 0


# ---- deploy ------------------------------------------------------------------------------------

def check_proof(elf, proof, cluster):
    """The proof must be for these exact bytes and for the network they are going to."""
    sha = hashlib.sha256(elf).hexdigest()
    if not isinstance(proof, dict) or proof.get("schema") != "crust/program-proof/v1" or proof.get("status") != "proved":
        raise ValueError("the proof receipt does not say proved, so nothing was deployed")
    rules = proof.get("rules")
    if not isinstance(rules, list) or not rules or any(r.get("status") != "proved" for r in rules):
        raise ValueError("the proof receipt has a rule that is not proved, so nothing was deployed")
    if proof.get("elf_sha256") != sha:
        raise ValueError("the proof receipt is for another program: the SHA-256 differs, so nothing was deployed")
    if proof.get("network") not in NETWORKS[cluster]:
        raise ValueError(f"this program was built for {proof.get('network')} and cannot run on {cluster}: "
                         f"build it with network: {' or '.join(NETWORKS[cluster])}")
    return sha


def _pubkey(keypair):
    return ops._b58encode(bytes(ops._parse_keypair_input(keypair)[32:]))


def _tools(env, *names):
    """Put the pinned, hash-checked Solana tools first on PATH."""
    given = env.get("CRUST_SOLANA_BIN")
    folder = Path(given) if given else Path(env["RUNNER_TEMP"]) / "crust-solana"
    if not all((folder / name).is_file() for name in names):
        import platform
        if given or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
            raise ValueError("deploy mode needs a Linux x86-64 runner, such as ubuntu-latest")
        import fetch_solana
        fetch_solana.main(str(folder), "solana", "solana-keygen", "solana-test-validator")
    os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"
    return folder


def _free_ports():
    """An RPC port whose neighbor, used for WebSockets, is free too, and a faucet port."""
    for _ in range(50):
        with socket.socket() as a, socket.socket() as b, socket.socket() as c:
            a.bind(("127.0.0.1", 0))
            c.bind(("127.0.0.1", 0))
            port = a.getsockname()[1]
            try:
                b.bind(("127.0.0.1", port + 1))
            except (OSError, OverflowError):
                continue
            if c.getsockname()[1] != port + 1:
                return port, c.getsockname()[1]
    raise RuntimeError("no free local ports")


class LocalValidator:
    """A throwaway validator with throwaway keys, for a rehearsal that needs no secret."""

    def __init__(self, folder):
        self.bin = folder

    def __enter__(self):
        self.temp = Path(tempfile.mkdtemp(prefix="crust-localnet-"))
        self.process = None
        try:
            port, faucet = _free_ports()
            self.url = f"http://127.0.0.1:{port}"
            self.log = open(self.temp / "log", "wb")
            self.process = subprocess.Popen(
                [str(self.bin / "solana-test-validator"), "--ledger", str(self.temp / "ledger"), "--bind-address", "127.0.0.1",
                 "--rpc-port", str(port), "--faucet-port", str(faucet), "--quiet"], stdout=self.log, stderr=subprocess.STDOUT)
            for _ in range(90):
                if self.process.poll() is not None:
                    break
                try:
                    if ops.rpc_call("devnet", "getHealth", rpc_url_override=self.url, timeout=2) == "ok":
                        return self
                except (RuntimeError, OSError, ValueError):
                    pass
                time.sleep(1)
            raise RuntimeError("the local validator did not start: "
                               + (self.temp / "log").read_text(encoding="utf-8", errors="replace")[-800:])
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if hasattr(self, "log"):
            self.log.close()
        shutil.rmtree(self.temp, ignore_errors=True)

    def key(self, name, sol=0):
        path = self.temp / name
        subprocess.run([str(self.bin / "solana-keygen"), "new", "--no-bip39-passphrase", "--silent", "--outfile", str(path)],
                       check=True, capture_output=True, timeout=30)
        if sol:
            subprocess.run([str(self.bin / "solana"), "airdrop", str(sol), "--url", self.url, "--keypair", str(path)],
                           check=True, capture_output=True, timeout=60)
        return path.read_text(encoding="utf-8")


def _same(onchain, elf):
    """The chain pads a program with zero bytes, never with anything else."""
    return onchain[:len(elf)] == elf and not onchain[len(elf):].strip(b"\0")


def send(elf, cluster, url, payer, program_key=None, program_id=None):
    """Deploy or upgrade, unless the network already holds these bytes. Then read them back."""
    address = _pubkey(program_key) if program_key else ops._validate_pubkey(program_id)
    # A localnet URL is only ever ours, so its cluster name just has to be one that the client accepts.
    name = "devnet" if cluster == "localnet" else cluster
    account = (ops.rpc_call(name, "getAccountInfo", [address, {"encoding": "base64", "commitment": "confirmed",
               "dataSlice": {"offset": 0, "length": 0}}], rpc_url_override=url) or {}).get("value")
    if not account and not program_key:
        raise ValueError(f"no program at {address} on {cluster}. A first deployment needs program-keypair")
    if account and not account.get("executable"):
        raise ValueError(f"{address} on {cluster} is an account but not a program, so nothing was deployed")
    if account and _same(ops.dump_program(address, url), elf):
        return {"status": "unchanged", "program_id": address, "signature": None}
    done = ops.deploy_program(elf, name, keypair=payer, program_keypair=program_key,
                              program_id=None if program_key else address, rpc_url_override=url)
    if done["status"] != "deployed" or done["program_id"] != address:
        raise RuntimeError(f"the Solana CLI did not report a deployment to {address}")
    for attempt in range(6):
        try:
            if _same(ops.dump_program(address, url), elf):
                return {"status": "upgraded" if account else "deployed", "program_id": address, "signature": done["signature"]}
        except RuntimeError:
            if attempt == 5:
                raise
        time.sleep(2)
    raise RuntimeError(f"the deployment to {address} was sent, but the bytes on {cluster} are not the ones that were proved. "
                       "Do not use that program")


def deploy(env, secrets, workspace_file):
    cluster = env.get("CRUST_ACTION_CLUSTER") or "localnet"
    if cluster in ("mainnet", "mainnet-beta"):
        raise ValueError("this action does not deploy to mainnet: Crust is unaudited and not for real funds")
    if cluster not in NETWORKS:
        raise ValueError(f"cluster must be one of {', '.join(NETWORKS)}")
    payer, program_key, url = (secrets.get(n, "").strip() for n in ("DEPLOYER_KEYPAIR", "PROGRAM_KEYPAIR", "RPC_URL"))
    program_id = env.get("CRUST_ACTION_PROGRAM_ID", "").strip()
    local = cluster == "localnet"
    if local:
        if payer or program_key or url or program_id:
            raise ValueError("localnet makes its own throwaway keys: leave out deployer-keypair, program-keypair, program-id and rpc-url")
    else:
        event = env.get("GITHUB_EVENT_NAME", "")
        if event not in DEPLOY_EVENTS:
            raise ValueError(f"deploying to {cluster} from a {event or 'unknown'} event is refused: its code may not be reviewed. "
                             f"Use {', '.join(DEPLOY_EVENTS)}, or cluster: localnet")
        if not payer:
            raise ValueError("deployer-keypair is not set, so nothing was deployed")
        if bool(program_key) == bool(program_id):
            raise ValueError("give program-keypair (works for the first deployment and for upgrades) or program-id (upgrades only). "
                             "Without one, every run would pay for a new program at a new address")
        if url and not url.startswith("https://"):
            raise ValueError("rpc-url must use https://")
        ops._parse_keypair_input(payer)
    workspace = Path(env["GITHUB_WORKSPACE"]).resolve()
    name = env.get("CRUST_ACTION_ARTIFACT", "")
    artifact = workspace_file(workspace, name, {".so"}, "artifact")
    elf = artifact.read_bytes()
    proof = json.loads(workspace_file(workspace, str(Path(name).with_suffix(".proof.json")), {".json"},
                                      "the proof receipt next to the artifact").read_text(encoding="utf-8"))
    sha = check_proof(elf, proof, cluster)
    expected = env.get("CRUST_ACTION_EXPECTED_SHA256", "").strip().lower()
    if expected and expected != sha:
        raise ValueError(f"the program's SHA-256 is {sha}, not the expected {expected}, so nothing was deployed")
    if not local and not expected:
        raise ValueError("deploying needs expected-sha256: pass the build job's sha256 output, so that only those bytes are sent")
    if not ops.inspect_elf(elf)["valid_sbpf"]:
        raise ValueError("the artifact is not an sBPF program")

    tools = _tools(env, "solana", "solana-keygen", "solana-test-validator")
    if local:
        with LocalValidator(tools) as validator:
            url = validator.url
            genesis = ops.rpc_call("devnet", "getGenesisHash", rpc_url_override=url)
            payer = validator.key("payer.json", 100)
            result = send(elf, cluster, url, payer, program_key=validator.key("program.json"))
    else:
        url = url or ops._resolve_endpoint(cluster)[0]
        genesis = ops.rpc_call(cluster, "getGenesisHash", rpc_url_override=url)
        if genesis != ops.GENESIS[cluster]:
            raise ValueError(f"the RPC serves another network, not {cluster}. Nothing was deployed")
        result = send(elf, cluster, url, payer, program_key or None, program_id or None)

    address, out = result["program_id"], Path(env["RUNNER_TEMP"]) / "crust-deploy"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    receipt = {
        "schema": DEPLOY_SCHEMA, "status": result["status"], "cluster": cluster, "genesis_hash": genesis,
        "program_id": address, "signature": result["signature"], "deployer": _pubkey(payer),
        "program": {"name": proof["program"], "bytes": len(elf), "sha256": sha},
        "readback": "the deployed bytes match the proved program",
        "proof": {k: proof.get(k) for k in ("source_sha256", "network", "toolchain")}
                 | {"optimize": bool(proof.get("optimize")), "rules": len(proof["rules"])},
        "source": {"repository": env.get("GITHUB_REPOSITORY"), "commit": env.get("GITHUB_SHA"), "run_id": env.get("GITHUB_RUN_ID")},
        "limitations": LIMITS,
    }
    data = (json.dumps(receipt, indent=2) + "\n").encode()
    (out / "crust-deploy-receipt.json").write_bytes(data)
    idl = artifact.with_suffix(".idl.json")
    if idl.is_file() and not local:  # the same IDL with the address filled in, so clients can find the program
        (out / idl.name).write_text(json.dumps(json.loads(idl.read_text(encoding="utf-8")) | {"address": address}, indent=2) + "\n",
                                    encoding="utf-8")
    write_outputs(env, fidelity="rehearsed-and-read-back" if local else "deployed-and-read-back", package_dir=out,
                  receipt=out / "crust-deploy-receipt.json", digest=build_receipt.sha256(data), program=name, sha256=sha,
                  program_id="" if local else address, signature="" if local else result["signature"] or "")
    code_ = build_receipt._code
    text = {"unchanged": "already had this program, so nothing was sent", "deployed": "has the new program",
            "upgraded": "has the upgraded program"}[result["status"]]
    print(f"{cluster} {text}: {address}\nRead back, and the bytes match {sha}")
    write_summary(env, "\n".join([
        "### Rehearsal on a local validator" if local else f"### {cluster} deployment", "",
        f"{'A throwaway local network' if local else cluster} {text}. The bytes were read back and match the proved program.", "",
        "| | |", "| --- | --- |", *([] if local else [
            f"| Program | [{address}]({ops.explorer_address_url(cluster, address)}) |"]),
        f"| SHA-256 | {code_(sha)} |", f"| Rules proved | {len(proof['rules'])} |", "",
        "Test networks only. Whoever holds the upgrade authority can replace the program later.", ""]))
    return 0
