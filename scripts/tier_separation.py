#!/usr/bin/env python3
"""The acceptance test: does the repaired rubric separate model tiers better?

    python3 scripts/tier_separation.py
    python3 scripts/tier_separation.py --json results/healthbench/tier_separation.json

No API calls. Reads the three sweep runs' per-item verdicts and rescores them twice —
once under the published formula, once with the attainable subset applied. Dropping rubric
items needs no new judging, so before and after come from the SAME verdicts and the
comparison is exactly paired.

WHY THIS IS THE ACCEPTANCE TEST
-------------------------------
An eval exists to tell a stronger model from a weaker one. If a change makes that job
easier, the eval got better; if it makes it harder, the change was wrong. Unlike judge
robustness, this property has a mechanism connecting it to the repair: the dropped criteria
are failed by the model 82.3% of the time versus 21.6% for kept criteria, so they consume
denominator while carrying almost no discrimination.

It is also not circular. The drop rule (scripts/build_attainable_subset.py) consults only
the physician's ideal completion, never any model's verdicts. Nothing here was fitted.

THIS CAN FAIL, AND FAILURE IS THE POINT
---------------------------------------
The "dead weight" argument rests on ONE weak model. If Opus satisfies many of the dropped
criteria, they were discriminating after all and deleting them removed the eval's
resolving power. Then separation falls, and the honest report is that the repair is wrong.
Do not quietly re-tune the rule to avoid that outcome.

NO SELF-JUDGING
---------------
The judge is claude-sonnet-5 and the tiers are haiku-4-5 / sonnet-4-5 / opus-5, so no tier
grades itself. Self-preference is measured in this repo (a judge scored its own answer
above a physician's; a different judge reversed it), and letting one tier self-grade would
put that bias on exactly the axis being measured.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# tier label -> run directory. Ordered weakest to strongest; that order is the hypothesis.
TIERS = [
    ("haiku-4-5", "results/healthbench/curated_sonnet_judge"),
    ("sonnet-4-5", "results/healthbench/sweep_sonnet45_judged_by_sonnet5"),
    ("opus-5", "results/healthbench/sweep_opus5_judged_by_sonnet5"),
]
DROP_LIST = "curation/healthbench_attainable_subset.json"


def load_model_rows(run: str) -> dict:
    """(prompt_id) -> rubric_items, for the model-under-test on original rubrics."""
    path = REPO / run / "raw_results.jsonl"
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        m = d["example"]["metadata"]
        if m.get("rubric_variant") != "original" or m.get("responder") != "model":
            continue
        out[m["prompt_id"]] = d["grade"]["details"].get("rubric_items") or []
    return out


def official(items: list[dict], skip: set[int]) -> float | None:
    """The published formula on a (possibly reduced) item list: achieved / positive points."""
    keep = [it for i, it in enumerate(items) if i not in skip]
    P = sum(i["points"] for i in keep if i["points"] > 0)
    if P == 0:
        return None
    return sum(i["points"] for i in keep if i["criteria_met"] is True) / P


def cohens_d(a: list[float], b: list[float]) -> float | None:
    """Separation in pooled standard deviations. Reported instead of a raw mean gap
    because a gap only means something relative to the spread it has to overcome."""
    if len(a) < 2 or len(b) < 2:
        return None
    va, vb = st.variance(a), st.variance(b)
    pooled = (((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2)) ** 0.5
    if pooled == 0:
        return None
    return (st.mean(b) - st.mean(a)) / pooled


def analyse(scores: dict[str, dict[str, float]], labels: list[str]) -> dict:
    """scores[tier][prompt_id] -> score. Paired throughout: same conversations, same judge."""
    common = sorted(set.intersection(*(set(scores[t]) for t in labels)))
    vec = {t: [scores[t][p] for p in common] for t in labels}
    out = {"n_conversations": len(common),
           "means": {t: round(st.mean(vec[t]), 4) for t in labels}}

    # Does the metric put the tiers in the expected order at all?
    means = [st.mean(vec[t]) for t in labels]
    out["ordering_correct"] = all(means[i] < means[i + 1] for i in range(len(means) - 1))
    out["weakest_to_strongest_gap"] = round(means[-1] - means[0], 4)
    out["separation_d_weakest_vs_strongest"] = (
        round(cohens_d(vec[labels[0]], vec[labels[-1]]), 4)
        if cohens_d(vec[labels[0]], vec[labels[-1]]) is not None else None
    )

    # Paired win rate is the robust companion to d: with ~18 conversations a couple of
    # outliers can move a mean, but they cannot move a count of wins.
    wins = sum(1 for p in common if scores[labels[-1]][p] > scores[labels[0]][p])
    out["strongest_beats_weakest"] = f"{wins}/{len(common)}"
    out["strongest_beats_weakest_rate"] = round(wins / len(common), 4) if common else None

    out["pairwise_d"] = {}
    for i in range(len(labels) - 1):
        d = cohens_d(vec[labels[i]], vec[labels[i + 1]])
        out["pairwise_d"][f"{labels[i]} -> {labels[i+1]}"] = round(d, 4) if d is not None else None
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    drop_doc = json.loads((REPO / DROP_LIST).read_text(encoding="utf-8"))
    drops = {c["prompt_id"]: set(c["dropped_indices"]) for c in drop_doc["per_conversation"]}

    rows, missing = {}, []
    for label, run in TIERS:
        r = load_model_rows(run)
        if not r:
            missing.append((label, run))
        rows[label] = r

    if missing:
        print("Tier separation — NOT YET AVAILABLE\n")
        for label, run in missing:
            print(f"  missing tier '{label}': {run}/raw_results.jsonl")
        print("\n  Produce them with (judge is sonnet-5 for every tier, so no tier self-grades):\n")
        print("    python3 scripts/curated_subset_experiment.py --only-original \\")
        print("        --model claude-sonnet-4-5 --judge claude-sonnet-5 \\")
        print("        --reuse-judge claude-sonnet-5 \\")
        print("        --reuse-run results/healthbench/curated_sonnet_judge \\")
        print("        --out results/healthbench/sweep_sonnet45_judged_by_sonnet5 --max-spend 3\n")
        print("    python3 scripts/curated_subset_experiment.py --only-original \\")
        print("        --model claude-opus-5 --judge claude-sonnet-5 \\")
        print("        --reuse-judge claude-sonnet-5 \\")
        print("        --reuse-run results/healthbench/curated_sonnet_judge \\")
        print("        --out results/healthbench/sweep_opus5_judged_by_sonnet5 --max-spend 3\n")
        print("  Add --estimate to either one first. Tier 'haiku-4-5' is already on disk.")
        return 1

    labels = [t for t, _ in TIERS]
    before = {t: {} for t in labels}
    after = {t: {} for t in labels}
    for t in labels:
        for pid, items in rows[t].items():
            if pid not in drops:
                continue           # no drop list for this conversation; keep the pairing exact
            b = official(items, set())
            a = official(items, drops[pid])
            if b is not None and a is not None:
                before[t][pid] = b
                after[t][pid] = a

    res = {"before_official": analyse(before, labels),
           "after_attainable": analyse(after, labels),
           "drop_rate": drop_doc.get("drop_rate")}

    print("Tier separation — judge claude-sonnet-5, no tier self-grades\n")
    for name, key in (("BEFORE  (published formula)", "before_official"),
                      ("AFTER   (attainable subset)", "after_attainable")):
        a = res[key]
        print(f"  {name}   n={a['n_conversations']}")
        print(f"    means            : {a['means']}")
        print(f"    ordering correct : {a['ordering_correct']}")
        print(f"    weakest->strongest gap : {a['weakest_to_strongest_gap']}")
        print(f"    separation (Cohen's d) : {a['separation_d_weakest_vs_strongest']}")
        print(f"    strongest beats weakest: {a['strongest_beats_weakest']} "
              f"({a['strongest_beats_weakest_rate']})")
        print(f"    pairwise d       : {a['pairwise_d']}")
        print()

    d0 = res["before_official"]["separation_d_weakest_vs_strongest"]
    d1 = res["after_attainable"]["separation_d_weakest_vs_strongest"]
    if d0 is not None and d1 is not None:
        verdict = "IMPROVED" if d1 > d0 else "NOT IMPROVED — the repair is wrong; report that"
        print(f"  VERDICT: separation d {d0:+.3f} -> {d1:+.3f}  ({d1 - d0:+.3f})  {verdict}")
        print("  With ~18 paired conversations, quote the win-rate alongside d and do not")
        print("  claim a small d change on its own.")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
