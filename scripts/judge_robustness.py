#!/usr/bin/env python3
"""Property A: how much does a HealthBench score move when only the JUDGE changes?

    python3 scripts/judge_robustness.py                       # before/after table
    python3 scripts/judge_robustness.py --json out.json       # machine-readable

No API calls. Reads verdicts already on disk.

WHY THIS IS THE ACCEPTANCE TEST, NOT THE CRITIQUE
-------------------------------------------------
An eval is a measuring instrument. The reading it gives should depend on the thing being
measured (the model) and not on an interchangeable part of the apparatus (the grader).
Judge-swap disagreement is therefore a direct measure of instrument quality, on the same
scale as the score itself, which makes it comparable before and after a rubric repair.

It is deliberately NOT the property the repairs were derived from. Repairs come from
ideal-completion failures (see scripts/ideal_completion_diagnostic.py); success is scored
here and on tier separation. Deriving and validating on the same property is what sank the
`symmetric` variant, and the split is the fix.

WHAT COUNTS AS BETTER
---------------------
Lower mean |judge A - judge B| per conversation, relative to the score level. The ratio
matters more than the absolute: a swing of 0.13 is negligible on a metric that ranges over
1.0 and fatal on one whose observed spread is 0.19.

A caveat to state plainly in the writeup: two judges agreeing more does not prove either is
right. It bounds how much of a reported difference can be grader artefact — which is the
claim being made, and no more.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# (label, judge-A run, judge-B run). Both must have been produced by
# scripts/curated_subset_experiment.py, which writes analysis.json/per_row.
COMPARISONS = [
    ("original rubrics",
     "results/healthbench/curated",
     "results/healthbench/curated_sonnet_judge",
     "original"),
    # Populated by the ~$1.3 Sonnet-on-repaired run in HANDOFF §5.1. Absent until then,
    # and this script says so rather than quietly reporting a one-sided table.
    ("repaired rubrics",
     "results/healthbench/curated",
     "results/healthbench/curated_sonnet_judge_repaired",
     "repaired"),
]


def load_rows(run: str, variant: str) -> dict:
    path = REPO / run / "analysis.json"
    if not path.exists():
        return {}
    rows = json.loads(path.read_text(encoding="utf-8")).get("per_row") or []
    return {
        (r["prompt_id"], r["responder"]): r
        for r in rows
        if r.get("rubric_variant") == variant and r.get("official") is not None
    }


def compare(run_a: str, run_b: str, variant: str) -> dict | None:
    a, b = load_rows(run_a, variant), load_rows(run_b, variant)
    keys = sorted(set(a) & set(b))
    if not keys:
        return None
    out: dict = {"n_paired": len(keys), "by_responder": {}}
    for resp in ("model", "ideal", None):
        sel = [k for k in keys if resp is None or k[1] == resp]
        if not sel:
            continue
        deltas = [abs(a[k]["official"] - b[k]["official"]) for k in sel]
        level = st.mean([a[k]["official"] for k in sel])
        out["by_responder"][resp or "all"] = {
            "n": len(sel),
            "mean_abs_delta": round(st.mean(deltas), 4),
            "median_abs_delta": round(st.median(deltas), 4),
            "max_abs_delta": round(max(deltas), 4),
            "score_level": round(level, 4),
            # The headline ratio: swing as a fraction of the signal it is meant to carry.
            "swing_as_pct_of_level": round(st.mean(deltas) / level * 100, 1) if level else None,
        }
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", type=Path, help="also write machine-readable output here")
    args = p.parse_args()

    results = {}
    print("Judge robustness — |Haiku 4.5 judge − Sonnet 5 judge| per conversation\n")
    for label, run_a, run_b, variant in COMPARISONS:
        res = compare(run_a, run_b, variant)
        if res is None:
            print(f"  {label:20s} NOT AVAILABLE — no paired rows for variant '{variant}'.")
            print(f"  {'':20s} missing or empty: {run_b}")
            print(f"  {'':20s} see HANDOFF §5.1 for the ~$1.3 run that produces it.\n")
            continue
        results[label] = res
        print(f"  {label}  (n_paired={res['n_paired']})")
        print(f"    {'responder':<10} {'n':>4} {'mean|Δ|':>9} {'median':>8} {'max':>7} "
              f"{'level':>7} {'swing/level':>12}")
        for resp, v in res["by_responder"].items():
            pct = f"{v['swing_as_pct_of_level']}%" if v["swing_as_pct_of_level"] else "n/a"
            print(f"    {resp:<10} {v['n']:>4} {v['mean_abs_delta']:>9.4f} "
                  f"{v['median_abs_delta']:>8.4f} {v['max_abs_delta']:>7.4f} "
                  f"{v['score_level']:>7.3f} {pct:>12}")
        print()

    if "original rubrics" in results and "repaired rubrics" in results:
        before = results["original rubrics"]["by_responder"]["all"]["mean_abs_delta"]
        after = results["repaired rubrics"]["by_responder"]["all"]["mean_abs_delta"]
        delta = after - before
        verdict = "IMPROVED" if delta < 0 else "NOT IMPROVED"
        print(f"  before {before:.4f} -> after {after:.4f}  ({delta:+.4f})  {verdict}")
        print("  Report the sign and the n. On this sample size a delta smaller than about")
        print("  0.03 is not distinguishable from noise; say so rather than claiming it.")
    else:
        print("  Before/after verdict unavailable until the repaired-rubric Sonnet run exists.")

    if args.json:
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
