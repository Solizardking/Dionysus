"""Solana cluster inspection, keypair generation, ELF inspection, and guarded program deployment.

Supports Solana EdgeNet (https://edgenet.solana.com/info.json), Devnet, and Mainnet-beta
(configured via SOLANA_TRACKER_RPC_URL / SOLANA_TRACKER_WSS_URL / SOLANA_TRACKER_ACCESS_KEY).
"""
from __future__ import annotations

import base64
import hashlib
import json
import ipaddress
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

EDGENET_RPC = "https://edgenet.solana.com"
EDGENET_WSS = "wss://edgenet.solana.com"
EDGENET_INFO_URL = "https://edgenet.solana.com/info.json"
EDGENET_GENESIS = "AE5oKD8UMTERYvmqBFaUepp6YFXUHzaeZfsxm4swKqFC"
EDGENET_SHRED_VERSION = 26579

DEVNET_RPC = "https://api.devnet.solana.com"
DEVNET_WSS = "wss://api.devnet.solana.com"
MAINNET_FALLBACK_RPC = "https://api.mainnet-beta.solana.com"
MAINNET_FALLBACK_WSS = "wss://api.mainnet-beta.solana.com"

CLUSTERS = ("edgenet", "devnet", "mainnet-beta")
GENESIS = {
    "edgenet": EDGENET_GENESIS,
    "devnet": "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG",
    "mainnet-beta": "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d",
}
B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _b58encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    chars = []
    while n > 0:
        n, rem = divmod(n, 58)
        chars.append(B58_ALPHABET[rem])
    leading = 0
    for b in data:
        if b == 0:
            leading += 1
        else:
            break
    return ("1" * leading) + "".join(reversed(chars))


def _public_studio() -> bool:
    return os.environ.get("CRUST_STUDIO_PUBLIC", "").strip().lower() in ("1", "true", "yes")


def _internal_host(host: str | None) -> bool:
    """True for names and IP literals that reach the server's own network."""
    if not host:
        return True
    name = host.strip("[]").rstrip(".").lower()
    if name == "localhost" or name.endswith(".localhost") or name.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    return not ip.is_global


def _valid_rpc_url(url: str) -> str:
    parsed = urlparse(url)
    if _public_studio() and (parsed.username or parsed.password):
        raise ValueError("RPC URL must not embed credentials on the hosted Studio.")
    if _public_studio() and _internal_host(parsed.hostname):
        # A hosted Studio must not be steered at its own loopback or private network.
        raise ValueError("RPC URL must be a public https:// host on the hosted Studio.")
    if parsed.scheme == "https" and parsed.netloc:
        return url
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return url
    raise ValueError("RPC URL must use https:// (or http://localhost for local validators).")


def _solana_tracker_configured() -> bool:
    return bool(os.environ.get("SOLANA_TRACKER_RPC_URL", "").strip())


def _tatum_devnet_configured() -> bool:
    return bool(os.environ.get("TATUM_DEVNET", "").strip())


def _resolve_endpoint(cluster: str, rpc_url_override: str | None = None) -> tuple[str, str, dict[str, str], str]:
    if cluster not in CLUSTERS:
        raise ValueError(f"Unsupported Solana cluster '{cluster}'. Choose from: {', '.join(CLUSTERS)}")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "crust-solana-rpc/1.0",
    }
    tracker_rpc = os.environ.get("SOLANA_TRACKER_RPC_URL", "").strip()
    tracker_wss = os.environ.get("SOLANA_TRACKER_WSS_URL", "").strip()
    tracker_key = os.environ.get("SOLANA_TRACKER_ACCESS_KEY", "").strip()
    tatum_devnet = os.environ.get("TATUM_DEVNET", "").strip()
    tatum_key = os.environ.get("TATUM_API_KEY", "").strip()

    if rpc_url_override:
        rpc_url = _valid_rpc_url(rpc_url_override.strip())
        wss_url = rpc_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        provider = "custom"
        if tracker_key and tracker_rpc and urlparse(rpc_url).netloc == urlparse(tracker_rpc).netloc:
            headers["x-api-key"] = tracker_key
            headers["Authorization"] = f"Bearer {tracker_key}"
            provider = "solana-tracker"
        elif tatum_key and tatum_devnet and urlparse(rpc_url).netloc == urlparse(tatum_devnet).netloc:
            headers["x-api-key"] = tatum_key
            provider = "tatum-devnet"
        return rpc_url, wss_url, headers, provider

    if cluster == "edgenet":
        return EDGENET_RPC, EDGENET_WSS, headers, "solana-edgenet"
    if cluster == "devnet":
        if tatum_devnet:
            rpc_url = _valid_rpc_url(tatum_devnet)
            wss_url = rpc_url.replace("https://", "wss://", 1)
            if tatum_key:
                headers["x-api-key"] = tatum_key
            return rpc_url, wss_url, headers, "tatum-devnet"
        return DEVNET_RPC, DEVNET_WSS, headers, "solana-devnet"

    # mainnet-beta prefers SOLANA_TRACKER_RPC_URL / SOLANA_TRACKER_WSS_URL / SOLANA_TRACKER_ACCESS_KEY
    if tracker_rpc:
        rpc_url = _valid_rpc_url(tracker_rpc)
        wss_url = tracker_wss or rpc_url.replace("https://", "wss://", 1)
        if tracker_key:
            headers["x-api-key"] = tracker_key
            headers["Authorization"] = f"Bearer {tracker_key}"
        return rpc_url, wss_url, headers, "solana-tracker"
    return MAINNET_FALLBACK_RPC, MAINNET_FALLBACK_WSS, headers, "solana-public-mainnet"


def cluster_config(cluster: str, rpc_url_override: str | None = None) -> dict:
    rpc_url, wss_url, _, provider = _resolve_endpoint(cluster, rpc_url_override)
    # Never expose raw query tokens or access keys in returned config
    parsed = urlparse(rpc_url)
    display_rpc = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    parsed_ws = urlparse(wss_url)
    display_wss = f"{parsed_ws.scheme}://{parsed_ws.netloc}{parsed_ws.path}"
    return {
        "cluster": cluster,
        "rpc_url": display_rpc,
        "wss_url": display_wss,
        "provider": provider,
        "solana_tracker_configured": _solana_tracker_configured(),
        "solana_tracker_key_set": bool(os.environ.get("SOLANA_TRACKER_ACCESS_KEY", "").strip()),
        "tatum_devnet_configured": _tatum_devnet_configured(),
        "tatum_key_set": bool(os.environ.get("TATUM_API_KEY", "").strip()),
        "allow_airdrop": cluster in ("edgenet", "devnet"),
        "max_airdrop_sol": 1000 if cluster == "edgenet" else (5 if cluster == "devnet" else 0),
        "requires_mainnet_confirmation": cluster == "mainnet-beta",
        "expected_genesis_hash": GENESIS[cluster],
        "info_url": EDGENET_INFO_URL if cluster == "edgenet" else None,
    }


def rpc_call(cluster: str, method: str, params: list | None = None,
             rpc_url_override: str | None = None, timeout: int = 12) -> dict:
    rpc_url, _, headers, _ = _resolve_endpoint(cluster, rpc_url_override)
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode("utf-8")
    req = Request(rpc_url, data=payload, headers=headers, method="POST")
    try:
        with build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
            raw = resp.read(262144)
    except HTTPError as exc:
        detail = exc.read(1024).decode("utf-8", errors="replace")
        raise RuntimeError(f"Solana RPC HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Solana RPC unreachable: {exc.reason}") from exc
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("Invalid JSON-RPC response")
    if "error" in data and data["error"] is not None:
        err = data["error"]
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        raise RuntimeError(f"Solana RPC error ({method}): {msg}")
    return data.get("result")


def rpc_batch(cluster: str, calls: list[tuple[str, list | None]],
              rpc_url_override: str | None = None, timeout: int = 12) -> list:
    rpc_url, _, headers, _ = _resolve_endpoint(cluster, rpc_url_override)
    payload = json.dumps([
        {"jsonrpc": "2.0", "id": idx + 1, "method": method, "params": params or []}
        for idx, (method, params) in enumerate(calls)
    ]).encode("utf-8")
    req = Request(rpc_url, data=payload, headers=headers, method="POST")
    try:
        with build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
            raw = resp.read(262144)
    except HTTPError as exc:
        detail = exc.read(1024).decode("utf-8", errors="replace")
        raise RuntimeError(f"Solana RPC HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Solana RPC unreachable: {exc.reason}") from exc
    items = json.loads(raw.decode("utf-8"))
    if not isinstance(items, list):
        raise RuntimeError("Invalid JSON-RPC batch response")
    by_id = {item.get("id"): item for item in items if isinstance(item, dict)}
    results = []
    for idx, (method, _) in enumerate(calls):
        item = by_id.get(idx + 1)
        if not item:
            raise RuntimeError(f"Missing JSON-RPC response for {method}")
        if "error" in item and item["error"] is not None:
            err = item["error"]
            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
            raise RuntimeError(f"Solana RPC error ({method}): {msg}")
        results.append(item.get("result"))
    return results


def fetch_edgenet_info(timeout: int = 10) -> dict:
    req = Request(EDGENET_INFO_URL, headers={"Accept": "application/json", "User-Agent": "crust-toolchain/1.0"})
    with build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
        raw = resp.read(524288)
    info = json.loads(raw.decode("utf-8"))
    features = info.get("features") or []
    extra = info.get("extra_features") or []
    deactivated = info.get("deactivated_features") or {}
    join = info.get("join") or {}
    return {
        "source": EDGENET_INFO_URL,
        "genesis_hash": info.get("genesis_hash"),
        "genesis_matches_pin": info.get("genesis_hash") == EDGENET_GENESIS,
        "shred_version": info.get("shred_version"),
        "faucet": info.get("faucet") or {},
        "active_features_count": len(features),
        "extra_features": extra,
        "deactivated_features_count": deactivated.get("count", 0),
        "compatible_clients": join.get("compatible") or [],
        "stake_commands": join.get("stake_commands", ""),
    }


def network_identity(cluster: str, rpc_url_override: str | None = None) -> dict:
    """Ask the endpoint which network it serves. Only the pinned genesis hash counts as verified."""
    expected = GENESIS[cluster] if cluster in GENESIS else None
    if expected is None:
        raise ValueError(f"Unsupported Solana cluster '{cluster}'.")
    out = {"cluster": cluster, "expected_genesis": expected, "observed_genesis": None, "verified": False}
    try:
        out["observed_genesis"] = rpc_call(cluster, "getGenesisHash", rpc_url_override=rpc_url_override)
    except Exception as exc:
        return dict(out, status="unreachable", reason=str(exc))
    out["verified"] = out["observed_genesis"] == expected
    return dict(out, status="verified" if out["verified"] else "wrong_network",
                reason=None if out["verified"] else f"This endpoint serves a different network, not {cluster}.")


def cluster_info(cluster: str, rpc_url_override: str | None = None) -> dict:
    cfg = cluster_config(cluster, rpc_url_override)
    result = dict(cfg)
    try:
        if cfg["provider"] == "tatum-devnet":
            # Tatum free tier disallows JSON-RPC batch arrays (HTTP 402) and caps at 3 RPS.
            # Three single calls stay within that and return the genesis hash, slot and version.
            genesis = rpc_call(cluster, "getGenesisHash", rpc_url_override=rpc_url_override)
            epoch = rpc_call(cluster, "getEpochInfo", [], rpc_url_override=rpc_url_override)
            version = rpc_call(cluster, "getVersion", [], rpc_url_override=rpc_url_override)
            slot = epoch.get("absoluteSlot") if isinstance(epoch, dict) else None
        else:
            genesis, version, slot, epoch = rpc_batch(
                cluster,
                [
                    ("getGenesisHash", []),
                    ("getVersion", []),
                    ("getSlot", []),
                    ("getEpochInfo", []),
                ],
                rpc_url_override=rpc_url_override,
            )
        result.update({
            "online": True,
            "genesis_hash": genesis,
            "genesis_matches_pin": genesis == GENESIS[cluster],
            "verified": genesis == GENESIS[cluster],
            "version": version,
            "slot": slot,
            "epoch_info": epoch,
        })
    except Exception as exc:
        result.update({"online": False, "verified": False, "genesis_matches_pin": False, "rpc_error": str(exc)})
    if cluster == "edgenet":
        try:
            result["edgenet_info"] = fetch_edgenet_info()
        except Exception as exc:
            result["edgenet_info_error"] = str(exc)
    return result


def generate_keypair() -> dict:
    try:
        from solders.keypair import Keypair
        kp = Keypair()
        secret = bytes(kp)
        pubkey = str(kp.pubkey())
    except ImportError:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
        priv = Ed25519PrivateKey.generate()
        priv_raw = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        secret = priv_raw + pub_raw
        pubkey = _b58encode(pub_raw)
    return {
        "pubkey": pubkey,
        "secret_key_array": list(secret),
        "secret_key_b64": base64.b64encode(secret).decode("ascii"),
    }


def _validate_pubkey(pubkey: str) -> str:
    if not isinstance(pubkey, str) or not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", pubkey.strip()):
        raise ValueError("Invalid Solana base58 public key.")
    return pubkey.strip()


def get_balance(cluster: str, pubkey: str, rpc_url_override: str | None = None) -> dict:
    pubkey = _validate_pubkey(pubkey)
    cfg = cluster_config(cluster, rpc_url_override)
    if cfg["provider"] == "tatum-devnet":
        bal = rpc_call(cluster, "getBalance", [pubkey, {"commitment": "confirmed"}], rpc_url_override=rpc_url_override)
        acct = rpc_call(cluster, "getAccountInfo", [pubkey, {"encoding": "base64", "commitment": "confirmed"}], rpc_url_override=rpc_url_override)
    else:
        bal, acct = rpc_batch(
            cluster,
            [
                ("getBalance", [pubkey, {"commitment": "confirmed"}]),
                ("getAccountInfo", [pubkey, {"encoding": "base64", "commitment": "confirmed"}]),
            ],
            rpc_url_override=rpc_url_override,
        )
    lamports = bal.get("value", 0) if isinstance(bal, dict) else int(bal or 0)
    val = acct.get("value") if isinstance(acct, dict) else None
    return {
        "cluster": cluster,
        "pubkey": pubkey,
        "lamports": lamports,
        "sol": round(lamports / 1_000_000_000, 9),
        "exists": val is not None,
        "executable": bool(val.get("executable")) if isinstance(val, dict) else False,
        "owner": val.get("owner") if isinstance(val, dict) else None,
        "space": val.get("space") if isinstance(val, dict) else 0,
    }


ALLOWED_RPC_METHODS = (
    "getHealth",
    "getVersion",
    "getSlot",
    "getBlockHeight",
    "getEpochInfo",
    "getLatestBlockhash",
    "getBalance",
    "getAccountInfo",
    "getMinimumBalanceForRentExemption",
)


def execute_rpc_method(cluster: str, method: str, params: list | None = None,
                       rpc_url_override: str | None = None) -> dict:
    import time as _time
    if method not in ALLOWED_RPC_METHODS:
        raise ValueError(f"Disallowed RPC method '{method}'. Allowed: {', '.join(ALLOWED_RPC_METHODS)}")
    safe_params = params[:4] if isinstance(params, list) else []
    cfg = cluster_config(cluster, rpc_url_override)
    t0 = _time.time()
    try:
        res = rpc_call(cluster, method, safe_params, rpc_url_override=rpc_url_override)
        return {
            "ok": True,
            "cluster": cluster,
            "provider": cfg["provider"],
            "rpc_url": cfg["rpc_url"],
            "method": method,
            "duration_ms": int((_time.time() - t0) * 1000),
            "result": res,
        }
    except Exception as exc:
        return {
            "ok": False,
            "cluster": cluster,
            "provider": cfg["provider"],
            "rpc_url": cfg["rpc_url"],
            "method": method,
            "duration_ms": int((_time.time() - t0) * 1000),
            "error": str(exc),
        }


def probe_all_clusters() -> dict:
    import concurrent.futures
    import time as _time

    def _probe(c: str) -> tuple[str, dict]:
        t0 = _time.time()
        info = cluster_info(c)
        return c, {
            "cluster": c,
            "provider": info.get("provider"),
            "rpc_url": info.get("rpc_url"),
            "online": bool(info.get("online")),
            "duration_ms": int((_time.time() - t0) * 1000),
            "slot": info.get("slot"),
            "version": info.get("version"),
            "genesis_matches_pin": info.get("genesis_matches_pin"),
            "verified": bool(info.get("verified")),
            "error": info.get("rpc_error"),
        }

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for c, data in pool.map(_probe, CLUSTERS):
            results[c] = data
    return {"clusters": results}


def request_airdrop(cluster: str, pubkey: str, sol: float = 2.0, rpc_url_override: str | None = None) -> dict:
    pubkey = _validate_pubkey(pubkey)
    if cluster == "mainnet-beta":
        raise ValueError("Airdrop is disabled on mainnet-beta.")
    cfg = cluster_config(cluster, rpc_url_override)
    sol_f = float(sol)
    if not (0.01 <= sol_f <= cfg["max_airdrop_sol"]):
        raise ValueError(f"Airdrop amount must be between 0.01 and {cfg['max_airdrop_sol']} SOL on {cluster}.")
    lamports = int(round(sol_f * 1_000_000_000))
    used_provider = cfg["provider"]
    try:
        sig = rpc_call(cluster, "requestAirdrop", [pubkey, lamports], rpc_url_override=rpc_url_override, timeout=20)
    except Exception:
        if cluster == "devnet" and cfg["provider"] == "tatum-devnet" and not rpc_url_override:
            sig = rpc_call("devnet", "requestAirdrop", [pubkey, lamports], rpc_url_override=DEVNET_RPC, timeout=20)
            used_provider = "solana-devnet-faucet"
        else:
            raise
    return {
        "cluster": cluster,
        "provider": used_provider,
        "pubkey": pubkey,
        "requested_sol": sol_f,
        "requested_lamports": lamports,
        "signature": sig,
        "explorer_url": explorer_tx_url(cluster, str(sig)),
    }


def inspect_elf(elf_bytes: bytes) -> dict:
    if not isinstance(elf_bytes, (bytes, bytearray)) or len(elf_bytes) < 64:
        raise ValueError("Artifact is too small to be a valid ELF64 sBPF binary.")
    if elf_bytes[:4] != b"\x7fELF":
        raise ValueError("Artifact does not start with ELF magic bytes (\\x7fELF).")
    ei_class = elf_bytes[4]
    ei_data = elf_bytes[5]
    e_type, e_machine, e_version, e_entry, e_phoff, e_shoff, e_flags, e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from(
        "<HHIQQQIHHHHH", elf_bytes, 16
    )
    machine_label = {0xF7: "EM_BPF (0xF7)", 0x107: "EM_SBPF (0x107)"}.get(e_machine, f"0x{e_machine:x}")
    return {
        "valid_elf": True,
        "valid_sbpf": ei_class == 2 and ei_data == 1 and e_machine in (0xF7, 0x107),
        "size_bytes": len(elf_bytes),
        "sha256": hashlib.sha256(elf_bytes).hexdigest(),
        "elf_class": "ELF64" if ei_class == 2 else f"class-{ei_class}",
        "endianness": "little-endian" if ei_data == 1 else f"endian-{ei_data}",
        "machine": machine_label,
        "sbpf_flags": e_flags,
        "entry_point": hex(e_entry),
        "program_headers": e_phnum,
        "section_headers": e_shnum,
    }


_SBPF_OPCODES = {
    0x05: "ja", 0x07: "add64_imm", 0x0f: "add64_reg", 0x15: "jeq_imm", 0x17: "sub64_imm",
    0x18: "lddw", 0x1d: "jeq_reg", 0x1f: "sub64_reg", 0x25: "jgt_imm", 0x27: "mul64_imm",
    0x2d: "jgt_reg", 0x2f: "mul64_reg", 0x35: "jge_imm", 0x37: "div64_imm", 0x3d: "jge_reg",
    0x3f: "div64_reg", 0x47: "or64_imm", 0x4f: "or64_reg", 0x55: "jne_imm", 0x57: "and64_imm",
    0x5d: "jne_reg", 0x5f: "and64_reg", 0x61: "ldxw", 0x63: "stxw", 0x67: "lsh64_imm",
    0x69: "ldxh", 0x6b: "stxh", 0x71: "ldxb", 0x73: "stxb", 0x77: "rsh64_imm",
    0x79: "ldxdw", 0x7b: "stxdw", 0x85: "call", 0x87: "neg64", 0x95: "exit",
    0xa5: "jlt_imm", 0xad: "jlt_reg", 0xb4: "mov32_imm", 0xb5: "jle_imm", 0xb7: "mov64_imm",
    0xbc: "mov32_reg", 0xbd: "jle_reg", 0xbf: "mov64_reg",
}


def disassemble_sbpf(elf_bytes: bytes, max_instructions: int = 128) -> dict:
    """Decode sBPF 8-byte instructions from an ELF64 executable segment for inspection and CU estimation."""
    info = inspect_elf(elf_bytes)
    e_phoff = struct.unpack_from("<Q", elf_bytes, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf_bytes, 54)
    code_offset, code_size = 120, max(0, len(elf_bytes) - 120)
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + 56 > len(elf_bytes):
            break
        p_type, p_flags, p_offset, _p_vaddr, _p_paddr, p_filesz = struct.unpack_from("<IIQQQQ", elf_bytes, off)
        # PT_LOAD (1) with PF_X (1)
        if p_type == 1 and (p_flags & 1) and p_filesz >= 8:
            code_offset = p_offset
            code_size = p_filesz
            break

    raw_code = elf_bytes[code_offset: code_offset + code_size]
    total_insns = len(raw_code) // 8
    decoded = []
    syscalls = 0
    branches = 0
    mem_ops = 0
    for idx in range(min(total_insns, max_instructions)):
        op, regs, off16, imm32 = struct.unpack_from("<BBhi", raw_code, idx * 8)
        dst = regs & 0x0F
        src = (regs >> 4) & 0x0F
        mnem = _SBPF_OPCODES.get(op, f"op_0x{op:02x}")
        if op == 0x85:
            syscalls += 1
        elif (op & 0x07) == 0x05 and op != 0x95:
            branches += 1
        elif op in (0x61, 0x63, 0x69, 0x6b, 0x71, 0x73, 0x79, 0x7b):
            mem_ops += 1
        decoded.append({
            "pc": idx,
            "offset": hex(code_offset + idx * 8),
            "opcode": f"0x{op:02x}",
            "mnemonic": mnem,
            "dst": f"r{dst}",
            "src": f"r{src}",
            "off": off16,
            "imm": imm32,
            "text": f"{idx:03d}: {mnem:10s} r{dst}, r{src}, {off16:+d}, {imm32}",
        })

    return {
        "elf": info,
        "code_offset": code_offset,
        "code_bytes": code_size,
        "total_instructions": total_insns,
        "stats": {
            "branches": branches,
            "memory_ops": mem_ops,
            "calls": syscalls,
            "estimated_min_cu": max(1, total_insns + syscalls * 100),
        },
        "instructions": decoded,
        "truncated": total_insns > max_instructions,
    }


def readback_program(cluster: str, program_id: str, rpc_url_override: str | None = None) -> dict:
    """Verify an on-chain deployed Solana program account (executable flag, BPF loader owner, size)."""
    bal = get_balance(cluster, program_id, rpc_url_override=rpc_url_override)
    owner = bal.get("owner") or ""
    is_bpf_loader = owner in (
        "BPFLoaderUpgradeab1e11111111111111111111111",
        "BPFLoader2111111111111111111111111111111111",
        "BPFLoader1111111111111111111111111111111111",
        "LoaderV411111111111111111111111111111111111",
    )
    return {
        "cluster": cluster,
        "program_id": bal["pubkey"],
        "exists": bal["exists"],
        "executable": bal["executable"],
        "is_bpf_loader_owned": is_bpf_loader,
        "verified_executable": bool(bal["exists"] and bal["executable"] and is_bpf_loader),
        "owner": owner or None,
        "lamports": bal["lamports"],
        "sol": bal["sol"],
        "data_bytes": bal["space"],
        "explorer_url": explorer_address_url(cluster, bal["pubkey"]),
    }


def build_multisig_proposal(
    elf_bytes: bytes,
    cluster: str,
    authority: str,
    signers: list[str],
    threshold: int,
    program_id: str | None = None,
    pq_attestation_sha256: str | None = None,
) -> dict:
    """Create a deterministic wallet/multisig deployment approval packet (e.g. Squads / CLI offline sign)."""
    info = inspect_elf(elf_bytes)
    authority = _validate_pubkey(authority)
    clean_signers = [_validate_pubkey(s) for s in signers]
    if not clean_signers or not (1 <= int(threshold) <= len(clean_signers)):
        raise ValueError("threshold must be between 1 and the number of signers.")
    if program_id:
        program_id = _validate_pubkey(program_id)
    cfg = cluster_config(cluster)
    proposal = {
        "schema": "crust/solana-multisig-deploy/v1",
        "cluster": cluster,
        "rpc_url": cfg["rpc_url"],
        "expected_genesis_hash": cfg["expected_genesis_hash"],
        "authority": authority,
        "program_id": program_id or "NEW_PROGRAM_KEYPAIR",
        "threshold": int(threshold),
        "signers": clean_signers,
        "artifact_sha256": info["sha256"],
        "artifact_bytes": info["size_bytes"],
        "valid_sbpf": info["valid_sbpf"],
        "pq_authorization_separate": True,
        "pq_attestation_sha256": pq_attestation_sha256,
        "mainnet_release_gate": cluster == "mainnet-beta",
        "cli_workflow": [
            f"solana program write-buffer program.so --url {cfg['rpc_url']}",
            f"solana program set-buffer-authority <BUFFER_PUBKEY> --new-buffer-authority {authority} --url {cfg['rpc_url']}",
            f"# Submit {threshold}-of-{len(clean_signers)} multisig approval over artifact sha256:{info['sha256']}",
        ],
    }
    canonical = json.dumps(proposal, sort_keys=True, separators=(",", ":")).encode("utf-8")
    proposal["proposal_digest_sha256"] = hashlib.sha256(canonical).hexdigest()
    return proposal


def explorer_tx_url(cluster: str, signature: str) -> str:
    if cluster == "mainnet-beta":
        return f"https://explorer.solana.com/tx/{signature}"
    if cluster == "devnet":
        return f"https://explorer.solana.com/tx/{signature}?cluster=devnet"
    return f"https://explorer.solana.com/tx/{signature}?cluster=custom&customUrl=https%3A%2F%2Fedgenet.solana.com"


def explorer_address_url(cluster: str, address: str) -> str:
    if cluster == "mainnet-beta":
        return f"https://explorer.solana.com/address/{address}"
    if cluster == "devnet":
        return f"https://explorer.solana.com/address/{address}?cluster=devnet"
    return f"https://explorer.solana.com/address/{address}?cluster=custom&customUrl=https%3A%2F%2Fedgenet.solana.com"


def _parse_keypair_input(keypair_input) -> list[int]:
    if isinstance(keypair_input, list) and len(keypair_input) == 64 and all(isinstance(x, int) and 0 <= x <= 255 for x in keypair_input):
        return keypair_input
    if isinstance(keypair_input, (bytes, bytearray)) and len(keypair_input) == 64:
        return list(keypair_input)
    if isinstance(keypair_input, str):
        text = keypair_input.strip()
        if text.startswith("["):
            parsed = json.loads(text)
            return _parse_keypair_input(parsed)
        raw = base64.b64decode(text)
        return _parse_keypair_input(raw)
    raise ValueError("Keypair must be a 64-byte Solana JSON array or base64 secret key.")


def _find_solana_cli() -> str | None:
    found = shutil.which("solana")
    if found:
        return found
    for candidate in (
        Path.home() / ".local/share/solana/install/active_release/bin/solana",
        Path("/opt/solana/bin/solana"),
        Path("/usr/local/bin/solana"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _require_cluster(cluster: str, rpc_url: str) -> None:
    """Refuse a custom remote RPC that serves a different network than requested."""
    if urlparse(rpc_url).hostname in ("127.0.0.1", "localhost"):
        return
    if rpc_call(cluster, "getGenesisHash", rpc_url_override=rpc_url) != GENESIS[cluster]:
        raise ValueError(f"The custom RPC is not {cluster}. Nothing was deployed.")


def _redact(text: str, *secrets: str) -> str:
    """Drop RPC credentials and the buffer seed phrase from CLI output."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return re.sub(r"(?m)^(?:[a-z]+ ){11,23}[a-z]+$", "[seed phrase removed]", text)


def _run_cli(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        # The original error prints the whole command, and the RPC URL in it can hold an API key.
        raise RuntimeError(f"The Solana CLI did not finish within {timeout} seconds. Check the program address "
                           "before trying again: the transaction may still have landed.") from None


def dump_program(program_id: str, rpc_url: str) -> bytes:
    """The program's bytes as the chain holds them now. They can end in zero padding."""
    program_id, rpc_url = _validate_pubkey(program_id), _valid_rpc_url(rpc_url)
    solana_bin = _find_solana_cli()
    if not solana_bin:
        raise RuntimeError("The Solana CLI is not installed here, so the deployed bytes cannot be read.")
    with tempfile.TemporaryDirectory(prefix="crust-sol-dump-") as tmp:
        out = Path(tmp) / "onchain.so"
        proc = _run_cli([solana_bin, "program", "dump", program_id, str(out), "--url", rpc_url], 120)
        if proc.returncode != 0:
            query = urlparse(rpc_url).query
            detail = _redact(proc.stderr or proc.stdout, rpc_url, query, *(v.partition("=")[2] for v in query.split("&")))
            raise RuntimeError(f"solana program dump failed (exit {proc.returncode}): {detail[-800:]}")
        return out.read_bytes()


def deploy_program(
    elf_bytes: bytes,
    cluster: str,
    keypair=None,
    program_keypair=None,
    confirm_mainnet: bool = False,
    rpc_url_override: str | None = None,
    program_id: str | None = None,
) -> dict:
    """Deploy a compiled native sBPF ELF program to Solana EdgeNet, Devnet, or Mainnet-beta.

    ``program_keypair`` picks the address of a new program. ``program_id`` upgrades an existing one.
    """
    if program_id is not None:
        if program_keypair is not None:
            raise ValueError("Give program_keypair or program_id, not both.")
        program_id = _validate_pubkey(program_id)
    elf_info = inspect_elf(elf_bytes)
    if not elf_info["valid_sbpf"]:
        raise ValueError(f"ELF binary is not a valid Solana sBPF image ({elf_info['machine']}).")
    if cluster not in CLUSTERS:
        raise ValueError(f"Unsupported Solana cluster '{cluster}'.")
    if cluster == "mainnet-beta" and not confirm_mainnet:
        raise ValueError("Mainnet deployment requires explicit confirmation (confirm_mainnet=true).")

    rpc_url, _, headers, provider = _resolve_endpoint(cluster, rpc_url_override)
    cfg = cluster_config(cluster, rpc_url_override)
    if rpc_url_override:
        _require_cluster(cluster, rpc_url)

    # Effective RPC URL for solana CLI (supports ?api-key=... when Solana Tracker URL already includes it,
    # or header-based auth isn't needed for public/keyed URLs)
    effective_cli_url = rpc_url
    tracker_key = os.environ.get("SOLANA_TRACKER_ACCESS_KEY", "").strip()
    if provider == "solana-tracker" and tracker_key and "api-key=" not in effective_cli_url and "api_key=" not in effective_cli_url:
        sep = "&" if "?" in effective_cli_url else "?"
        effective_cli_url = f"{effective_cli_url}{sep}api-key={tracker_key}"

    solana_bin = _find_solana_cli()

    if solana_bin:
        with tempfile.TemporaryDirectory(prefix="crust-sol-deploy-") as tmp:
            tmp_dir = Path(tmp)
            so_path = tmp_dir / "program.so"
            so_path.write_bytes(elf_bytes)

            payer_path = tmp_dir / "payer.json"
            if keypair is not None:
                payer_arr = _parse_keypair_input(keypair)
                payer_path.write_text(json.dumps(payer_arr), encoding="utf-8")
            else:
                gen = generate_keypair()
                payer_path.write_text(json.dumps(gen["secret_key_array"]), encoding="utf-8")
            os.chmod(payer_path, 0o600)

            cmd = [
                solana_bin, "program", "deploy",
                str(so_path),
                "--url", effective_cli_url,
                "--keypair", str(payer_path),
                "--output", "json",
            ]
            if program_keypair is not None:
                prog_path = tmp_dir / "program-keypair.json"
                prog_path.write_text(json.dumps(_parse_keypair_input(program_keypair)), encoding="utf-8")
                os.chmod(prog_path, 0o600)
                cmd += ["--program-id", str(prog_path)]
            elif program_id is not None:
                cmd += ["--program-id", program_id]

            proc = _run_cli(cmd, 180)
            query = urlparse(effective_cli_url).query
            secrets = (effective_cli_url, query, *(v.partition("=")[2] for v in query.split("&")), tracker_key)
            stdout, stderr = _redact(proc.stdout, *secrets), _redact(proc.stderr, *secrets)
            if proc.returncode != 0:
                raise RuntimeError(f"solana program deploy failed (exit {proc.returncode}): {(stderr or stdout)[-1500:]}")
            parsed_out = {}
            try:
                parsed_out = json.loads(stdout)
            except json.JSONDecodeError:
                m = re.search(r"Program Id:\s*([1-9A-HJ-NP-Za-km-z]{32,44})", stdout)
                if m:
                    parsed_out["programId"] = m.group(1)
            program_id = parsed_out.get("programId") or parsed_out.get("program_id")
            sig = parsed_out.get("signature")
            return {
                "status": "deployed",
                "executor": "local-solana-cli",
                "cluster": cluster,
                "provider": provider,
                "rpc_url": cfg["rpc_url"],
                "program_id": program_id,
                "signature": sig,
                "elf": elf_info,
                "explorer_program_url": explorer_address_url(cluster, program_id) if program_id else None,
                "explorer_tx_url": explorer_tx_url(cluster, sig) if sig else None,
                "raw_output": parsed_out or stdout.strip(),
            }

    # Without the CLI, never send the key to another machine. Return an honest, ready-to-execute CLI deploy bundle (never fake a deployment!)
    cli_rpc = cfg["rpc_url"]
    return {
        "status": "cli_ready",
        "executor": "none-local-solana-cli-missing",
        "cluster": cluster,
        "provider": provider,
        "rpc_url": cli_rpc,
        "elf": elf_info,
        "commands": [
            f"solana config set --url {cli_rpc}",
            *(["solana airdrop 10"] if cluster in ("edgenet", "devnet") else []),
            f"solana program deploy program.so --url {cli_rpc}",
        ],
        "note": "Nothing was deployed: the Solana CLI is not installed here. Install it, then run the commands above on this machine. Your key was not sent anywhere.",
    }
