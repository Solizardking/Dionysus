#!/usr/bin/env python3
"""Crust Net P1 end-to-end local driver (HTTP/2 over TLS 1.3, loopback only).

Runs the unchanged P0 suite first (its receipt is written to a temp dir copy so
the committed P0 receipt is preserved), then: P1 differential tests, the P1 Lean
model proof, local HTTP/2 interop with negative controls, and paired shuffled
HTTP/1.1 vs HTTP/2 benchmarks written as separate receipts. Strictly local.
"""
import hashlib
import json
import os
import platform
import random
import resource
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent          # research/crust-net/p1
P0 = HERE.parent                                # research/crust-net
ROOT = P0.parents[1]
sys.path.insert(0, str(ROOT))
from compiler.interp import call, load_module  # noqa: E402

MAX_BODY = 4096
TOTAL_BUDGET = 65536
MAX_REQUESTS = 64
CONCURRENCY = 4
SERVER_MAX_STREAMS = 8
P0MOD = load_module((P0 / "net_account.crust").read_text())
P1MOD = load_module((HERE / "net_h2_account.crust").read_text())
CFLAGS = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wl,--build-id=none"]
STATE = {"completed": 1, "over_limit": 4, "canceled": 2, "timed_out": 3}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def version(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True).stdout.strip().splitlines()[0]
    except Exception as e:  # noqa: BLE001
        return f"unavailable: {e}"


def pct(v, p):
    v = sorted(v)
    k = min(len(v) - 1, max(0, int(round(p / 100 * (len(v) - 1)))))
    return round(v[k], 1)


class Proc:
    def __init__(self, cmd):
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.info = json.loads(self.p.stdout.readline())
        self.port = self.info["port"]

    def stats(self):
        self.p.send_signal(signal.SIGUSR1)
        time.sleep(0.2)
        return None

    def close(self):
        self.p.terminate()
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()
        return self.p.stdout.read()


def h2(port, ca, paths, concurrency=CONCURRENCY, timeout_ms=5000, cancel_after_ms=None, max_requests=MAX_REQUESTS, extra=()):
    cmd = ["node", str(HERE / "h2_client.mjs"), "--port", str(port), "--cafile", str(ca), "--paths", ",".join(paths),
           "--max-body", str(MAX_BODY), "--concurrency", str(concurrency), "--timeout-ms", str(timeout_ms),
           "--max-requests", str(max_requests), *extra]
    if cancel_after_ms is not None:
        cmd += ["--cancel-after-ms", str(cancel_after_ms)]
    cp = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    try:
        meta = json.loads(cp.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        meta = {}
    meta["exit_code"] = cp.returncode
    meta["stderr"] = cp.stderr.strip()
    return meta


def observed_protocol(meta):
    if meta.get("alpn") == "h2" and meta.get("tls_version") == "TLSv1.3":
        return 2
    if meta.get("alpn") == "http/1.1" and meta.get("tls_version") == "TLSv1.3":
        return 1
    return 0 if not meta.get("alpn") else 3


def account_batch(meta, budget=TOTAL_BUDGET):
    """Per-request P0 classification, then P1 batch classification, both in Crust."""
    per = []
    total = 0
    overflowed = False
    ok = 0
    completed = 0
    budget_used = 0
    for i, r in enumerate(meta.get("requests", [])):
        state = STATE.get(r["outcome"], 0)
        res = call(P0MOD, "classify_result", int(r["status"]), state, False, int(r["body_bytes"]), MAX_BODY,
                   budget_used, budget, bool(r["has_content_length"]), int(r["content_length"]), i, MAX_REQUESTS)
        per.append(res)
        if res == 1:
            ok += 1
            budget_used += r["body_bytes"]
        if r["outcome"] == "completed":
            completed += 1
        overflowed = overflowed or call(P1MOD, "batch_overflows", total, int(r["body_bytes"]))
        total = call(P1MOD, "batch_add", total, int(r["body_bytes"]))
    admitted = len(meta.get("requests", []))
    server_limit = meta.get("server_max_concurrent_streams")
    batch = call(P1MOD, "classify_batch", observed_protocol(meta), bool(meta.get("authorized")), admitted, ok,
                 int(meta.get("refused_over_request_limit") or 0), int(meta.get("peak_in_flight") or 0),
                 int(meta.get("concurrency_limit") or CONCURRENCY), server_limit is not None, int(server_limit or 0),
                 bool(overflowed), int(total), budget)
    reuse = call(P1MOD, "reuse_observed", int(meta.get("tls_connections") or 0), completed)
    return {"per_request_results": per, "ok_requests": ok, "completed": completed, "batch_bytes": total,
            "batch_result": batch, "reuse_observed": reuse}


def lean_check(path, prefix):
    lp = subprocess.run(["lean", path.name], cwd=path.parent, capture_output=True, text=True)
    src = path.read_text()
    theorems = [l.split()[1] for l in src.splitlines() if l.startswith("theorem ")]
    d = Path(tempfile.mkdtemp())
    (d / "Ax.lean").write_text(src + "\n" + "\n".join(f"#print axioms {prefix}.{t}" for t in theorems) + "\n")
    ap = subprocess.run(["lean", str(d / "Ax.lean")], capture_output=True, text=True)
    shutil.rmtree(d, ignore_errors=True)
    axioms = sorted({a.strip() for line in ap.stdout.splitlines() if "depends on axioms" in line
                     for a in line.split("[", 1)[1].rstrip("]").split(",") if a.strip()})
    code_lines = [l for l in src.splitlines() if not l.lstrip().startswith(("--", "/-", "No Mathlib"))]
    import re
    sorry = any(re.search(r"\bsorry\b", l) for l in code_lines)
    ok = lp.returncode == 0 and ap.returncode == 0 and not sorry and set(axioms) <= {"propext", "Quot.sound", "Classical.choice"}
    return {"lean": version(["lean", "--version"]), "theorems": len(theorems), "theorem_names": theorems,
            "axioms_used": axioms, "sorry_in_source": sorry, "status": "PASS" if ok else "FAIL"}


def diff_check(script):
    cp = subprocess.run([sys.executable, str(script)], cwd=ROOT, capture_output=True, text=True)
    last = cp.stdout.strip().splitlines()[-1] if cp.stdout.strip() else "{}"
    return {**json.loads(last), "exit_code": cp.returncode, "status": "PASS" if cp.returncode == 0 else "FAIL"}


def main():
    out = {"schema": "crust-net-p1-receipt/v1", "scope": "local loopback research only"}
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    out["revision"] = {"head_before_commit": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current")}
    out["toolchain"] = {
        "node": version(["node", "--version"]),
        "node_bundled_nghttp2": subprocess.run(["node", "-p", "process.versions.nghttp2"], capture_output=True, text=True).stdout.strip(),
        "node_openssl": subprocess.run(["node", "-p", "process.versions.openssl"], capture_output=True, text=True).stdout.strip(),
        "gcc": version(["gcc", "--version"]), "openssl": version(["openssl", "version"]),
        "curl": version(["curl", "--version"]), "python3": platform.python_version(), "lean": version(["lean", "--version"]),
        "libnghttp2_runtime": "libnghttp2.so.14 (1.64.0) installed; libnghttp2 development headers NOT installed",
        "h2_library": "Node.js built-in node:http2 (nghttp2 bundled in Node)",
    }
    work = Path(tempfile.mkdtemp(prefix="crust-net-p1-"))
    try:
        # ---- P0 preservation: run unchanged P0 driver in a temp copy ----
        p0copy = work / "p0copy"
        shutil.copytree(P0, p0copy, ignore=shutil.ignore_patterns("__pycache__", "p1"))
        # run_p0 locates repo root via parents[1]; emulate layout work/research/crust-net
        layout = work / "repo"
        (layout / "research").mkdir(parents=True)
        shutil.move(str(p0copy), str(layout / "research" / "crust-net"))
        for name in ("compiler",):
            (layout / name).symlink_to(ROOT / name)
        (layout / "crust").symlink_to(ROOT / "crust") if (ROOT / "crust").exists() else None
        cp = subprocess.run([sys.executable, str(layout / "research" / "crust-net" / "run_p0.py")], cwd=ROOT,
                            capture_output=True, text=True, timeout=900)
        try:
            p0sum = json.loads(cp.stdout.strip().splitlines()[-1])
        except Exception:  # noqa: BLE001
            p0sum = {"error": cp.stderr[-2000:]}
        p0r = json.loads((layout / "research" / "crust-net" / "receipt.json").read_text())
        out["p0_preserved"] = {"summary": p0sum, "exit_code": cp.returncode,
                               "runtime_cases": [p0r["runtime_interop"]["passed"], p0r["runtime_interop"]["total"]],
                               "adapter_binary_sha256": p0r["build"]["sha256_build1"],
                               "differential": p0r["differential"], "lean": {k: p0r["lean_model_proof"][k] for k in ("theorems", "axioms_used", "status")},
                               "status": "PASS" if cp.returncode == 0 else "FAIL"}
        p0_binary_dir = work / "p0bin"
        p0_binary_dir.mkdir()
        p0bin = p0_binary_dir / "crust_net_adapter"
        subprocess.run(["gcc", *CFLAGS, "-o", str(p0bin), str(P0 / "adapter" / "crust_net_adapter.c"), "-lssl", "-lcrypto"], check=True)

        # ---- repeatable hashes of P1 sources (JS has no build step) ----
        srcs = {str(p.relative_to(P0)): sha(p) for p in sorted(P0.rglob("*"))
                if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith("receipt")}
        node_check = subprocess.run(["node", "--check", str(HERE / "h2_client.mjs")], capture_output=True, text=True)
        node_check2 = subprocess.run(["node", "--check", str(HERE / "fixture_h2_server.mjs")], capture_output=True, text=True)
        out["build"] = {"p1_adapter": "interpreted Node.js (no build step); node --check syntax check",
                        "node_check_exit_codes": [node_check.returncode, node_check2.returncode],
                        "p0_adapter_sha256": sha(p0bin),
                        "status": "PASS" if node_check.returncode == 0 and node_check2.returncode == 0 else "FAIL"}

        certs = work / "certs"
        subprocess.run(["sh", str(P0 / "gen_test_certs.sh"), str(certs)], check=True)

        # ---- HTTP/2 interop ----
        cases = []
        srv = Proc(["node", str(HERE / "fixture_h2_server.mjs"), str(certs / "leaf.pem"), str(certs / "leaf.key"), str(SERVER_MAX_STREAMS)])
        try:
            exp = srv.info["fixtures"]
            m = h2(srv.port, certs / "ca.pem", ["/health", "/empty", "/small.json", "/max.bin"])
            acc = account_batch(m)
            match = all(r["body_sha256"] == exp[r["path"]]["sha256"] and r["body_bytes"] == exp[r["path"]]["bytes"] for r in m.get("requests", []))
            cases.append({"case": "h2 concurrent byte-match /health,/empty,/small.json,/max.bin on one connection",
                          "pass": m["exit_code"] == 0 and match and len(m["requests"]) == 4 and m["alpn"] == "h2"
                                  and m["tls_version"] == "TLSv1.3" and m["authorized"] and acc["batch_result"] == 0
                                  and acc["reuse_observed"] and m["peak_in_flight"] <= CONCURRENCY,
                          "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/over.bin"])
            acc = account_batch(m)
            cases.append({"case": "h2 over_limit /over.bin (4097 B > 4096 B)",
                          "pass": m["requests"][0]["outcome"] == "over_limit" and acc["batch_result"] == 4, "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/slow"], concurrency=1, timeout_ms=500)
            acc = account_batch(m)
            cases.append({"case": "h2 timeout /slow (500 ms deadline, fixture delays 2 s)",
                          "pass": m["requests"][0]["outcome"] == "timed_out" and acc["per_request_results"] == [6], "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/slow", "/slow"], concurrency=2, cancel_after_ms=300)
            acc = account_batch(m)
            cases.append({"case": "h2 cancel two concurrent /slow streams after 300 ms",
                          "pass": [r["outcome"] for r in m["requests"]] == ["canceled", "canceled"] and acc["per_request_results"] == [5, 5],
                          "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/slow"], concurrency=1, timeout_ms=5000)
            acc = account_batch(m)
            cases.append({"case": "h2 /slow completes within 5 s deadline",
                          "pass": m["requests"][0]["outcome"] == "completed" and m["requests"][0]["body_sha256"] == exp["/slow"]["sha256"],
                          "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/health"] * 6, concurrency=3, max_requests=4)
            acc = account_batch(m)
            cases.append({"case": "h2 request-count limit: 6 requested, max_requests 4 -> 2 refused",
                          "pass": len(m["requests"]) == 4 and m["refused_over_request_limit"] == 2 and acc["batch_result"] == 3,
                          "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/max.bin"] * 16, concurrency=CONCURRENCY)
            acc = account_batch(m, budget=TOTAL_BUDGET)
            cases.append({"case": "h2 total budget: 16 x 4096 B = 65536 B within budget",
                          "pass": acc["batch_bytes"] == 65536 and acc["batch_result"] == 0, "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/max.bin"] * 17, concurrency=CONCURRENCY)
            acc = account_batch(m, budget=TOTAL_BUDGET)
            cases.append({"case": "h2 total budget exceeded: 17 x 4096 B = 69632 B > 65536 B",
                          "pass": acc["batch_bytes"] == 69632 and acc["batch_result"] == 5, "adapter": m, "crust": acc})
            m = h2(srv.port, certs / "ca.pem", ["/health"] * 20, concurrency=CONCURRENCY)
            cases.append({"case": "h2 concurrency bound respected (peak_in_flight <= 4, server max 8)",
                          "pass": m["peak_in_flight"] <= CONCURRENCY and m["server_max_concurrent_streams"] == SERVER_MAX_STREAMS
                                  and all(r["outcome"] == "completed" for r in m["requests"]),
                          "adapter": m, "crust": account_batch(m, budget=10**6)})
            m = h2(srv.port, certs / "other-ca.pem", ["/health"])
            cases.append({"case": "negative: h2 untrusted CA rejected", "pass": m["exit_code"] == 4 and m.get("transport") == "tls_verify_failed", "adapter": m})
            for opt in ("--host", "--proxy", "--header", "--user"):
                m = h2(srv.port, certs / "ca.pem", ["/health"], extra=(opt, "x"))
                cases.append({"case": f"negative: option {opt} refused", "pass": m["exit_code"] == 2, "adapter": m})
            m = h2(srv.port, certs / "ca.pem", ["/not-a-fixture"])
            cases.append({"case": "negative: path outside fixed fixture list refused", "pass": m["exit_code"] == 2, "adapter": m})
            # curl reference confirms negotiated HTTP/2 independently.
            cref = subprocess.run(["curl", "-sS", "--noproxy", "*", "--http2", "--cacert", str(certs / "ca.pem"), "-w", "%{http_version}",
                                   "-o", str(work / "curl.out"), f"https://127.0.0.1:{srv.port}/small.json"], capture_output=True, text=True)
            cases.append({"case": "reference: curl --http2 reports negotiated version 2 and matching body",
                          "pass": cref.stdout.strip() == "2" and sha(work / "curl.out") == exp["/small.json"]["sha256"],
                          "curl_http_version": cref.stdout.strip()})
            srv.p.send_signal(signal.SIGUSR1)
            time.sleep(0.3)
        finally:
            tail = srv.close()
        stats = [json.loads(l) for l in tail.splitlines() if l.startswith("{")]
        out["h2_server_stats"] = stats[-1] if stats else None

        # wrong IP certificate
        srv = Proc(["node", str(HERE / "fixture_h2_server.mjs"), str(certs / "wrongip.pem"), str(certs / "wrongip.key")])
        try:
            m = h2(srv.port, certs / "ca.pem", ["/health"])
            cases.append({"case": "negative: h2 wrong-IP certificate rejected", "pass": m["exit_code"] == 4 and m.get("transport") == "tls_verify_failed", "adapter": m})
        finally:
            srv.close()

        # P0 HTTP/1.1-only server: h2 client must NOT report h2 (ALPN offers only http/1.1)
        srv = Proc([sys.executable, str(P0 / "fixture_server.py"), str(certs / "leaf.pem"), str(certs / "leaf.key")])
        try:
            m = h2(srv.port, certs / "ca.pem", ["/health"])
            cases.append({"case": "negative: h2 client against HTTP/1.1-only fixture does not negotiate h2",
                          "pass": m.get("transport") != "ok" and observed_protocol(m) != 2 and not m.get("requests"), "adapter": m})
        finally:
            srv.close()

        passed = sum(bool(c["pass"]) for c in cases)
        out["runtime_interop"] = {"cases": cases, "passed": passed, "failed": len(cases) - passed, "total": len(cases),
                                  "status": "PASS" if passed == len(cases) else "FAIL"}

        # ---- Benchmarks: separate receipts for HTTP/1.1 and HTTP/2 ----
        h1srv = Proc([sys.executable, str(P0 / "fixture_server.py"), str(certs / "leaf.pem"), str(certs / "leaf.key")])
        h2srv = Proc(["node", str(HERE / "fixture_h2_server.mjs"), str(certs / "leaf.pem"), str(certs / "leaf.key"), str(SERVER_MAX_STREAMS)])
        try:
            paths = ["/health", "/empty", "/small.json", "/max.bin"]
            batch = [paths[i % 4] for i in range(16)]
            rng = random.Random(20261227)
            repeats = 8
            res = {k: {"batch_wall_us": [], "cpu": 0.0, "mismatch": 0, "modes": set(), "connections": set()} for k in ("h1_seq", "h2_mux", "h2_seq")}
            order_log = []

            def run_h1(wl):
                ok = True
                for p in wl:
                    cp = subprocess.run([str(p0bin), "--port", str(h1srv.port), "--path", p, "--cafile", str(certs / "ca.pem"),
                                         "--max-body", str(MAX_BODY), "--timeout-ms", "5000"], capture_output=True, text=True)
                    mm = json.loads(cp.stdout.strip().splitlines()[-1])
                    ok = ok and mm.get("body_sha256") == h1srv.info["fixtures"][p]["sha256"] and mm.get("http_version") == "HTTP/1.1" and mm.get("tls_version") == "TLSv1.3"
                return ok, "HTTP/1.1+TLSv1.3", len(wl)

            def run_h2(wl, conc):
                mm = h2(h2srv.port, certs / "ca.pem", wl, concurrency=conc)
                ok = mm.get("alpn") == "h2" and mm.get("tls_version") == "TLSv1.3" and len(mm["requests"]) == len(wl) and all(
                    r["body_sha256"] == h2srv.info["fixtures"][r["path"]]["sha256"] for r in mm["requests"])
                return ok, f"alpn={mm.get('alpn')}+{mm.get('tls_version')}", mm.get("tls_connections")

            for rep in range(repeats):
                order = ["h1_seq", "h2_mux", "h2_seq"]
                rng.shuffle(order)
                order_log.append(order)
                wl = batch[:]
                rng.shuffle(wl)
                for k in order:
                    before = resource.getrusage(resource.RUSAGE_CHILDREN)
                    t0 = time.perf_counter_ns()
                    if k == "h1_seq":
                        ok, mode, conns = run_h1(wl)
                    else:
                        ok, mode, conns = run_h2(wl, CONCURRENCY if k == "h2_mux" else 1)
                    dt = (time.perf_counter_ns() - t0) / 1000
                    after = resource.getrusage(resource.RUSAGE_CHILDREN)
                    res[k]["cpu"] += after.ru_utime - before.ru_utime + after.ru_stime - before.ru_stime
                    res[k]["batch_wall_us"].append(dt)
                    res[k]["modes"].add(mode)
                    res[k]["connections"].add(conns)
                    if not ok:
                        res[k]["mismatch"] += 1
        finally:
            h1srv.close()
            h2srv.close()

        labels = {
            "h1_seq": "HTTP/1.1 + TLS 1.3, P0 C/OpenSSL adapter, one new TLS connection and process per request, sequential",
            "h2_mux": f"h2 + TLS 1.3, Node http2 adapter, one TLS connection reused, up to {CONCURRENCY} concurrent streams, one process per batch",
            "h2_seq": "h2 + TLS 1.3, Node http2 adapter, one TLS connection reused, 1 stream at a time, one process per batch",
        }
        benches = {}
        for k, v in res.items():
            benches[k] = {"label": labels[k], "requests_per_batch": len(batch), "batches": len(v["batch_wall_us"]),
                          "batch_wall_us": {"p50": pct(v["batch_wall_us"], 50), "p95": pct(v["batch_wall_us"], 95), "p99": pct(v["batch_wall_us"], 99),
                                            "mean": round(statistics.mean(v["batch_wall_us"]), 1)},
                          "per_request_amortized_p50_us": round(pct(v["batch_wall_us"], 50) / len(batch), 1),
                          "child_cpu_seconds_total": round(v["cpu"], 4),
                          "observed_protocol": sorted(v["modes"]), "tls_connections_per_batch": sorted(x for x in v["connections"] if x is not None),
                          "mismatches": v["mismatch"], "raw_batch_wall_us": [round(x, 1) for x in v["batch_wall_us"]],
                          "status": "PASS" if v["mismatch"] == 0 else "FAIL"}
        common = {"method": "paired per repeat; variant order shuffled per repeat; request order shuffled per repeat",
                  "workload": "16 requests per batch over /health,/empty,/small.json,/max.bin; 8 repeats", "order_log": order_log,
                  "caveat": "Process model differs: h1_seq spawns one process per request, h2 variants spawn one Node process per batch. "
                            "Wall times include process spawn. Not a like-for-like protocol comparison and not evidence of universal superiority."}
        (HERE / "receipt-http1.json").write_text(json.dumps({"schema": "crust-net-p1-bench/v1", "protocol": "HTTP/1.1", **common, "result": benches["h1_seq"]}, indent=2, sort_keys=True) + "\n")
        (HERE / "receipt-http2.json").write_text(json.dumps({"schema": "crust-net-p1-bench/v1", "protocol": "HTTP/2", **common,
                                                             "result": {"h2_mux": benches["h2_mux"], "h2_seq": benches["h2_seq"]}}, indent=2, sort_keys=True) + "\n")
        out["benchmark"] = {"receipts": ["p1/receipt-http1.json", "p1/receipt-http2.json"],
                            "status": "PASS" if all(b["status"] == "PASS" for b in benches.values()) else "FAIL",
                            **{k: {kk: vv for kk, vv in b.items() if kk != "raw_batch_wall_us"} for k, b in benches.items()}}
    finally:
        shutil.rmtree(work, ignore_errors=True)

    out["differential_p1"] = diff_check(HERE / "test_net_h2_account.py")
    out["differential_p0"] = diff_check(P0 / "test_net_account.py")
    out["lean_model_proof_p1"] = {**lean_check(HERE / "NetH2AccountProof.lean", "CrustNetP1"),
                                  "scope": "model proof of P1 accounting functions only; not HTTP/2 or TLS verification"}
    out["lean_model_proof_p0"] = {**lean_check(P0 / "NetAccountProof.lean", "CrustNet"),
                                  "scope": "model proof of P0 accounting functions only"}
    out["sources_sha256"] = srcs
    out["exact_artifact_check"] = {"status": "NOT RUN", "note": "no compiled Crust artifact is claimed"}
    out["deployment"] = {"status": "NOT RUN", "note": "no deployment; local only"}
    (HERE / "receipt.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    keys = ["p0_preserved", "build", "runtime_interop", "benchmark", "differential_p1", "differential_p0",
            "lean_model_proof_p1", "lean_model_proof_p0", "exact_artifact_check", "deployment"]
    summary = {k: out[k]["status"] for k in keys}
    print(json.dumps(summary))
    return 0 if all(v == "PASS" for k, v in summary.items() if k not in ("exact_artifact_check", "deployment")) else 1


if __name__ == "__main__":
    sys.exit(main())
