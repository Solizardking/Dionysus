#!/usr/bin/env python3
"""Write site/quantum.html from the Quantum Olympics files.

    python3 scripts/quantum_page.py           write the page
    python3 scripts/quantum_page.py --check   fail if it is stale

Official board figures and Crust's own readings come from different files and stay in different tables.
"""
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRACK = ROOT / "research/quantum-olympics/replay"
PAGE = ROOT / "site/quantum.html"
REPO = "https://github.com/Solizardking/Crust/blob/main/"


def table(caption, head, rows):
    cells = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (f'<div class="tablewrap" tabindex="0" role="region" aria-label="{caption}"><table><caption>{caption}</caption>'
            f'<thead><tr>{"".join(f"<th scope=col>{h}</th>" for h in head)}</tr></thead><tbody>{cells}</tbody></table></div>')


def link(url, text):
    return f'<a href="{html.escape(url)}">{html.escape(str(text))}</a>'


def page():
    track = json.loads((TRACK / "track.json").read_text(encoding="utf-8"))
    chain = json.loads((TRACK / "devnet-replay.json").read_text(encoding="utf-8"))
    local = json.loads((ROOT / "examples/pq-registry-gate/results/litesvm.json").read_text(encoding="utf-8"))
    official, names = track["official"], {c["n"]: c["name"] for c in track["official"]["challenges"]}
    boards = table("Official boards, read December 22, 2026", ("Challenge", "Measured", "Board value", "Rank then"), [
        (f"{c['n']:02} {html.escape(c['name'])}", html.escape(c.get("metric", "No board")),
         f"{c['value']:,}" if "value" in c else "–", f"{c['rank']} of {c['entries']}" if "rank" in c else "–")
        for c in official["challenges"]])
    what = {t["n"]: t["what"] for t in track["transactions"]}
    receipts = table("Devnet transactions, read back by Crust", ("Challenge", "What it did", "Compute units", "Bytes", "Transaction"), [
        (f"{t['n']:02} {html.escape(names[t['n']])}", html.escape(what[t["n"]]), f"{t['compute_units']:,}", f"{t['bytes']:,}",
         link(f"https://explorer.solana.com/tx/{t['signature']}?cluster=devnet", t["signature"][:8] + "…"))
        for t in chain["transactions"]])
    rows = []
    for key, label in track["programs"].items():
        used = [u for t in chain["transactions"] for u in t["programs"].get(key, [])]
        if "verifier" in label:
            low, high = min(used), max(used)
            rows.append((html.escape(label), "Solana devnet", f"{low:,}" if low == high else f"{low:,} to {high:,}",
                         len(used), f"{chain['programs'][key]['bytes']:,}"))
    runs = [c["compute_units"] for c in local["cases"] if c["program"] == "verifier" and c["exit"] == 0]
    rows.append(("Crust's ML-DSA-44 registry verifier", "Local VM", f"{min(runs):,} to {max(runs):,}", len(runs),
                 f"{local['programs']['verifier']['bytes']:,}"))
    costs = table("Cost of checking a signature", ("Program", "Where", "Compute units", "Runs", "Program bytes"), rows)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Crust Quantum Olympics | Post-quantum research on Solana</title><meta name="description" content="Post-quantum signature receipts, costs and key-rotation proofs on Solana test networks, with their limits."><link rel="canonical" href="https://crust.trade/quantum"><link rel="stylesheet" href="/research.css"><style>.tablewrap{{overflow-x:auto;margin:20px 0}}table{{border-collapse:collapse;width:100%;min-width:560px}}caption{{text-align:left;font-weight:700;padding:0 0 10px}}th,td{{text-align:left;padding:10px 14px 10px 0;border-bottom:1px solid #30394a;font-variant-numeric:tabular-nums}}</style></head>
<body><main><nav><a href="https://crust.trade">🦞 CRUST</a><a href="/research.html">Research</a><a href="/evidence.html">Evidence</a><a href="https://github.com/Solizardking/Crust">GitHub</a></nav>
<header><p class="eyebrow">RESEARCH / POST-QUANTUM</p><h1>Crust<br><span>Quantum Olympics</span></h1><p>A community companion to Solana's {link(official["url"], "Quantum Readiness Challenges")}. We read the results back from devnet, measure what signatures cost, and prove rules for changing keys. It is not run or endorsed by the Solana Foundation.</p></header>
<section><h2>What the official judge recorded</h2><p>Builder <b>{html.escape(track["builder"])}</b> passed all ten challenges. These are the {link(official["boards"], "official boards'")} figures as {link(official["source"], "PqAI saved them")}. Ranks change as others submit, and Crust did not measure these numbers.</p>{boards}</section>
<section><h2>What Crust read back</h2><p>Crust fetched {len(chain["transactions"])} saved transactions from public devnet, checked the builder's signature on each, and hashed the bytes. All succeeded on chain. Challenges 2, 3 and 4 have no saved transaction. The same team built and reran these, so an outside rerun is still needed.</p>{receipts}<p>{link(REPO + "research/quantum-olympics/replay/README.md", "Run it yourself")}. It needs no wallet.</p></section>
<section><h2>What signatures cost</h2><p>These programs do different amounts of work around the signature check, so this is not a ranking. The scheme names for devnet programs come from their builder.</p>{costs}<p>One transaction can use at most 1,400,000 compute units.</p></section>
<section><h2>What is proved</h2><p>A small Lean model covers an account that can change its signing key, with a waiting period and a recovery key.</p><ul><li>A retired key can never use the account again.</li><li>The active key can cancel a change before it lands.</li><li>No change lands before the full wait.</li><li>An approval made before a change is refused after it.</li></ul><p>Remove the retired-key check or the wait, and the model shows the attack that follows. It is a model with numbers for keys, not a proof about any program here. {link(REPO + "research/quantum-olympics/Rotation.lean", "Read the proof")}.</p></section>
<section><h2>Take part</h2><div class="grid"><article class="card"><h3>Rerun the receipts</h3><p>Someone outside the team getting the same result is the most useful next step.</p>{link("https://github.com/Solizardking/Crust/issues/453", "Join the research issue")}</article><article class="card"><h3>Review the proof</h3><p>Tell us what the key-rotation model misses.</p>{link(REPO + "docs/research-fellowship.md", "Read the draft fellowship")}</article><article class="card"><h3>Related work</h3><p>The key registry, the test-network multisig, and every checked result.</p><p>{link("https://github.com/Solizardking/pqai", "PqAI")} · {link("https://bunkr.lean.trading", "Bunkr")} · {link("/evidence.html", "Evidence")} · {link("/mcp-portal.html", "Crust MCP")}</p></article></div></section>
<footer>Test networks only · Unaudited · No claim that Solana, or anything here, is safe from quantum computers. {link("https://github.com/Solizardking/Crust", "Source and license")}</footer></main></body></html>
"""


if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        if PAGE.read_text(encoding="utf-8") != page():
            raise SystemExit("site/quantum.html is stale. Run python3 scripts/quantum_page.py")
        print("site/quantum.html is current")
    else:
        PAGE.write_text(page(), encoding="utf-8")
