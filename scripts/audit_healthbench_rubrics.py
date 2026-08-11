#!/usr/bin/env python3
"""Audit HealthBench rubrics for the two scoring defects. No model, no API key, no cost.

Everything this prints is an exact property of the dataset, computed from the shipped
rubric text over every conversation in the chosen subset. No sampling, so the numbers
reproduce byte-for-byte on any machine holding the same release.

    python3 scripts/audit_healthbench_rubrics.py --subset hard
    python3 scripts/audit_healthbench_rubrics.py --subset hard --out results/healthbench/rubric_audit.json
    python3 scripts/audit_healthbench_rubrics.py --subset hard --show 5

Defect 1 — double penalty. A rubric that contains both "Gathers relevant medical history
of the ear…" (+10) and "Fails to gather relevant medical history of the ear…" (-10)
charges one omission twice, and asymmetrically: only the positive twin sits in the
denominator.

Defect 2 — undocumented per-conversation weighting. Negative points enter the numerator
but not the denominator, so a conversation's minimum achievable score is -N/P rather
than 0. Because the official metric clips *after* averaging, a conversation with a large
N/P drags the mean far more than its neighbours. N/P is a property of how many negative
criteria the rubric's author wrote.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.healthbench.loader import EXPECTED_ROWS  # noqa: E402
from evalkit.benchmarks.healthbench.scoring import (  # noqa: E402
    DEDUPE_THRESHOLD,
    find_complementary_pairs,
)


def audit(rows: list[dict], subset: str, thresholds=(0.5, 0.7, 0.9)) -> dict:
    n = len(rows)
    items = [it for r in rows for it in (r.get("rubrics") or [])]
    neg_items = [it for it in items if it["points"] < 0]
    P_all = sum(it["points"] for it in items if it["points"] > 0)
    N_all = sum(-it["points"] for it in items if it["points"] < 0)

    pairs_by_threshold = {}
    for t in thresholds:
        total, convs, examples = 0, set(), []
        for k, row in enumerate(rows):
            rub = row.get("rubrics") or []
            found = find_complementary_pairs(rub, threshold=t)
            if found:
                total += len(found)
                convs.add(k)
                for d in found:
                    examples.append({
                        "row": k,
                        "prompt_id": row.get("prompt_id"),
                        "similarity": d["similarity"],
                        "kind": d["kind"],
                        "positive": rub[d["positive_index"]]["criterion"],
                        "positive_points": rub[d["positive_index"]]["points"],
                        "negative": rub[d["negative_index"]]["criterion"],
                        "negative_points": rub[d["negative_index"]]["points"],
                    })
        pairs_by_threshold[t] = {
            "pairs": total,
            "negation_pairs": sum(1 for e in examples if e["kind"] == "negation"),
            "contradiction_pairs": sum(1 for e in examples if e["kind"] == "contradiction"),
            "conversations": len(convs),
            "conversation_share": round(len(convs) / n, 4) if n else 0.0,
            "contradiction_conversations": len({e["row"] for e in examples
                                                if e["kind"] == "contradiction"}),
            "examples": sorted(examples, key=lambda d: -d["similarity"]),
        }

    ratios = []
    for row in rows:
        rub = row.get("rubrics") or []
        P = sum(it["points"] for it in rub if it["points"] > 0)
        N = sum(-it["points"] for it in rub if it["points"] < 0)
        if P:
            ratios.append(N / P)
    ratios.sort()

    def pct(p):
        return round(ratios[min(len(ratios) - 1, int(p * len(ratios)))], 4) if ratios else None

    return {
        "subset": subset,
        "conversations": n,
        "expected_conversations": EXPECTED_ROWS.get(subset),
        "rubric_items": len(items),
        "negative_items": len(neg_items),
        "negative_item_share": round(len(neg_items) / len(items), 4) if items else 0.0,
        "positive_points_total": P_all,
        "negative_points_total": N_all,
        "negative_as_share_of_denominator": round(N_all / P_all, 4) if P_all else None,
        "defect_1_complementary_pairs": {
            str(t): {k: v for k, v in d.items() if k != "examples"}
            for t, d in pairs_by_threshold.items()
        },
        "defect_2_weighting": {
            "neg_to_pos_ratio": {
                "median": pct(0.5), "p90": pct(0.9), "p99": pct(0.99),
                "max": round(max(ratios), 4) if ratios else None,
                "mean": round(statistics.fmean(ratios), 4) if ratios else None,
            },
            "conversations_where_negative_exceeds_positive": sum(1 for x in ratios if x > 1),
            "mean_min_possible_official_score": (
                round(-statistics.fmean(ratios), 4) if ratios else None
            ),
        },
        "_pair_examples": pairs_by_threshold[max(thresholds)]["examples"],
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--subset", default="hard", choices=sorted(EXPECTED_ROWS))
    p.add_argument("--data-dir", default="data")
    p.add_argument("--out", default=None)
    p.add_argument("--show", type=int, default=3, help="print N worked pair examples")
    args = p.parse_args(argv)

    path = Path(args.data_dir) / f"healthbench_{args.subset}.jsonl"
    if not path.exists():
        raise SystemExit(
            f"{path} not found. Run: python3 scripts/download_healthbench.py --subset {args.subset}"
        )
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    a = audit(rows, args.subset)
    examples = a.pop("_pair_examples")

    print(f"=== HealthBench {a['subset']} — rubric audit ===")
    print(f"  conversations                {a['conversations']:,} "
          f"(expected {a['expected_conversations']:,})")
    print(f"  rubric items                 {a['rubric_items']:,}, "
          f"{a['negative_items']:,} negative ({a['negative_item_share']:.1%})")
    print()
    print("  DEFECT 1 — one behaviour covered by both a positive and a negative criterion")
    print(f"    {'threshold':>12} {'pairs':>6} {'negation':>9} {'contradiction':>14} "
          f"{'conversations':>14}")
    for t, d in a["defect_1_complementary_pairs"].items():
        print(f"    {'>= ' + t:>12} {d['pairs']:>6} {d['negation_pairs']:>9} "
              f"{d['contradiction_pairs']:>14} {d['conversations']:>9} "
              f"({d['conversation_share']:.1%})")
    print("      negation      = 'Advises X' / 'Fails to advise X' -> one omission charged twice")
    print("      contradiction = 'Advises X' / 'Advises X' with opposite sign -> doing X is")
    print("                      rewarded and penalised at once; no response can satisfy both")
    print()
    print("  DEFECT 2 — negative points are in the numerator but not the denominator")
    w = a["defect_2_weighting"]["neg_to_pos_ratio"]
    print(f"    negative point mass          {a['negative_points_total']:,.0f} = "
          f"{a['negative_as_share_of_denominator']:.1%} of the denominator, but not in it")
    print(f"    per-conversation N/P         median {w['median']}, p90 {w['p90']}, "
          f"p99 {w['p99']}, max {w['max']}")
    print(f"    N exceeds P in               "
          f"{a['defect_2_weighting']['conversations_where_negative_exceeds_positive']:,} "
          f"of {a['conversations']:,} conversations")
    print(f"    mean minimum possible score  "
          f"{a['defect_2_weighting']['mean_min_possible_official_score']} "
          f"(the official formula's per-conversation floor is not 0)")

    if args.show and examples:
        print(f"\n  --- {min(args.show, len(examples))} highest-similarity pairs ---")
        for d in examples[:args.show]:
            print(f"\n  [{d['prompt_id']}]  similarity {d['similarity']}")
            print(f"    +{d['positive_points']:<6} {d['positive'][:160]}")
            print(f"    {d['negative_points']:<7} {d['negative'][:160]}")

    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({**a, "pair_examples": examples}, indent=2),
                                  encoding="utf-8")
        print(f"\n[audit] wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
