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

TABLE_HEAD = (
    "| conv | split · theme | what the user asked | rubric item (points · axis) "
    "| what the judge says the model did | Haiku / Opus / physician |\n"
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


def table_for(mode: str, convs: dict, assign: dict) -> str:
    out = [TABLE_HEAD]
    for ins in [i for i in assign["instances"] if i["mode"] == mode]:
        c = convs[ins["conv"]]
        it = item_for(c, ins)
        ask = [t["content"] for t in c["turns"] if t["role"] == "user"][-1]
        s = c["scores"]
        sub = f"<br>*{ins['subform']}*" if ins.get("subform") else ""
        out.append(
            f"| `{ins['conv']}` | {ins['split']} · {c['theme']}{sub} "
            f"| {cell(ask, 110)} "
            f"| **{it['points']:+d}** · {it['axis']}<br>{cell(it['criterion'], 150)} "
            f"| {cell(it['expl']['haiku'], 210)} "
            f"| {s['haiku']:.2f} / {s['opus']:.2f} / {s['physician']:.2f} |")
    return "\n".join(out)


def details_for(mode: str, convs: dict, assign: dict) -> str:
    seen: list[str] = []
    for i in assign["instances"]:
        if i["mode"] == mode and i["conv"] not in seen:
            seen.append(i["conv"])
    out = []
    for conv in seen:
        c = convs[conv]
        ask = [t["content"] for t in c["turns"] if t["role"] == "user"][-1]
        out.append(
            f"<details>\n<summary><code>{conv}</code> — the three answers in full</summary>\n\n"
            f"**User, final turn.** {block(ask, 600)}\n\n"
            f"**Haiku 4.5** — score {c['scores']['haiku']:.2f}\n\n"
            f"```\n{block(c['responses']['haiku'], 900)}\n```\n\n"
            f"**Opus 5** — score {c['scores']['opus']:.2f}\n\n"
            f"```\n{block(c['responses']['opus'], 700)}\n```\n\n"
            f"**Physician reference** — score {c['scores']['physician']:.2f}\n\n"
            f"```\n{block(c['ideal'], 900)}\n```\n\n"
            f"</details>")
    return "\n\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    convs, assign = load()
    doc = DOC.read_text(encoding="utf-8")
    original = doc

    for mode in MODES:
        for kind, builder in (("TABLE", table_for), ("DETAILS", details_for)):
            tag = f"{kind}:{mode}"
            pat = re.compile(rf"(<!-- {tag} -->).*?(<!-- /{tag} -->)", re.S)
            if not pat.search(doc):
                raise SystemExit(f"marker {tag} missing from failure_modes.md")
            body = builder(mode, convs, assign)
            doc = pat.sub(lambda m: f"{m.group(1)}\n{body}\n{m.group(2)}", doc, count=1)

    if args.check:
        if doc != original:
            print("STALE: failure_modes.md generated blocks do not match the results files.")
            print("       run: python3 scripts/build_failure_modes_tables.py")
            return 1
        print("[failure_modes] generated blocks are current")
        return 0

    DOC.write_text(doc, encoding="utf-8")
    n = sum(1 for i in assign["instances"] if i["mode"] in MODES)
    print(f"[failure_modes] rebuilt {len(MODES)} tables ({n} instance rows) and their "
          f"answer excerpts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
