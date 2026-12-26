#!/usr/bin/env node
// Crust Net P1 deterministic local HTTP/2 fixture service (test-only).
// Binds ONLY to 127.0.0.1, TLS 1.3 only, ALPN "h2" only, same fixture bodies as P0.
// usage: node fixture_h2_server.mjs CERT KEY [MAX_CONCURRENT_STREAMS]
import crypto from "node:crypto";
import fs from "node:fs";
import http2 from "node:http2";

const MAX_BODY = 4096;
const SLOW_MS = 2000;
const pattern = (n, a, b) => Buffer.from(Array.from({ length: n }, (_, i) => (i * a + b) % 256));
const FIXTURES = {
  "/health": [200, Buffer.from("crust-net p0 ok\n"), "text/plain"],
  "/empty": [200, Buffer.alloc(0), "application/octet-stream"],
  "/small.json": [200, Buffer.from('{"fixture":"crust-net-p0","ok":true,"n":3}\n'), "application/json"],
  "/max.bin": [200, pattern(MAX_BODY, 31, 7), "application/octet-stream"],
  "/over.bin": [200, pattern(MAX_BODY + 1, 17, 3), "application/octet-stream"],
  "/slow": [200, Buffer.from("slow fixture\n"), "text/plain"],
};

const [certPath, keyPath, maxStreamsArg] = process.argv.slice(2);
const maxStreams = maxStreamsArg ? Number(maxStreamsArg) : 100;
let connections = 0;
let peakStreams = 0;
const active = new Map();

const server = http2.createSecureServer({
  key: fs.readFileSync(keyPath),
  cert: fs.readFileSync(certPath),
  minVersion: "TLSv1.3",
  maxVersion: "TLSv1.3",
  ALPNProtocols: ["h2"],
  settings: { maxConcurrentStreams: maxStreams },
});

server.on("session", (session) => {
  connections += 1;
  const id = connections;
  active.set(session, 0);
  session.on("close", () => active.delete(session));
  session.on("error", () => {});
  session.crustId = id;
});

server.on("stream", (stream, headers) => {
  const session = stream.session;
  const n = (active.get(session) || 0) + 1;
  active.set(session, n);
  peakStreams = Math.max(peakStreams, n);
  stream.on("close", () => active.set(session, (active.get(session) || 1) - 1));
  stream.on("error", () => {});
  const path = headers[":path"];
  const method = headers[":method"];
  const respond = () => {
    if (stream.destroyed) return;
    let status, body, ctype;
    if (method !== "GET" || !(path in FIXTURES)) {
      [status, body, ctype] = [404, Buffer.from("not found\n"), "text/plain"];
    } else {
      [status, body, ctype] = FIXTURES[path];
    }
    stream.respond({ ":status": status, "content-type": ctype, "content-length": body.length });
    stream.end(body);
  };
  if (path === "/slow") setTimeout(respond, SLOW_MS);
  else respond();
});

server.on("tlsClientError", () => {});
server.listen(0, "127.0.0.1", () => {
  const fixtures = {};
  for (const [p, [status, body]] of Object.entries(FIXTURES)) {
    fixtures[p] = { status, bytes: body.length, sha256: crypto.createHash("sha256").update(body).digest("hex") };
  }
  console.log(JSON.stringify({ port: server.address().port, max_concurrent_streams: maxStreams, fixtures }));
});

process.on("SIGUSR1", () => {
  console.log(JSON.stringify({ stats: true, connections, peak_concurrent_streams_per_connection: peakStreams }));
});
process.on("SIGTERM", () => process.exit(0));
