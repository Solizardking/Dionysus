# Quantum escrow — Crust vs Anchor (research candidate)

Reference: [ASCorreia/quantum-escrow](https://github.com/ASCorreia/quantum-escrow/tree/bc94503f2791c8d5a10148c898665eea6f1ce172) at full pin `bc94503f2791c8d5a10148c898665eea6f1ce172`. Reference README reports 18 EdgeNet tests, Anchor 1.2.1, 8,036-byte atomic make+take transaction containing two ML-DSA-44 typed signers. Public key plus signature is 3,734 bytes per signer; reported cap 8,192 bytes (156 bytes headroom). The validator verifies the signatures and sets signer flags, not the escrow program. None of these network results was independently reproduced here. Reference licensing was not confirmed; no upstream source is copied.

## Initial result (NOT a matched benchmark)

An original native Crust token-for-token escrow subset with make, take and refund, using existing Crust program syntax and SPL token CPIs. Pre-created token and state accounts; same named maker/taker and mint checks. Compiled at `435e923f802b0230e2e444aaf88d1861d2700d56`, devnet compile-time layout (not verified on EdgeNet).

- 13,480-byte ELF, SHA-256 c1e1868b92c66acdc258d155fea70e86cf0c99dcd47f7cb7eb4dafa7eb4efa52.
- Z3 5.5.0: 573 bytecode paths and all 14 written rules proved within existing checker model/rollback assumptions.
- Local LiteSVM (solders 0.29.0) synthetic pre-created-account fixture: make 2,943 CU; take 4,290; refund 2,927. Eight checks passed (take, refund, six rejections); no claim about network CU, validator PQ cost or full lifecycle.
- The local harness sets signer flags with signature verification disabled. It does **not** exercise ML-DSA-44. Its fixture manually installs state and token accounts and runs separate invocations; it is not an atomic two-signature transaction.
- Candidate uses a separately signed pre-allocated deal account and a different PDA scheme, does not create missing ATAs or close the SPL vault, uses legacy SPL token transfer CPI rather than all Anchor transfer-checked/account interface semantics, and imposes additional distinct-mints/empty-vault constraints. **This is not equivalent to the Anchor program and cannot claim a CU or binary-size victory.** Do not deploy or use with real funds.

From a clean Crust checkout with solders==0.29.0 and z3-solver==5.5.0 available:
```sh
PYTHONPATH=. python3 -B research/quantum-escrow/replay.py
PYTHONPATH=. python3 -B - <<'PY'
from pathlib import Path
from verify.program import prove_program
import json
print(json.dumps(prove_program(Path("research/quantum-escrow/quantum_swap.crust").read_text(), network="devnet"), indent=2))
PY
```

## Matched comparison gate

1. Build original baseline from pinned reference and verified license/toolchain. Do not run upstream `anchor test` blindly: it deploys and broadcasts. Pin actual EdgeNet genesis, validator version, and typed-signer feature status via public read-only checks. Keep secrets out of the repo.
2. Implement a real Crust PDA-backed escrow initialization, ATA creation parity, validated mint decimals, two SPL TransferChecked operations, vault close and rent return. Preserve all named-taker/maker authority, owner, mint, PDA and replay checks; document same-mint and pre-existing-vault semantics. Separate SPL Token-2022 from legacy SPL tests. Exact Anchor error codes may differ; compare successful balances and entire rollback on failures.
3. Prove the compiler-emitted bytes and state/data effects of make, take, refund with explicit runtime/CPI trust boundary. Re-run negative controls and a distinct oracle. Measure accepted/refused calls separately.
4. Reuse Crust web3.js v4 adapter work [#241](https://github.com/Solizardking/Crust/pull/241), with pinned TransactionV2 and typed signer format (SIMD-0759). Construct identical atomic make+take with maker/taker taking the same roles, two ML-DSA-44 signatures, **no extra deal signer** (PDA), identical fees/load budgets/account setup. Encode and simulate only in authorized isolated environment; measure complete serialized byte size and headroom. Any live EdgeNet signing/broadcast or deployment requires explicit separate owner approval and fresh test-only keys; never real funds.
5. Record both matched binary sizes, transaction bytes, program and transaction CU (including CPI/account setup), separate validator verification measurements if available, accepted/rejected outcomes, balance/rent hashes, exact revisions. Run identical preinitialized and missing-ATA cases. Do not compare subset candidate CU with upstream end-to-end CU. Publish raw data and losses. Independent reproduction before a winner claim.

Stage status: build PASS (local subset), local runtime PASS (8 cases), scoped Z3 exact-byte PASS (14 written rules), Lean exact-byte certificate NOT RUN, matched Anchor replay NOT RUN, two-signature EdgeNet execution NOT RUN, deployment NOT RUN. Unaffiliated research, no audit.

## Follow-up: typed signature byte budget

`PYTHONPATH=. python3 -B research/quantum-escrow/wire_budget.py` computes a structural byte budget from the actual generated IDL and the pinned local v2wire.ts format. The present subset has 11 distinct account/program addresses, message data sizes 120 and 8 bytes, and three required signers (maker, taker, deal). With 8 config bytes, two ML-DSA-44 records and one Ed25519 record, the estimate is 8,085 bytes, 107 bytes under the reference-reported 8,192-byte cap. Removing only the deal signature would produce an illustrative 8,020-byte estimate; this is **not a valid two-signer candidate**. Missing PDA creation, account initialization, rent/vault closing and other parity work changes the message. The report explicitly marks the candidate ineligible for a matched two-signer comparison. No actual v2 serialization, signature generation or network test was performed.
