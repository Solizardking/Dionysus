# PUMP-02: synthetic launch accounting lifecycle (#649)

Owner-approved research bounty slot PUMP-02 (0.25 SOL on documented
maintainer acceptance, deadline January 6, 2027). Activated for
@naanoohaanaa by the maintainer on 2026-12-26; one active slot total.
Star and fork are welcomed, not required for this slot.

## Scope

Model-level bookkeeping for fictional launch state transitions, compared
with a pinned public specification. Strictly offline and synthetic: no
real token launch, accounts, transactions, signing, broadcasting, funds,
deployment or live API testing. No partnership or production
compatibility claim.

## Pinned references

- Public specification: `pump-fun/pump-public-docs`,
  `docs/PUMP_PROGRAM_README.md`, sections "State / Bonding curve" and
  "Instructions", pinned at
  `e244b35ba70864c029411e81ed1bbd4dee4d2926`. That repository has no
  license file, so rules are cited by section; no text or code is copied.
- Crust source base: `Solizardking/Crust` at `435e923f` (local clone pin
  when work started).

## Deliverables

- `pump_lifecycle.crust` — original native Crust bookkeeping model:
  `create`, `buy`, `sell`, `migrate` over virtual/real token and SOL
  reserve counters, total supply, and `complete`/`migrated` flags, with
  account invariants (constant virtual-minus-real offsets on both sides,
  real token reserves never above the initial amount or total supply,
  migrated implies complete with zero real tokens).
- `pump_lifecycle.idl.json`, `pump_lifecycle.proof.json` — generated
  interface/proof artifacts for the model.
- `reference.py` — independent Python reference written from the pinned
  specification's transition rules, not from the Crust source.
- `results.json` — recorded reference run summary.

## Rules modelled

- Creation initialises virtual/real token reserves, virtual SOL reserves
  and total supply from configuration; real SOL starts at 0.
- Buy decreases virtual and real token reserves by the same token amount
  and increases virtual and real SOL reserves by the same lamport amount;
  sell moves both pairs the other way by the same amounts.
- `complete` starts false and is set true at the end of the buy that
  leaves real token reserves at zero.
- `migrate` applies only to a completed curve (complete and zero real
  token reserves) and is idempotent.

## Reproduce

```sh
python3 reference.py
```

Recorded result (`results.json`): 203 fixtures, 8,019 steps; invariants
held after every step; rejected steps left state unchanged; all four
mutation controls caught (unequal token move, migrate before empty,
oversell, non-idempotent migrate); outcomes SHA-256
`3996ab264aacce31b662ea5fe67adbd4b8a59fe7e311e04fa65682aa241e50a8`.

Artifact SHA-256:

- `pump_lifecycle.crust`
  `55601e40e9941096d445ec8bf201843ff8fe2ce774711862b158866217ad36f9`
- `reference.py`
  `377a782d71256cc4097919565cc69f187790183344cbb776717a14ec714427d1`
- `pump_lifecycle.idl.json`
  `82d10fcbf4ada1a5cec412a222970e80559e9b1e83e476c8c0f53b493945607a`
- `pump_lifecycle.proof.json`
  `5a4dd60c24c4770ed92ceb8136ba35cb0efebd19d77afe84429b978aff5577b8`

## Limitations

- Pricing is out of scope: the bonding-curve formula and fees are not
  modelled; buy/sell amounts are inputs to the bookkeeping model.
- Where the pinned specification is silent, model choices are explicit:
  trading is halted once `complete` is true (including sells), creation
  requires positive real token reserves and virtual SOL, and overflow of
  virtual SOL reserves is rejected rather than wrapped.
- Model-level checks only; no claim about the deployed program's
  behaviour, accounts, or economics.
- Reward is not escrowed; acceptance and payout are separate, and claims
  use https://crust.trade/claim once it opens for all contributors.

## Disclosure

AI-assisted work. Every result above was re-run and verified locally by
the contributor before submission. Commits are DCO signed-off
(`git commit -s`). No wallet address or personal data is included.
