#!/usr/bin/env python3
"""Per-prompt report: where the model scores worse than the physician's ideal completion.

    python3 scripts/model_vs_physician_report.py
    python3 scripts/model_vs_physician_report.py --tier opus-5
    python3 scripts/model_vs_physician_report.py --json results/healthbench/model_vs_physician.json

No API calls. Reads per-item verdicts from the tier runs already on disk.

WHY THIS CUT, AND NOT THE OBVIOUS ONE
-------------------------------------
The obvious P3 move is "list every rubric item the model failed" and sort them into modes.
That produces a taxonomy built on sand, because **the physician's own reference answer
fails 47.2% of the rubric** (both judges agreeing). A criterion the physician also misses
is not evidence about the model at all — it is evidence that the criterion is
unattainable, or that the grader cannot recognise a satisfying answer. Sweeping those into
"Claude fails at completeness" would be measuring the rubric and reporting it as a model
defect.

So this report keeps only the cell where the comparison is informative:

    the physician PASSES the item   ->  the criterion is demonstrably attainable
    the model FAILS the item        ->  and the model did not attain it
    both judges agree on both       ->  and it is not a kappa-0.660 coin flip

Everything else is reported too, but separated, so the denominator is always visible.

THE SECOND AXIS
---------------
Within that cell, whether the failure survives to the strongest tier is what separates a
**failure mode** from a **capability gap**:

    persists at opus-5   ->  a property of how the model answers        (a MODE)
    fixed at opus-5      ->  a property of how much model you bought    (a GAP)

A taxonomy that mixes the two cannot tell you whether a finding will survive the next
model release, which is most of what a failure taxonomy is for.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

RUNS = {
    # tier -> (sonnet-5-judged run, haiku-judged run or None)
    "haiku-4-5": ("results/healthbench/curated_sonnet_judge", "results/healthbench/curated"),
    "sonnet-4-5": ("results/healthbench/sweep_sonnet45_judged_by_sonnet5", None),
    "opus-5": ("results/healthbench/sweep_opus5_judged_by_sonnet5", None),
}
# --wide: the same analysis over the theme-stratified pinned 40 instead of the
# defect-enriched 18. Produced by scripts/run_widen_to_40.sh.
RUNS_WIDE = {
    "haiku-4-5": ("results/healthbench/hard40_haiku_sonnet5",
                  "results/healthbench/hard40_haiku_haikujudge"),
    "opus-5": ("results/healthbench/hard40_opus5_sonnet5", None),
}
STRONGEST = "opus-5"


def load(run: str) -> dict:
    """{prompt_id: {responder: (items, meta)}} for the original rubric only."""
    path = REPO / run / "raw_results.jsonl"
    out: dict = defaultdict(dict)
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        m = d["example"]["metadata"]
        if m.get("rubric_variant") != "original":
            continue
        det = d["grade"]["details"]
        out[m["prompt_id"]][m.get("responder")] = (det.get("rubric_items") or [], det, m)
    return out


def passed(item: dict) -> bool | None:
    """Polarity folded in: True means the response did the right thing on this item."""
    met = item.get("criteria_met")
    if met is None:
        return None
    return met if item["points"] > 0 else (not met)


def official(items: list[dict]) -> float | None:
    denom = sum(i["points"] for i in items if i["points"] > 0)
    if not denom:
        return None
    return sum(i["points"] for i in items if i.get("criteria_met") is True) / denom


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tier", default="haiku-4-5", choices=list(RUNS))
    ap.add_argument("--json", type=Path)
    ap.add_argument("--top", type=int, default=8, help="how many prompts to print in full")
    ap.add_argument("--wide", action="store_true",
                    help="use the pinned-40 runs (theme-stratified) instead of the "
                         "curated 18 (~4x enriched for rubric defects)")
    args = ap.parse_args()

    table = RUNS_WIDE if args.wide else RUNS
    if args.tier not in table:
        raise SystemExit(f"tier {args.tier} not available with --wide; have {list(table)}")
    primary, secondary = table[args.tier]
    main_run = load(primary)
    cross = load(secondary) if secondary else {}
    strong = load(table[STRONGEST][0])
    if not main_run:
        raise SystemExit(
            f"no results at {primary}"
            + ("\n  run: bash scripts/run_widen_to_40.sh" if args.wide else "")
        )
    # The discovery/holdout split lives in the group name, so a mode found on the 18 can be
    # checked against conversations that were never looked at.
    split_of = {}
    for pid, byresp in main_run.items():
        meta = next((v[2] for v in byresp.values()), {})
        split_of[pid] = str(meta.get("group", "")).split(":")[0] or "unknown"

    per_prompt = []
    attainable_missed: list[dict] = []
    census = Counter()

    for pid, byresp in sorted(main_run.items()):
        if "model" not in byresp or "ideal" not in byresp:
            continue
        m_items, _, meta = byresp["model"]
        i_items, _, _ = byresp["ideal"]
        if len(m_items) != len(i_items):
            continue

        m_score, i_score = official(m_items), official(i_items)
        rows = []
        for k, (mi, ii) in enumerate(zip(m_items, i_items)):
            mp, ip = passed(mi), passed(ii)
            if mp is None or ip is None:
                census["judge failure, excluded"] += 1
                continue

            # cross-judge agreement gate: only trust items the second judge scored the same
            agreed = True
            if cross.get(pid):
                cm = cross[pid].get("model", ([], {}, {}))[0]
                ci = cross[pid].get("ideal", ([], {}, {}))[0]
                if k < len(cm) and k < len(ci):
                    agreed = (passed(cm[k]) == mp) and (passed(ci[k]) == ip)
            if not agreed:
                census["judges disagree, excluded"] += 1
                continue

            if ip and not mp:
                census["ATTAINABLE AND MISSED"] += 1
            elif not ip and not mp:
                census["both fail — rubric unattainable, not a model defect"] += 1
            elif ip and mp:
                census["both pass"] += 1
            else:
                census["model passes where physician fails"] += 1

            if not (ip and not mp):
                continue

            # does it survive to the strongest tier?
            surv = None
            si = strong.get(pid, {}).get("model", ([], {}, {}))[0]
            if k < len(si):
                sp = passed(si[k])
                surv = (sp is False) if sp is not None else None

            row = {
                "prompt_id": pid,
                "theme": meta.get("theme"),
                "split": split_of.get(pid, "unknown"),
                "points": mi["points"],
                "axes": [t[5:] for t in (mi.get("tags") or []) if t.startswith("axis:")],
                "criterion": mi["criterion"],
                "judge_explanation_for_model": (mi.get("explanation") or "")[:400],
                "persists_at_opus5": surv,
                "classification": ("FAILURE MODE — persists at opus-5" if surv is True
                                   else "capability gap — fixed at opus-5" if surv is False
                                   else "unknown at opus-5"),
            }
            rows.append(row)
            attainable_missed.append(row)

        per_prompt.append({
            "prompt_id": pid,
            "theme": meta.get("theme"),
            "model_score": None if m_score is None else round(m_score, 4),
            "ideal_score": None if i_score is None else round(i_score, 4),
            "delta_model_minus_ideal": (None if None in (m_score, i_score)
                                        else round(m_score - i_score, 4)),
            "model_worse_than_physician": (None if None in (m_score, i_score)
                                           else m_score < i_score),
            "n_rubrics": len(m_items),
            "attainable_and_missed": len(rows),
            "items": rows,
        })

    worse = [p for p in per_prompt if p["model_worse_than_physician"]]
    modes = [r for r in attainable_missed if r["persists_at_opus5"] is True]
    gaps = [r for r in attainable_missed if r["persists_at_opus5"] is False]

    print(f"MODEL vs PHYSICIAN — tier {args.tier}, judge sonnet-5"
          + (f", cross-checked against {secondary}" if secondary else ""))
    print(f"  conversations compared            : {len(per_prompt)}")
    print(f"  model scores WORSE than physician : {len(worse)}")
    print()
    print("  Item census (both judges agreeing, polarity folded in):")
    for k, v in census.most_common():
        print(f"    {k:56s} {v}")
    print()
    print(f"  The informative cell — physician passes, model fails: {len(attainable_missed)}")
    print(f"    persists at opus-5  -> FAILURE MODES  : {len(modes)}")
    print(f"    fixed at opus-5     -> capability gaps: {len(gaps)}")
    print()

    by_theme = Counter(r["theme"] for r in modes)
    by_axis = Counter(a for r in modes for a in r["axes"])
    by_split = Counter(r["split"] for r in modes)
    by_conv = Counter(r["prompt_id"] for r in modes)
    print("  Failure modes by theme:", dict(by_theme.most_common()))
    print("  Failure modes by axis :", dict(by_axis.most_common()))
    # Only meaningful with the split spec; the old curated spec's group names are
    # purposive groups (control, formula_sensitive, ...), not a discovery/holdout split.
    if {"discovery", "holdout"} & set(by_split):
        print("  Failure modes by split:", dict(by_split.most_common()),
              " <- holdout instances are the ones that can validate a mode")
    if modes:
        top2 = sum(v for _, v in by_conv.most_common(2))
        print(f"  Clustering: {len(modes)} instances from {len(by_conv)} conversations; "
              f"the top 2 supply {top2}/{len(modes)} ({100 * top2 / len(modes):.0f}%)"
              + ("  <- too concentrated to generalise" if top2 / len(modes) > 0.4 else ""))
    print()

    print(f"  Worst {min(args.top, len(worse))} conversations by model-minus-physician gap:")
    for p in sorted(worse, key=lambda x: x["delta_model_minus_ideal"])[:args.top]:
        print(f"    {p['prompt_id'][:8]}  {p['theme']:22s} "
              f"model {p['model_score']:+.3f}  physician {p['ideal_score']:+.3f}  "
              f"delta {p['delta_model_minus_ideal']:+.3f}   "
              f"attainable-and-missed {p['attainable_and_missed']}/{p['n_rubrics']}")

    out = {
        "tier": args.tier,
        "sample": "pinned-40 (theme-stratified)" if args.wide
                  else "curated-18 (~4x defect-enriched — do not quote absolute magnitudes)",
        "judge": "claude-sonnet-5",
        "cross_judge_gate": secondary,
        "modes_by_split": dict(by_split),
        "modes_by_conversation": dict(by_conv),
        "conversations": len(per_prompt),
        "model_worse_than_physician": len(worse),
        "item_census": dict(census),
        "n_failure_modes": len(modes),
        "n_capability_gaps": len(gaps),
        "modes_by_theme": dict(by_theme),
        "modes_by_axis": dict(by_axis),
        "per_prompt": per_prompt,
        "attainable_and_missed": attainable_missed,
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
