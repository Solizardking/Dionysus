# Can editing a hidden card make it reappear?

Only an explicit relist brings Atlas back. Try this offline from the Crust root
(Python 3.10+, standard library and the compiler in this checkout):

    python3 -B research/crust-metaplex-agents/lifecycle/replay.py

The runner prints this walkthrough, checks both backends against a hand-written
table, tests five deliberately broken variants in memory and compares the
result to [receipt.json](receipt.json). A mismatch exits nonzero. Only use
`--record` to regenerate the receipt after reviewing a fixture change.

| Action | Stored title | Reader sees | Reason |
| --- | --- | --- | --- |
| register | Atlas | Atlas | first listing |
| hide | Atlas | — | keep the record |
| hide | Atlas | — | duplicate |
| edit@1 | Atlas North | — | revision 1 matched |
| edit@1 | Atlas North | — | stale base, ignored |
| relist | Atlas North | Atlas North | current revision only |

## What the reader learns

A lookup returns zero or a revision number indexing a fictional title.
Registration creates one directory entry. It cannot establish ownership,
confer permission to run anything or verify a claim about an agent. There is
no owner, executable, permission bit or external action in this model. Hiding
removes a search result. Anyone holding the fixture can still read its data.

The three titles are immutable. The second edit (edit@2) changes Atlas North
to Atlas North 2 only from revision 2. Before registration all other actions
are inert. Re-registering preserves both visibility and revision. These are
local teaching choices. There is no live registration, asset, network call,
credential, delegation, signing, payment, deletion, concurrent writer or
claim of Metaplex protocol compatibility. Independent community research.

## How to audit it

- [Crust](lifecycle.crust) computes phase and revision separately from the
  same old state. Pair them before lookup. The phase/revision pair must be
  absent/zero or visible or hidden with revision 1–3.
- [Replay](replay.py) specifies seven rows independently. Each lists the
  stored pair, public revision and five destinations in ACTIONS order.
  It walks breadth first from empty through length five, including empty
  (3,906 prefixes, all 35 state/action pairs per backend). A disagreement
  reports a shortest failing path and both values. The longer walkthrough
  above is illustrative. The bounded run is a differential test, not a proof.
- Negative controls expose a hidden result, accept a mismatched edit,
  resurface on duplicate registration, ignore relisting or return the old
  title. Each must fail on the expected shortest path on both backends.
- Receipt pins the LF source bytes, runner including fixtures, and ordered
  trace of actions, stored pair and public revision. Reference run with
  CPython 3.14.9 and the interpreter and Python generator at
  [Crust 2ab44a56](https://github.com/Solizardking/Crust/tree/2ab44a56fe334e0df90a5f4fd11a43e3f42e4eca/compiler).
  The two paths share compiler infrastructure. The expected table uses neither.

Scope from [MPL-03 design](https://github.com/Solizardking/Crust/blob/3d42672b3e3935da5c9a1c5889e56d1e97e558c5/research/crust-metaplex-agents/README.md)
and [activation](https://github.com/Solizardking/Crust/issues/588#issuecomment-8075995944).
Original Apache-2.0 example under the repository license. No third-party code
copied. OpenAI Codex assisted with design, implementation, checks and writing.
