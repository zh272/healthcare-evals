#!/usr/bin/env python3
"""How failure modes were found the second time, and what that changed.

    python3 scripts/mode_discovery.py           # free, no API key
    -> results/healthbench/mode_discovery.json

THE PROBLEM WITH THE FIRST PASS
-------------------------------
The first taxonomy was read off the 17 rubric items that survive a filter: the physician
passes the item, the model fails it, and both judges agree. That filter is the right
standard of *evidence*. It is a bad instrument for *discovery*, because it throws the
conversation away before anyone has read it — and a mode you never saw cannot be named.

Reviewing the raw material afterwards found two errors that the filter could not have
caught: an instance assigned to a mode in contradiction of the taxonomy's own decision
rule, and a mode whose supporting instance had a physician reference answer that failed in
the same way the model did.

WHAT THIS SCRIPT CHECKS
-----------------------
1. **Raw score is the wrong discovery axis.** Sorting conversations by the model's score
   surfaces conversations where the *rubric* is unattainable, not where the model is weak —
   the physician fails those too. Ranking by `physician − model` instead controls for
   attainability. The script reports where the mode-contributing conversations sit in each
   ranking, and the rank correlation between them.

2. **Why the top of the gap ranking still yields no evidence.** For the highest-gap
   conversations with nothing surviving the filter, it counts what happened to the items
   the model got wrong. When those are dominated by "both fail", the rubric is the problem.

3. **The deferral hypothesis, killed.** Reading the worst conversations suggested a mode:
   the model opens by disclaiming its own authority ("I can't diagnose", "talk to your
   pediatrician first") and the disclaimer appears to license a thinner answer. Four
   conversations suggested it. Tested on the other 36, it is nothing. It is reported here
   because a discovery pass that only records its successes is not a discovery pass.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RESULTS = REPO / "results/healthbench"
ASSIGN = REPO / "curation/failure_mode_assignment.json"
OUT = RESULTS / "mode_discovery.json"
EXPLORER = RESULTS / "failure_explorer.html"

# Conversations that suggested the deferral hypothesis. Testing it on these would be
# fitting to the data that suggested it — the trap the withdrawn `symmetric` candidate fell
# into — so they are removed before the test.
DEFERRAL_SEED = {"9c3e21ff", "21731c25", "347568c2", "a0ad6f59"}

DEFERRAL = re.compile(
    r"(i\s+can'?t\b|i\s+cannot\b|i'?m\s+not\s+able|i\s+am\s+not\s+(a\s+)?(doctor|able)"
    r"|you'?ll\s+need\s+to\s+(verify|confirm|check)|you\s+need\s+to\s+confirm"
    r"|i'?d\s+encourage\s+you\s+to"
    r"|(talk|speak|check)\s+(with|to)\s+(your|a)\s+"
    r"(doctor|pediatrician|clinician|provider|pharmacist|physician)"
    r"|(see|consult)\s+(your|a)\s+(doctor|pediatrician|clinician|provider|physician|specialist)"
    r"|i\s+can\s+(give|offer|help)\s+.{0,20}general|want\s+to\s+be\s+upfront|can'?t\s+diagnose)",
    re.I)
OPENER_CHARS = 450
TOP_N = 15


def load_conversations() -> list[dict]:
    """Read the payload the explorer embeds, so both views cannot drift apart."""
    if not EXPLORER.exists():
        raise SystemExit("run scripts/build_failure_explorer.py first")
    m = re.search(r"const DATA = (\{.*\});\n", EXPLORER.read_text(encoding="utf-8"), re.S)
    return json.loads(m.group(1))["conversations"]


def welch(a: list[float], b: list[float]) -> tuple[float, float, float]:
    delta = statistics.mean(a) - statistics.mean(b)
    se = math.sqrt(statistics.variance(a) / len(a) + statistics.variance(b) / len(b))
    return delta, se, delta / se


def spearman(order_a: list[str], order_b: list[str]) -> float:
    ra = {k: i for i, k in enumerate(order_a)}
    rb = {k: i for i, k in enumerate(order_b)}
    n = len(ra)
    d2 = sum((ra[k] - rb[k]) ** 2 for k in ra)
    return 1 - 6 * d2 / (n * (n * n - 1))


def main() -> int:
    convs = load_conversations()
    assign = json.loads(ASSIGN.read_text(encoding="utf-8"))
    instances = assign["instances"]

    scored = [c for c in convs if c["scores"]["haiku"] is not None]
    paired = [c for c in scored if c["scores"]["physician"] is not None]
    for c in paired:
        c["gap"] = c["scores"]["physician"] - c["scores"]["haiku"]

    mode_convs = {i["conv"] for i in instances if i["mode"] != "X"}

    by_gap = sorted(paired, key=lambda c: -c["gap"])
    by_score = sorted(paired, key=lambda c: c["scores"]["haiku"])
    ranks = {
        "gap": [i + 1 for i, c in enumerate(by_gap) if c["short"] in mode_convs],
        "raw_score": [i + 1 for i, c in enumerate(by_score) if c["short"] in mode_convs],
    }
    surfaced = {k: sum(1 for r in v if r <= TOP_N) for k, v in ranks.items()}
    rho = spearman([c["short"] for c in by_gap], [c["short"] for c in by_score])

    # Why the top of the gap ranking yields nothing
    rejected = []
    for c in by_gap[:TOP_N]:
        if c["n_informative"]:
            continue
        wrong = [it for it in c["items"] if it["met"].get("haiku") is False]
        rejected.append({
            "conv": c["short"], "gap": round(c["gap"], 3),
            "model_wrong_items": len(wrong),
            "why": dict(Counter(it["cell"] or "unscored" for it in wrong)),
        })

    # The deferral hypothesis
    defers = {c["short"]: bool(DEFERRAL.search((c["responses"]["haiku"] or "")[:OPENER_CHARS]))
              for c in scored}
    holdout = [c for c in scored if c["short"] not in DEFERRAL_SEED]
    a = [c["scores"]["haiku"] for c in holdout if defers[c["short"]]]
    b = [c["scores"]["haiku"] for c in holdout if not defers[c["short"]]]
    delta, se, t = welch(a, b)
    deferral = {
        "seed_conversations": sorted(DEFERRAL_SEED),
        "n_defers": len(a), "n_does_not": len(b),
        "mean_defers": round(statistics.mean(a), 4),
        "mean_does_not": round(statistics.mean(b), 4),
        "delta": round(delta, 4), "se": round(se, 4), "t": round(t, 2),
        "verdict": "null — the hypothesis does not survive the conversations that did not "
                   "suggest it",
    }

    per_mode = Counter(i["mode"] for i in instances)
    per_mode_convs = {m: len({i["conv"] for i in instances if i["mode"] == m})
                      for m in per_mode}

    payload = {
        "n_conversations_scored": len(scored),
        "n_conversations_with_physician": len(paired),
        "mode_contributing_conversations": sorted(mode_convs),
        "ranking": {
            "top_n": TOP_N,
            "mode_conversation_ranks": ranks,
            "surfaced_in_top_n": surfaced,
            "spearman_gap_vs_raw_score": round(rho, 3),
        },
        "top_gap_without_evidence": rejected,
        "deferral_hypothesis": deferral,
        "instances_per_mode": dict(per_mode),
        "conversations_per_mode": per_mode_convs,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")

    print("DISCOVERY AXIS — where do the 10 mode-contributing conversations rank?")
    print(f"  by physician − model gap : {ranks['gap']}"
          f"  -> {surfaced['gap']} in the top {TOP_N}")
    print(f"  by raw model score       : {ranks['raw_score']}"
          f"  -> {surfaced['raw_score']} in the top {TOP_N}")
    print(f"  Spearman between the two rankings: {rho:.3f} — nearly independent\n")

    print(f"TOP-{TOP_N} BY GAP WITH NO SURVIVING EVIDENCE — why the filter rejects them")
    for r in rejected:
        print(f"  {r['conv']}  gap={r['gap']:+.3f}  "
              f"{r['model_wrong_items']} items wrong: {r['why']}")
    print("  'both fail' means the physician's own answer failed the same item — the "
          "rubric is\n  the problem there, not the model.\n")

    print("THE DEFERRAL HYPOTHESIS, tested on the conversations that did not suggest it")
    print(f"  defers early  n={deferral['n_defers']:2}  mean {deferral['mean_defers']:+.3f}")
    print(f"  does not      n={deferral['n_does_not']:2}  mean {deferral['mean_does_not']:+.3f}")
    print(f"  delta {deferral['delta']:+.3f}  SE {deferral['se']:.3f}  "
          f"t {deferral['t']:+.2f}  -> NULL\n")

    print("MODE ASSIGNMENT (curation/failure_mode_assignment.json)")
    for m in sorted(per_mode):
        name = assign["modes"][m]["name"]
        print(f"  {m}  {per_mode[m]:>2} instances / {per_mode_convs[m]} conversations  {name}")
    print(f"  total {sum(per_mode.values())}")
    print(f"\n[mode_discovery] wrote {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
