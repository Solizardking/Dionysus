# Crust Net P0 — local HTTP/1.1 + TLS 1.3 research adapter

Status: local research milestone, unreviewed, not deployed. Host-side only.
Nothing here adds networking to Solana program execution, the native sBPF
compiler, on-chain APIs, or Crustium.

## Architecture

```
                 127.0.0.1 only (loopback), TLS 1.3 pinned, HTTP/1.1
  +-----------------------------+        +----------------------------------+
  | fixture_server.py           | <----> | adapter/crust_net_adapter.c      |
  | Python ssl fixture service  |  TLS   | C client on OpenSSL libssl 3.5   |
  | /health /empty /small.json  |  1.3   | verify chain + IP 127.0.0.1      |
  | /max.bin /over.bin /slow    |        | fixed path list, no proxy/header |
  +-----------------------------+        +----------------+-----------------+
   disposable test CA from                                | JSON metadata:
   gen_test_certs.sh (runtime,                            | status, bytes, sha256,
   temp dir, never committed)                             | TLS/HTTP version, outcome
                                                          v
                                         +----------------------------------+
                                         | run_p0.py driver                 |
                                         | maps outcome -> lifecycle state  |
                                         +----------------+-----------------+
                                                          v
   +----------------------------+        +----------------------------------+
   | reference_model.py         | <----> | net_account.crust                |
   | independent Python model   |  diff  | pure status / byte / budget /    |
   | test_net_account.py        |  test  | lifecycle / result accounting    |
   +----------------------------+        +----------------+-----------------+
                                                          |
                                                          v model only
                                         +----------------------------------+
                                         | NetAccountProof.lean (Lean 4.36) |
                                         +----------------------------------+
```

## Files

| File | Purpose |
| --- | --- |
| `net_account.crust` | Pure Crust accounting: status class, overflow-safe chunk accumulation, body/budget check, declared-length checks, request-count limit, lifecycle transitions, deterministic result code |
| `reference_model.py` | Independent reference written from the code tables with unbounded Python ints |
| `test_net_account.py` | Deterministic differential suite: Crust interpreter and compiled Python backend vs reference |
| `NetAccountProof.lean` | Lean 4.36.0 model proof of the accounting invariants |
| `adapter/crust_net_adapter.c` | Loopback-only TLS 1.3 / HTTP/1.1 client using OpenSSL |
| `fixture_server.py` | Loopback-only TLS 1.3 fixture service |
| `gen_test_certs.sh` | Runtime generation of disposable test CA, 127.0.0.1 leaf, wrong-IP leaf, untrusted CA |
| `run_p0.py` | End-to-end driver that writes `receipt.json` |
| `receipt.json` | Latest local receipt |

## Reproduce

From the repository root, offline, with the installed toolchain:

    python3 research/crust-net/run_p0.py

Individual checks:

    ./crust check research/crust-net/net_account.crust
    python3 research/crust-net/test_net_account.py
    (cd research/crust-net && lean NetAccountProof.lean)

## Dependency pins (installed on the box, nothing installed for this work)

- gcc (Debian 14.2.0-19) 14.2.0
- OpenSSL 3.5.10 (libssl-dev headers present; adapter links libssl.so.3 / libcrypto.so.3 dynamically)
- curl 8.14.1 with OpenSSL 3.5.10, used only as the benchmark reference client. libcurl development headers are NOT installed (`/usr/include/curl` absent) and `pkg-config` is not installed, so the adapter uses OpenSSL directly rather than libcurl.
- Python 3.13.5 (fixture service and driver)
- Lean 4.36.0 (commit 611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9)
- rustc: not configured on this box (not needed)

## Result codes (Crust `classify_result`)

0 invalid_status, 1 ok, 2 redirect_refused, 3 http_error, 4 over_limit,
5 canceled, 6 timed_out, 7 incomplete, 8 length_mismatch, 9 request_limit,
10 invalid_state. Precedence: request limit, lifecycle, byte/budget limits,
declared-length mismatch, then status class.

Limits used by the driver: max body 4096 B, total budget 65536 B, max requests 64.

## Licensing

`REUSE.toml` applies `LicenseRef-Crust-Proprietary` to `**` by default, and
overrides `research/crust-net/**` to Apache-2.0
(`SPDX-FileCopyrightText = "2026 Solana Clawd"`). The files in this directory,
including this README, are therefore Apache-2.0. OpenSSL is Apache-2.0 and is
dynamically linked, not vendored.

## Evidence boundaries and limitations

- The Lean file is a MODEL proof of the accounting functions only. It does not
  prove the Crust compiler/interpreter, any compiled artifact, HTTP, or TLS.
  Model-to-source correspondence is finite differential testing only.
- OpenSSL, the Python ssl fixture, the OS and the C adapter are trusted
  components; Crust does not verify them.
- HTTP/1.1 support is minimal: GET, fixed fixture paths, Content-Length
  responses, Connection: close. Transfer-Encoding/chunked, redirects,
  keep-alive and connection reuse are not implemented.
- TLS 1.3 is pinned on both ends; the adapter reports the negotiated version
  and refuses anything else. Certificate verification is never disabled.
- The adapter reads at most max_body + 1 body bytes, so an over-limit body is
  detected without buffering the whole response.
- Benchmark timings are per-process wall times that include process spawn, on
  one shared box; they are not a protocol-level performance claim.
- `ru_maxrss` is the high-water mark across all children of the driver, so the
  RSS figure is not attributable to one client.
- No HTTP/2, HTTP/3/QUIC, io_uring, external network, or deployment.

## P1 — HTTP/2 over TLS 1.3 (local loopback research)

P1 adds HTTP/2 through a maintained implementation: Node.js `node:http2`,
which bundles nghttp2 (Node v24.24.0 reports nghttp2 1.71.0). The system
`libnghttp2.so.14` (1.64.0) runtime is installed, but its development headers
are not, and nothing was installed for this work. The P0 C/OpenSSL HTTP/1.1
adapter is unchanged.

```
  127.0.0.1, TLS 1.3 pinned, ALPN "h2" only
  +------------------------------+      +-----------------------------------+
  | p1/fixture_h2_server.mjs     | <--> | p1/h2_client.mjs                  |
  | Node http2 secure server     |  h2  | one TLS connection reused;        |
  | same fixture bodies as P0    |      | one stream per request; bounded   |
  | maxConcurrentStreams = 8     |      | concurrency, body, request limits |
  +------------------------------+      +----------------+------------------+
   disposable runtime test CA                           | JSON: observed ALPN,
   (gen_test_certs.sh)                                  | TLS version, per-stream
                                                        | status/bytes/sha256
                                                        v
  +---------------------------+         +-----------------------------------+
  | net_account.crust (P0)    | <-----> | p1/run_p1.py driver               |
  | per-request result        |         +----------------+------------------+
  +---------------------------+                          |
  +---------------------------+                          v
  | p1/net_h2_account.crust   |  batch protocol / concurrency / reuse /
  | p1/NetH2AccountProof.lean |  request-limit / budget classification
  | p1/reference_h2_model.py  |  + differential tests
  +---------------------------+
```

HTTP/2 is recorded only from the observed ALPN (`h2`) and TLS version
(`TLSv1.3`) on an authorized connection, never from a requested option. A
curl `--http2` request is used as an independent reference and reports
negotiated version `2`.

Benchmarks are written separately: `p1/receipt-http1.json` and
`p1/receipt-http2.json`. The HTTP/1.1 variant starts one process and one TLS
connection per request; the HTTP/2 variants start one Node process per batch
and reuse one TLS connection. Because the process models differ, the timings
are not a like-for-like protocol comparison.

Reproduce: `python3 research/crust-net/p1/run_p1.py` (runs the P0 suite from a
temporary copy, so the committed P0 `receipt.json` is preserved).

P1 limitations: no HPACK inspection, no server push, no trailers, no
chunked/streaming uploads, no connection pooling across processes. Node,
nghttp2, OpenSSL and the fixture server are trusted components. The Lean P1
file is a model proof of the P1 accounting functions only.
