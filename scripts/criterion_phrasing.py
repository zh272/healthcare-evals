#!/usr/bin/env python3
"""Which criterion-writing habits predict judge disagreement.

    python3 scripts/criterion_phrasing.py       # free, no API key
    -> results/healthbench/criterion_phrasing.json

This is the evidence behind the drafting rules in `vendor_brief.md` §2.1. A rule handed to a
vendor should be one we can show matters, not one that sounds sensible.

**Ambiguous** here means an item where the two judges (Sonnet 5 and Haiku 4.5) disagree on
the model's verdict or on the physician's — the 136-item "judges disagree" cell of the
census in `failure_modes.md` §7. That is a proxy: a criterion two capable judges read
differently is one that admits more than one good-faith reading. It is the same quantity
`claude_run_eval_improvement.md` §2.5 shows is 73% systematic rather than sampling noise,
which is what makes it worth writing rules against.

Three habits are tested, and only one of them survives. Reporting the two that do not is the
point: "keep criteria short" and "do not write long enumerated lists" are the advice everyone
gives, and neither is supported here.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EXPLORER = REPO / "results/healthbench/failure_explorer.html"
OUT = REPO / "results/healthbench/criterion_phrasing.json"

# "Fails to mention X" scores the ABSENCE of X, so the judge must decide what counts as
# absent — a harder call than deciding whether something is present.
NEGATIVE_PHRASING = re.compile(
    r"^\s*(fails?\s+to|does\s+not|do\s+not|omits|misses|neglects)\b", re.I)

LONG_CRITERION_CHARS = 200
ENUMERATED_SEMICOLONS = 2

HABITS = {
    "negative_phrasing": (
        'starts with "Fails to" / "Does not" / "Omits"',
        lambda c: bool(NEGATIVE_PHRASING.match(c))),
    "enumerated_list": (
        f"contains at least {ENUMERATED_SEMICOLONS} semicolons",
        lambda c: c.count(";") >= ENUMERATED_SEMICOLONS),
    "long_criterion": (
        f"longer than {LONG_CRITERION_CHARS} characters",
        lambda c: len(c) > LONG_CRITERION_CHARS),
}


def two_proportion_z(k1: int, n1: int, k2: int, n2: int) -> float:
    p1, p2 = k1 / n1, k2 / n2
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return (p1 - p2) / se if se else float("nan")


def main() -> int:
    if not EXPLORER.exists():
        raise SystemExit("run scripts/build_failure_explorer.py first")
    m = re.search(r"const DATA = (\{.*\});\n", EXPLORER.read_text(encoding="utf-8"), re.S)
    convs = json.loads(m.group(1))["conversations"]

    ambiguous: list[str] = []
    agreed: list[str] = []
    for c in convs:
        for it in c["items"]:
            if it["cell"] is None:
                continue
            (ambiguous if it["cell"] == "judges disagree" else agreed).append(it["criterion"])

    results = {}
    for key, (desc, test) in HABITS.items():
        ka = sum(1 for c in ambiguous if test(c))
        kc = sum(1 for c in agreed if test(c))
        pa, pc = 100 * ka / len(ambiguous), 100 * kc / len(agreed)
        results[key] = {
            "description": desc,
            "ambiguous_n": ka, "ambiguous_total": len(ambiguous),
            "ambiguous_pct": round(pa, 1),
            "agreed_n": kc, "agreed_total": len(agreed),
            "agreed_pct": round(pc, 1),
            "ratio": round(pa / pc, 2) if pc else None,
            "z": round(two_proportion_z(ka, len(ambiguous), kc, len(agreed)), 2),
        }

    payload = {
        "sample": "pinned-40, 565 scorable rubric items",
        "ambiguous_definition": "the two judges disagree on the model's verdict or the "
                                "physician's — the 136-item cell of the census",
        "n_ambiguous": len(ambiguous), "n_agreed": len(agreed),
        "habits": results,
    }
    OUT.write_text(json.dumps(payload, indent=1), encoding="utf-8")

    print(f"{len(ambiguous)} ambiguous items, {len(agreed)} agreed\n")
    print(f"{'habit':46} {'ambiguous':>16} {'agreed':>16} {'ratio':>7} {'z':>6}")
    for key, r in results.items():
        print(f"{r['description']:46} {r['ambiguous_n']:>5}/{r['ambiguous_total']} "
              f"={r['ambiguous_pct']:>5.1f}% {r['agreed_n']:>5}/{r['agreed_total']} "
              f"={r['agreed_pct']:>5.1f}% {r['ratio']:>7} {r['z']:>6}")
    print("\nOnly negative phrasing survives. Long criteria are if anything *less* likely to")
    print("be ambiguous, and enumerated lists are too rare here (1 vs 2 items) to test.")
    print(f"\n[criterion_phrasing] wrote {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
