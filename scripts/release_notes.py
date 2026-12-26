"""Write an action release's notes: the text in release/action-<tag>.md, with the bounty results from the ledger.

    python3 scripts/release_notes.py v.3.0 [--out notes.md]

Run it on the commit you will tag, so that the bounty lists are current. It publishes nothing.
"""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
MARK = "<!-- bounties -->"


def cell(text):
    return " ".join(str(text).split()).replace("|", "\\|").replace("<", "&lt;")


def bounties(ledger):
    """What was accepted and by whom, then what anyone can still take."""
    groups = {status: [s for s in ledger["slots"] if s["status"] in names]
              for status, names in {"done": ("accepted", "paid"), "active": ("active",), "open": ("open",)}.items()}

    def item(slot):
        url = slot.get("issue_url") or f"https://github.com/{ledger['repo']}/issues/{slot['issue']}"
        return f"[{cell(slot['slot_id'])}]({url}): {cell(slot['title'])}"

    people = {}
    for slot in groups["done"]:
        people.setdefault(slot["contributor"], []).append(slot)
    out = [f"{len(groups['done'])} bounty results from {len(people)} contributors were accepted. Thank you.", "",
           "| Contributor | Accepted work |", "| --- | --- |"]
    for name, slots in sorted(people.items(), key=lambda p: (-len(p[1]), p[0].lower())):
        out.append(f"| [@{name}](https://github.com/{name}) | {'<br>'.join(map(item, slots))} |")
    out += ["", f"{len(groups['active'])} more are in progress."]
    if groups["open"]:
        out += ["", f"**{len(groups['open'])} are open.** Read the issue, then ask for the slot there:", ""]
        out += [f"- {item(s)} ({cell(s['reward_label'])})" for s in groups["open"]]
    return "\n".join([*out, "", f"Terms and payout status are on the [live board]({ledger['site']}). "
                      "Accepted means the stated scope was checked. It is not an audit."])


def notes(tag):
    if not re.fullmatch(r"v\.\d+\.\d+", tag):
        raise SystemExit("the tag must look like v.3.0")
    text = (ROOT / f"release/action-{tag}.md").read_text(encoding="utf-8")
    if text.count(MARK) != 1:
        raise SystemExit(f"the notes need one {MARK} line")
    ledger = json.loads((ROOT / "bounties/ledger.json").read_text(encoding="utf-8"))
    return text.replace(MARK, bounties(ledger))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tag")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    text = notes(args.tag)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
