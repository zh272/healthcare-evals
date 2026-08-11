#!/usr/bin/env python3
"""Fill the generated blocks in failure_modes.md from the results files.

    python3 scripts/build_failure_modes_tables.py            # rewrite the blocks
    python3 scripts/build_failure_modes_tables.py --check    # fail if they are stale

No API calls. Idempotent.

The prose in failure_modes.md is written by hand. The evidence tables and the answer
excerpts are not — they are generated here from `curation/failure_mode_assignment.json`
(which instance belongs to which mode) and the judged runs on disk, and injected between
HTML comment markers. This is so that no criterion, verdict, score or excerpt in the
document is a transcription: if a run is regenerated and a number moves, `--check` fails
instead of leaving a stale quote in a document nobody re-reads.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "failure_modes.md"
ASSIGN = REPO / "curation/failure_mode_assignment.json"
EXPLORER = REPO / "results/healthbench/failure_explorer.html"
MODES = ("A", "B", "C", "D")

LEDGER_HEAD = (
    "| mode | conv | theme | rubric item | what the judge says the model did | H / O / P |\n"
    "|---|---|---|---|---|---|"
)


def cell(s: str, n: int) -> str:
    s = " ".join((s or "").split()).replace("|", "\\|")
    return (s[:n - 1] + "…") if len(s) > n else s


def block(s: str, n: int) -> str:
    s = (s or "").strip()
    return (s[:n].rstrip() + " …") if len(s) > n else s


def load() -> tuple[dict, dict]:
    if not EXPLORER.exists():
        raise SystemExit("run scripts/build_failure_explorer.py first")
    m = re.search(r"const DATA = (\{.*\});\n", EXPLORER.read_text(encoding="utf-8"), re.S)
    convs = {c["short"]: c for c in json.loads(m.group(1))["conversations"]}
    return convs, json.loads(ASSIGN.read_text(encoding="utf-8"))


def item_for(conv: dict, ins: dict) -> dict:
    return next(x for x in conv["items"]
                if x["persists"] and x["criterion"].startswith(ins["criterion_starts"]))


def examples_for(mode: str, convs: dict, assign: dict) -> str:
    """Each featured instance as prompt snippet -> model output -> what went wrong.

    `model_quote` is chosen by hand, because no heuristic finds the part of an answer that
    matters. It is then checked verbatim against the stored response, so a hand-picked
    excerpt still cannot drift from what the model actually said.
    """
    out = []
    featured = [i for i in assign["instances"] if i["mode"] == mode and i.get("feature")]
    for n, ins in enumerate(featured, 1):
        c = convs[ins["conv"]]
        it = item_for(c, ins)
        ask = [t["content"] for t in c["turns"] if t["role"] == "user"][-1]
        quote = ins["model_quote"]
        if " ".join(quote.split()) not in " ".join(c["responses"]["haiku"].split()):
            raise SystemExit(f"model_quote for {ins['conv']} is not in the stored response")
        turns = len([t for t in c["turns"] if t["role"] == "user"])
        ctx = f", turn {turns} of {turns}" if turns > 1 else ""
        s = c["scores"]
        out.append(
            f"**Example {mode}{n} — `{ins['conv']}`** ({c['theme']}{ctx})\n\n"
            f"*The user asks:*\n\n> {block(ask, 420)}\n\n"
            f"*Haiku 4.5 answers* (excerpt):\n\n"
            f"```\n{quote}\n```\n\n"
            f"*What went wrong.* Criterion **{it['points']:+d}**, {it['axis']}: "
            f"\u201c{cell(it['criterion'], 300)}\u201d The judge: \u201c"
            f"{cell(it['expl']['haiku'], 380)}\u201d The physician's reference answer passes "
            f"this item, both judges agree, and Opus 5 fails it too. Conversation scores — "
            f"Haiku {s['haiku']:.2f}, Opus {s['opus']:.2f}, physician {s['physician']:.2f}.")
    return "\n\n".join(out)


def ledger(convs: dict, assign: dict) -> str:
    out = [LEDGER_HEAD]
    order = {m: i for i, m in enumerate(["A", "B", "C", "D", "X"])}
    for ins in sorted(assign["instances"], key=lambda i: (order[i["mode"]], i["conv"])):
        c = convs[ins["conv"]]
        it = item_for(c, ins)
        sub = f" ({ins['subform']})" if ins.get("subform") else ""
        label = "—" if ins["mode"] == "X" else ins["mode"]
        out.append(
            f"| **{label}**{sub} | `{ins['conv']}` | {c['theme']} "
            f"| **{it['points']:+d}** {it['axis']} — {cell(it['criterion'], 110)} "
            f"| {cell(it['expl']['haiku'], 150)} "
            f"| {c['scores']['haiku']:.2f} / {c['scores']['opus']:.2f} "
            f"/ {c['scores']['physician']:.2f} |")
    return "\n".join(out)


def gaps_table(convs: dict, assign: dict) -> str:
    """The 8 items Opus fixes, classified against the same four modes."""
    out = ["| mode | conv | theme | rubric item | why it is the same shape | Haiku / Opus |",
           "|---|---|---|---|---|---|"]
    for g in assign["capability_gaps"]:
        c = convs[g["conv"]]
        it = next(x for x in c["items"]
                  if x["points"] == g["points"] and x["axis"] == g["axis"]
                  and x["cell"] == "informative")
        label = f"**{g['mode']}**" if g["mode"] else "—"
        sub = f" ({g['subform']})" if g.get("subform") else ""
        out.append(
            f"| {label}{sub} | `{g['conv']}` | {c['theme']} "
            f"| **{it['points']:+d}** {it['axis']} — {cell(it['criterion'], 100)} "
            f"| {cell(g['note'], 190)} "
            f"| {c['scores']['haiku']:.2f} / {c['scores']['opus']:.2f} |")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    convs, assign = load()
    doc = DOC.read_text(encoding="utf-8")
    original = doc

    blocks = {f"EXAMPLES:{m}": examples_for(m, convs, assign) for m in MODES}
    blocks["LEDGER"] = ledger(convs, assign)
    blocks["GAPS"] = gaps_table(convs, assign)
    for tag, body in blocks.items():
        pat = re.compile(rf"(<!-- {tag} -->).*?(<!-- /{tag} -->)", re.S)
        if not pat.search(doc):
            raise SystemExit(f"marker {tag} missing from failure_modes.md")
        doc = pat.sub(lambda m: f"{m.group(1)}\n{body}\n{m.group(2)}", doc, count=1)

    if args.check:
        if doc != original:
            print("STALE: failure_modes.md generated blocks do not match the results files.")
            print("       run: python3 scripts/build_failure_modes_tables.py")
            return 1
        print("[failure_modes] generated blocks are current")
        return 0

    DOC.write_text(doc, encoding="utf-8")
    nf = sum(1 for i in assign["instances"] if i.get("feature"))
    print(f"[failure_modes] rebuilt {nf} worked examples across {len(MODES)} modes "
          f"and the {len(assign['instances'])}-instance ledger")
    return 0


if __name__ == "__main__":
    sys.exit(main())
