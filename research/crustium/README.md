# Crustium — browser research prototype (proposed)

Tracking [#459](https://github.com/Solizardking/Crust/issues/459).

Crustium explores a Chromium-based browser with a Crust-native evidence and policy layer. Preserve Chromium's sandbox and security updates. This is not a replacement rendering engine or a shipped browser.

## Architecture

- Chromium: user-controlled browsing and rendering.
- Crust policy: offline model of fictional permissions, with allow, deny and human-review outcomes.
- Crust evidence: a read-only viewer for existing public, scoped proof receipts.
- Browser harness and macOS harness: MIT upstream references for architecture study only, attributed to Browser Use. Neither harness is installed or connected in this prototype.

## E2B research templates

Reuse the existing `e2b_runtime` and its pinned compiler/desktop build provenance, but keep the research template separate from the general-purpose computer, credentials and deployment tooling.

| Proposed template | Contents and scope |
| --- | --- |
| crustium-research | Isolated desktop with a maintained browser, static mock pages and public sample receipts. No real accounts. |
| crustium-policy-lab | Offline compiler and fictional policy examples; no browser or desktop control interface. |

The template is not ready for provisioning until the maintainer validates isolation and resource limits, records pinned base image and package hashes, and reviews build costs. No real browsing sessions, persistent credentials, account access, OS permissions, control endpoints, stealth or security bypass. No real wallet connection or transaction capability.

## Static prototype

Open `prototype/index.html` in a normal browser from a local checkout. The v0.2 compute workspace uses responsive HTML/CSS, native radio controls for three console views (Terminal, Receipt, Plan), expandable approval information and a local sample JSON file. The terminal is explicitly an illustrative transcript, and all compute/session/telemetry states are disconnected. Template cards are plans, not provisioned resources. No JavaScript, remote resources, authentication, browser agent, external requests or execution. The demo receipt and policy preview are deliberately fictional and cannot approve anything.

Browser Use's documented structured outputs, cost and observability reporting and scoped permission features are future research topics, not capabilities of this prototype. Railway's existing provider configuration remains unchanged.

## Offline receipt preview

`receipt_preview.py` reads a user-selected local public JSON receipt, uses the existing shared schema validator, and emits a descriptive summary with the input hash. It does not open embedded artifact paths, execute commands, verify proof claims, fetch URLs or authorize actions. Test suite: `python3 -m unittest tests.test_crustium_receipt_preview`. The implementation is not connected to the static browser concept or any cloud provider.

## Deliverable and acceptance

First demonstrate a static compute workspace and a receipt viewer with deterministic synthetic data. Check desktop and mobile layout, keyboard navigation, all three console views and the sample JSON download before calling the frontend reviewed. Verify that a direct human user can read evidence and understand its limitations. The policy model is independent of browser execution; approval in the model does not grant actual permissions. Before expansion, review the security boundary, retention, redaction and consent requirements.

No template build, cloud execution, deployment, external communication or spending is performed by this proposal. Existing compiler and computer templates remain unchanged.
