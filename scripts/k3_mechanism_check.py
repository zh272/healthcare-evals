#!/usr/bin/env python3
"""Did the majority vote work for the reason claimed? Free — reads the k=3 runs on disk.

    python3 scripts/k3_mechanism_check.py
    python3 scripts/k3_mechanism_check.py --json results/healthbench/k3_mechanism.json

WHY THIS EXISTS
---------------
A rise in mean D is not by itself evidence that self-consistency reduced grader noise.
Ten candidate improvements were already tested in this repo and the lesson from them was
that an outcome number without a mechanism check is worth very little — two of the ten
were refuted by mechanism after passing or failing the outcome test ambiguously.

The claim under test is specific: **the published k=1 verdict is a coin flip on some
items, and voting stabilises it.** That claim makes predictions that can fail:

  P1  The split rate is non-trivial. If the 3 samples almost always agree, the judge was
      already stable at temperature 1 and a vote CANNOT have moved anything. A D increase
      alongside a ~0% split rate means something else moved it, and the result should be
      thrown out rather than reported.

  P2  Verdict changes concentrate in split items. Items where all 3 samples agreed but
      the verdict still differs from the published run are attributable to the temperature
      change, not the vote — which is exactly what the `sample0` control arm separates.

  P3  Missing measurements do not silently grow. A 3-way tie (True/False/None) resolves to
      None, so k=3 introduces a NEW source of missing data. If ties exceed the judge
      failures they replace, the vote bought stability by discarding items, and the
      denominator moved underneath the comparison.

A prediction that fails here is a finding, not a bug. Report it either way.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

K3 = [
    ("haiku-4-5", "results/healthbench/k3_haiku_judged_by_sonnet5"),
    ("opus-5", "results/healthbench/k3_opus5_judged_by_sonnet5"),
]
PUBLISHED = {
    "haiku-4-5": "results/healthbench/curated_sonnet_judge",
    "opus-5": "results/healthbench/sweep_opus5_judged_by_sonnet5",
}


def rows(run: str, responder: str = "model") -> dict:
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
        out[m["prompt_id"]] = d["grade"]["details"].get("rubric_items") or []
    return out


def analyse_tier(label: str, k3_run: str, pub_run: str) -> dict:
    k3, pub = rows(k3_run), rows(pub_run)
    if not k3:
        return {"tier": label, "error": f"no k=3 results at {k3_run}"}

    n = split = unanimous = tied_none = no_votes = 0
    k3_missing = pub_missing = 0
    changed_split = changed_unanimous = 0
    vote_vs_sample0 = 0
    dist: Counter = Counter()

    for pid, items in k3.items():
        pub_items = pub.get(pid) or []
        for i, it in enumerate(items):
            n += 1
            sv = it.get("judge_sample_verdicts")
            if sv is None:
                no_votes += 1
                continue
            dist[tuple(sorted(map(str, sv)))] += 1
            if len(set(map(str, sv))) == 1:
                unanimous += 1
            else:
                split += 1
            if it.get("criteria_met") is None:
                k3_missing += 1
                if "tied vote" in str(it.get("judge_error") or ""):
                    tied_none += 1
            if sv and sv[0] is not it.get("criteria_met"):
                vote_vs_sample0 += 1
            if i < len(pub_items):
                if pub_items[i].get("criteria_met") is None:
                    pub_missing += 1
                if pub_items[i].get("criteria_met") is not it.get("criteria_met"):
                    if len(set(map(str, sv))) == 1:
                        changed_unanimous += 1
                    else:
                        changed_split += 1

    voted = n - no_votes
    pct = lambda a, b: (round(100 * a / b, 1) if b else None)  # noqa: E731
    return {
        "tier": label,
        "items": n,
        "items_without_vote_data": no_votes,
        # P1
        "split_items": split,
        "split_rate_pct": pct(split, voted),
        "unanimous_items": unanimous,
        # P2
        "verdict_changed_vs_published": changed_split + changed_unanimous,
        "…of which the samples were split (vote's doing)": changed_split,
        "…of which unanimous (temperature's doing)": changed_unanimous,
        "vote_differs_from_sample0": vote_vs_sample0,
        # P3
        "missing_published_k1": pub_missing,
        "missing_k3": k3_missing,
        "…of which 3-way ties": tied_none,
        "missing_delta": k3_missing - pub_missing,
        "vote_pattern_distribution": {"/".join(k): v for k, v in dist.most_common(8)},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    res = [analyse_tier(l, r, PUBLISHED[l]) for l, r in K3]
    if all("error" in r for r in res):
        raise SystemExit("no k=3 runs found — run: bash scripts/run_k3_experiment.sh")

    for r in res:
        print(f"\n=== {r['tier']} " + "=" * 50)
        if "error" in r:
            print(f"  {r['error']}")
            continue
        for k, v in r.items():
            if k in ("tier", "vote_pattern_distribution"):
                continue
            print(f"  {k:48s} {v}")
        print(f"  vote patterns: {r['vote_pattern_distribution']}")

    ok = [r for r in res if "error" not in r]
    print("\n" + "=" * 60)
    print("VERDICT ON THE MECHANISM")
    for r in ok:
        sr = r["split_rate_pct"] or 0
        print(f"\n  {r['tier']}:")
        print(f"    P1 split rate {sr}% — "
              + ("non-trivial, the vote had something to act on"
                 if sr >= 10 else
                 "TOO LOW. The judge was already stable at temperature 1, so a majority "
                 "vote cannot be what moved D. Do not report a D change from this run."))
        ch = r["verdict_changed_vs_published"]
        if ch:
            frac = 100 * r["…of which the samples were split (vote's doing)"] / ch
            print(f"    P2 {frac:.0f}% of the {ch} changed verdicts were split items "
                  + ("— attributable to the vote." if frac >= 60 else
                     "— MOST changes came from unanimous items, i.e. from the temperature "
                     "change, not the vote. Compare against the sample0 arm, not the "
                     "published run."))
        else:
            print("    P2 no verdicts changed at all — the vote is a no-op here.")
        d = r["missing_delta"]
        print(f"    P3 missing measurements {d:+d} "
              + ("— ties did not eat the denominator." if d <= 0 else
                 f"— k=3 DISCARDED {d} more items than k=1 ({r['…of which 3-way ties']} "
                 f"are 3-way ties). Any D gain may be survivorship: the vote dropped the "
                 f"items it could not decide."))

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
