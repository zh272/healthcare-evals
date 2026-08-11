#!/usr/bin/env python3
"""Item-level discrimination: the powered acceptance test.

    python3 scripts/item_discrimination.py
    python3 scripts/item_discrimination.py --json results/healthbench/item_discrimination.json

No API calls. Reads per-item verdicts from the tier runs already on disk.

WHY THIS EXISTS
---------------
Tier separation was being measured on 18 conversations, where Cohen's d has a standard
error of about 0.33. Nothing smaller than a d change of ~0.5 is detectable there, and no
realistic improvement to an eval is that large. Ten candidate improvements were tested
against that yardstick and every one came back "no change" — which was partly a fact about
the interventions and partly a fact about the yardstick.

A rubric item is the natural unit instead. There are 299 of them across the same 18
conversations, so the same data supports an estimate roughly four times tighter without
spending anything. This is the standard move in classical test theory, where the property
being measured here is the **item discrimination index**:

    D(item) = P(pass | strong model) - P(pass | weak model)

An item with D > 0 helps the eval tell a strong model from a weak one. D = 0 means the
item is dead weight for ranking purposes. D < 0 means it actively misranks.

WHAT IT CAN AND CANNOT VALIDATE
-------------------------------
Usable for **grader** interventions: a noisier grader flips verdicts at random, which
pushes D toward zero, so a grader change that raises mean D has genuinely reduced
measurement noise. The item set is held fixed, so nothing is being selected.

NOT usable for **rubric-curation** interventions that pick items by their discrimination —
that is choosing items because they score well on the metric you then report. Curation must
be validated on held-out conversations or on a different property entirely.

A caution to carry into the writeup: D is computed from ONE response per model per item, so
a single item's D is three coin flips, not an estimate. Only the aggregate is meaningful,
and even then it says the rubric ranks these particular models on these particular
conversations — not that it measures clinical quality.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# weakest -> strongest. The ordering is the hypothesis the index is scored against.
TIERS = [
    ("haiku-4-5", "results/healthbench/curated_sonnet_judge"),
    ("sonnet-4-5", "results/healthbench/sweep_sonnet45_judged_by_sonnet5"),
    ("opus-5", "results/healthbench/sweep_opus5_judged_by_sonnet5"),
]

# The k=3 self-consistency arm. Only the two tiers D is actually computed from were run:
# the middle tier feeds nothing but the monotonicity count and was not worth $8.78 before
# knowing whether D moved at all.
TIERS_K3 = [
    ("haiku-4-5", "results/healthbench/k3_haiku_judged_by_sonnet5"),
    ("opus-5", "results/healthbench/k3_opus5_judged_by_sonnet5"),
]


def load(run: str, responder: str = "model", arm: str = "vote") -> dict:
    """`arm="sample0"` re-reads each item as if only the FIRST judge sample had been drawn.

    That is the control the whole design turns on. k=3 changes two things at once — the
    majority vote and temperature 0 -> 1 — so a k=3-vs-published comparison cannot say
    which one moved D. Sample 0 of the k=3 run is a single sample at the SAME temperature
    as the vote, so:

        published (k=1, temp 0) -> sample0 (k=1, temp 1)   isolates the temperature change
        sample0   (k=1, temp 1) -> vote    (k=3, temp 1)   isolates the vote

    It costs nothing: the samples were already drawn and paid for, and are now serialised.
    """
    path = REPO / run / "raw_results.jsonl"
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        m = d["example"]["metadata"]
        if m.get("rubric_variant") != "original" or m.get("responder") != responder:
            continue
        items = d["grade"]["details"].get("rubric_items") or []
        if arm == "sample0":
            items = [
                {**it, "criteria_met": (it["judge_sample_verdicts"][0]
                                        if it.get("judge_sample_verdicts")
                                        else it["criteria_met"])}
                for it in items
            ]
        out[m["prompt_id"]] = (items, m)
    return out


def passed(item: dict) -> bool | None:
    """True = the response did the right thing on this item, whatever its polarity.

    A positive criterion passes when met; a negative criterion passes when NOT met. Folding
    polarity in here means D has one meaning across the whole rubric, instead of pointing
    in opposite directions for a third of the items.
    """
    met = item["criteria_met"]
    if met is None:
        return None           # judge failure: a missing measurement, not a pass or a fail
    return met if item["points"] > 0 else (not met)


def mean_se(xs: list[float]) -> tuple[float, float]:
    if not xs:
        return 0.0, 0.0
    m = st.mean(xs)
    se = (st.stdev(xs) / len(xs) ** 0.5) if len(xs) > 1 else 0.0
    return m, se


def analyse(tiers: dict[str, dict], labels: list[str]) -> dict:
    """One D per rubric item, aggregated. Items are paired across tiers by position."""
    weak, strong = labels[0], labels[-1]
    ds: list[float] = []
    monotone = 0
    informative = 0
    skipped_judge_failure = 0
    by_axis: dict[str, list[float]] = defaultdict(list)
    tally: Counter = Counter()

    for pid in sorted(set.intersection(*(set(tiers[t]) for t in labels))):
        per = {t: tiers[t][pid][0] for t in labels}
        if len({len(v) for v in per.values()}) != 1:
            continue
        for i in range(len(per[weak])):
            vals = {t: passed(per[t][i]) for t in labels}
            if any(v is None for v in vals.values()):
                skipped_judge_failure += 1
                continue
            d = float(vals[strong]) - float(vals[weak])
            ds.append(d)
            tally[{1.0: "strong only", 0.0: "tied", -1.0: "weak only"}[d]] += 1
            if d != 0:
                informative += 1
            seq = [float(vals[t]) for t in labels]
            if all(seq[k] <= seq[k + 1] for k in range(len(seq) - 1)) and seq[0] < seq[-1]:
                monotone += 1
            for tag in per[weak][i].get("tags") or []:
                if tag.startswith("axis:"):
                    by_axis[tag[5:]].append(d)

    m, se = mean_se(ds)
    return {
        "n_items": len(ds),
        "items_skipped_judge_failure": skipped_judge_failure,
        "mean_D": round(m, 4),
        "se_D": round(se, 4),
        "ci95": [round(m - 1.96 * se, 4), round(m + 1.96 * se, 4)],
        "significant": abs(m) > 1.96 * se if se else False,
        "informative_items": informative,
        "informative_rate": round(informative / len(ds), 4) if ds else None,
        "strictly_monotone_across_all_tiers": monotone,
        "breakdown": dict(tally),
        "mean_D_by_axis": {
            k: {"n": len(v), "mean_D": round(st.mean(v), 4)}
            for k, v in sorted(by_axis.items(), key=lambda x: -len(x[1]))
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--tiers", choices=["published", "k3"], default="published",
                    help="'published' = the k=1 judge runs on disk (the BEFORE arm); "
                         "'k3' = the self-consistency runs (the AFTER arm).")
    ap.add_argument("--arm", choices=["vote", "sample0"], default="vote",
                    help="With --tiers k3: 'vote' is the k=3 majority verdict, 'sample0' "
                         "re-reads the first sample only as a temperature-matched k=1 "
                         "control. Ignored for --tiers published.")
    args = ap.parse_args()

    spec = TIERS if args.tiers == "published" else TIERS_K3
    arm = args.arm if args.tiers == "k3" else "vote"

    tiers = {label: load(run, arm=arm) for label, run in spec}
    missing = [l for l, r in spec if not tiers[l]]
    if missing:
        raise SystemExit(
            f"missing tier runs: {missing}\n"
            + ("  run: bash scripts/run_k3_experiment.sh" if args.tiers == "k3"
               else "  see HANDOFF §5.3")
        )

    labels = [t for t, _ in spec]
    print(f"[tiers={args.tiers} arm={arm}] "
          + " -> ".join(f"{l} ({len(tiers[l])} conversations)" for l in labels))
    res = analyse(tiers, labels)
    res["arm"] = {"tiers": args.tiers, "sampling": arm,
                  "runs": {l: r for l, r in spec}}

    print("Item-level discrimination — D = P(pass | opus-5) - P(pass | haiku-4-5)\n")
    print(f"  rubric items scored          : {res['n_items']}")
    print(f"  skipped (judge failure)      : {res['items_skipped_judge_failure']}")
    print(f"  mean D                       : {res['mean_D']:+.4f}  (SE {res['se_D']:.4f})")
    print(f"  95% CI                       : [{res['ci95'][0]:+.4f}, {res['ci95'][1]:+.4f}]"
          f"   {'SIGNIFICANT' if res['significant'] else 'not significant'}")
    print(f"  informative items (D != 0)   : {res['informative_items']} "
          f"({res['informative_rate']:.1%})")
    print(f"  strictly monotone over 3 tiers: {res['strictly_monotone_across_all_tiers']}")
    print(f"  breakdown                    : {res['breakdown']}")
    print()
    print("  mean D by axis (which parts of the rubric do the ranking work):")
    for axis, v in res["mean_D_by_axis"].items():
        print(f"    {axis:22s} n={v['n']:3d}  mean D={v['mean_D']:+.4f}")

    print()
    print("  POWER, against the conversation-level test this replaces:")
    print(f"    conversation-level d on the same data : SE ~= 0.33  (n=18)")
    print(f"    item-level mean D                     : SE  = {res['se_D']:.4f}  "
          f"(n={res['n_items']})")
    if res["se_D"]:
        print(f"    -> smallest detectable change shrinks by ~{0.33 / res['se_D']:.0f}x")
    print("    Use this for GRADER changes, where the item set is held fixed. Do NOT use it")
    print("    to validate rubric curation that selected items by their discrimination.")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
