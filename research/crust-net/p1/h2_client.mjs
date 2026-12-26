#!/usr/bin/env node
// Crust Net P1 local HTTP/2 adapter (Node.js built-in http2, backed by nghttp2).
//
// Connects ONLY to https://127.0.0.1:<port> with TLS 1.3 pinned and ALPN "h2".
// Certificate chain and IP identity (127.0.0.1) verification are ALWAYS enabled.
// One TLS connection is opened and reused for every request in the batch; each
// request is one HTTP/2 stream. No proxies, custom headers or credentials.
//
// usage: node h2_client.mjs --port P --cafile CA --paths /a,/b --max-body N
//          --concurrency C --timeout-ms T [--cancel-after-ms M] [--max-requests R]
import crypto from "node:crypto";
import fs from "node:fs";
import http2 from "node:http2";

const ALLOWED = new Set(["/health", "/empty", "/small.json", "/max.bin", "/over.bin", "/slow"]);
const EXIT = { ok: 0, usage: 2, connect: 3, verify: 4, protocol: 8 };

function parseArgs(argv) {
  const out = {};
  const known = new Set(["--port", "--cafile", "--paths", "--max-body", "--concurrency", "--timeout-ms", "--cancel-after-ms", "--max-requests"]);
  for (let i = 0; i < argv.length; i += 2) {
    if (!known.has(argv[i]) || i + 1 >= argv.length) throw new Error(`unknown or incomplete option ${argv[i]} (hosts, proxies, headers and credentials are not accepted)`);
    out[argv[i].slice(2)] = argv[i + 1];
  }
  return out;
}

function int(v, lo, hi, name) {
  if (v === undefined || !/^[0-9]+$/.test(v)) throw new Error(`bad ${name}`);
  const n = Number(v);
  if (n < lo || n > hi) throw new Error(`bad ${name}`);
  return n;
}

const nowUs = () => Number(process.hrtime.bigint() / 1000n);

async function main() {
  let a;
  try {
    a = parseArgs(process.argv.slice(2));
  } catch (e) {
    console.error(e.message);
    return EXIT.usage;
  }
  let port, maxBody, concurrency, timeoutMs, maxRequests, cancelAfterMs = null;
  let paths;
  try {
    port = int(a.port, 1, 65535, "port");
    maxBody = int(a["max-body"], 0, 64 * 1024 * 1024, "max-body");
    concurrency = int(a.concurrency, 1, 64, "concurrency");
    timeoutMs = int(a["timeout-ms"], 1, 600000, "timeout-ms");
    maxRequests = a["max-requests"] === undefined ? 64 : int(a["max-requests"], 0, 1024, "max-requests");
    if (a["cancel-after-ms"] !== undefined) cancelAfterMs = int(a["cancel-after-ms"], 0, 600000, "cancel-after-ms");
    paths = String(a.paths || "").split(",").filter(Boolean);
    if (!paths.length || !paths.every((p) => ALLOWED.has(p))) throw new Error("path not in fixed fixture list");
    if (!a.cafile) throw new Error("missing --cafile");
  } catch (e) {
    console.error(e.message);
    return EXIT.usage;
  }

  const started = nowUs();
  const result = {
    adapter: "crust-net-p1-node-http2",
    host: "127.0.0.1",
    port,
    requested_paths: paths,
    max_body_bytes: maxBody,
    concurrency_limit: concurrency,
    max_requests: maxRequests,
    connection_reused: false,
    tls_connections: 0,
    alpn: "",
    tls_version: "",
    tls_cipher: "",
    authorized: false,
    server_max_concurrent_streams: null,
    peak_in_flight: 0,
    refused_over_request_limit: 0,
    requests: [],
  };

  const session = http2.connect(`https://127.0.0.1:${port}`, {
    ca: fs.readFileSync(a.cafile),
    rejectUnauthorized: true,
    minVersion: "TLSv1.3",
    maxVersion: "TLSv1.3",
    ALPNProtocols: ["h2"],
    servername: undefined,
  });
  result.tls_connections = 1;

  const connectOutcome = await new Promise((resolve) => {
    const t = setTimeout(() => resolve({ kind: "timeout" }), timeoutMs);
    session.once("connect", () => { clearTimeout(t); resolve({ kind: "connected" }); });
    session.once("error", (err) => { clearTimeout(t); resolve({ kind: "error", err }); });
  });

  if (connectOutcome.kind !== "connected") {
    const err = connectOutcome.err;
    const code = err && (err.code || "");
    const verifyCodes = ["UNABLE_TO_GET_ISSUER_CERT", "UNABLE_TO_VERIFY_LEAF_SIGNATURE", "DEPTH_ZERO_SELF_SIGNED_CERT",
      "SELF_SIGNED_CERT_IN_CHAIN", "ERR_TLS_CERT_ALTNAME_INVALID", "CERT_SIGNATURE_FAILURE", "UNABLE_TO_GET_ISSUER_CERT_LOCALLY"];
    result.authorized = false;
    result.authorization_error = err ? String(err.authorizationError || code) : "";
    if (connectOutcome.kind === "timeout") result.transport = "timeout";
    else if (verifyCodes.includes(code) || (err && err.authorizationError)) result.transport = "tls_verify_failed";
    else if (code === "ECONNREFUSED") result.transport = "connect_failed";
    else result.transport = "tls_or_protocol_failed";
    result.detail = err ? String(err.message) : connectOutcome.kind;
    result.elapsed_us = nowUs() - started;
    session.destroy();
    console.log(JSON.stringify(result));
    return result.transport === "tls_verify_failed" ? EXIT.verify : result.transport === "connect_failed" ? EXIT.connect : EXIT.protocol;
  }

  const sock = session.socket;
  result.alpn = sock.alpnProtocol || "";
  result.tls_version = sock.getProtocol() || "";
  result.tls_cipher = (sock.getCipher() || {}).standardName || "";
  result.authorized = sock.authorized === true;
  if (result.alpn !== "h2" || result.tls_version !== "TLSv1.3" || !result.authorized) {
    result.transport = "protocol_mismatch";
    result.elapsed_us = nowUs() - started;
    session.destroy();
    console.log(JSON.stringify(result));
    return EXIT.protocol;
  }
  session.on("remoteSettings", (s) => { result.server_max_concurrent_streams = s.maxConcurrentStreams ?? null; });
  session.on("error", () => {});
  result.transport = "ok";

  // Request-count budget: refuse to start requests beyond max_requests.
  const admitted = paths.slice(0, maxRequests);
  result.refused_over_request_limit = paths.length - admitted.length;
  result.connection_reused = admitted.length > 1;

  let inFlight = 0;
  let next = 0;
  const deadline = started + timeoutMs * 1000;
  let cancelled = false;
  let cancelTimer = null;
  const pending = new Set();
  if (cancelAfterMs !== null) {
    cancelTimer = setTimeout(() => {
      cancelled = true;
      for (const s of pending) s.close(http2.constants.NGHTTP2_CANCEL);
    }, cancelAfterMs);
  }

  function runOne(index, path) {
    return new Promise((resolve) => {
      const t0 = nowUs();
      const rec = { index, path, stream_id: null, status: 0, body_bytes: 0, body_sha256: "", has_content_length: false,
        content_length: 0, over_limit: false, outcome: "active", error: "" };
      const remainingMs = Math.max(1, Math.ceil((deadline - nowUs()) / 1000));
      const req = session.request({ ":method": "GET", ":path": path });
      pending.add(req);
      req.setTimeout(remainingMs, () => { rec.outcome = "timed_out"; req.close(http2.constants.NGHTTP2_CANCEL); });
      const chunks = [];
      let bytes = 0;
      let stopped = false;
      req.on("response", (h) => {
        rec.stream_id = req.id ?? null;
        rec.status = Number(h[":status"]) || 0;
        if (h["content-length"] !== undefined) {
          rec.has_content_length = true;
          rec.content_length = Number(h["content-length"]);
          if (rec.content_length > maxBody) rec.over_limit = true;
        }
      });
      req.on("data", (c) => {
        if (stopped) return;
        bytes += c.length;
        if (bytes > maxBody) {
          rec.over_limit = true;
          stopped = true;
          chunks.push(c.subarray(0, Math.max(0, c.length - (bytes - (maxBody + 1)))));
          req.close(http2.constants.NGHTTP2_CANCEL);
          return;
        }
        chunks.push(c);
      });
      const finish = () => {
        pending.delete(req);
        rec.body_bytes = bytes;
        if (rec.over_limit) rec.outcome = "over_limit";
        else if (rec.outcome === "active") rec.outcome = cancelled ? "canceled" : "completed";
        if (rec.outcome === "completed") rec.body_sha256 = crypto.createHash("sha256").update(Buffer.concat(chunks)).digest("hex");
        rec.elapsed_us = nowUs() - t0;
        resolve(rec);
      };
      let done = false;
      const once = () => { if (!done) { done = true; finish(); } };
      req.on("close", once);
      req.on("error", (e) => { rec.error = String(e.code || e.message); if (rec.outcome === "active") rec.outcome = cancelled ? "canceled" : "error"; });
      req.end();
    });
  }

  await new Promise((resolveAll) => {
    let finished = 0;
    if (admitted.length === 0) return resolveAll();
    const launch = () => {
      while (inFlight < concurrency && next < admitted.length) {
        const i = next++;
        inFlight += 1;
        result.peak_in_flight = Math.max(result.peak_in_flight, inFlight);
        runOne(i, admitted[i]).then((rec) => {
          result.requests.push(rec);
          inFlight -= 1;
          finished += 1;
          if (finished === admitted.length) resolveAll();
          else launch();
        });
      }
    };
    launch();
  });
  if (cancelTimer) clearTimeout(cancelTimer);
  result.requests.sort((x, y) => x.index - y.index);
  result.elapsed_us = nowUs() - started;
  session.close();
  console.log(JSON.stringify(result));
  return EXIT.ok;
}

main().then((code) => { process.exitCode = code; setTimeout(() => process.exit(code), 50).unref(); });
