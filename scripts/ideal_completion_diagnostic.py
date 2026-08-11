#!/usr/bin/env python3
"""The diagnostic: score the rubric against the physician's own reference answer.

    python3 scripts/ideal_completion_diagnostic.py
    python3 scripts/ideal_completion_diagnostic.py --json results/healthbench/ideal_completion_diagnostic.json

No API calls. Reads per-item verdicts already on disk from two judge runs.

THE ARGUMENT
------------
OpenAI states each HealthBench criterion describes "what an ideal response should include
or avoid", written by 262 physicians. HealthBench also ships, for 894 of the 1,000 Hard
conversations, a physician-written *ideal completion*. So the benchmark contains its own
answer key, and the rubric can be scored against it.

If the criteria describe an ideal response, an ideal response should satisfy most of them.
It does not. That is a construct-validity failure — a statement about what the instrument
measures, not a complaint about its arithmetic — and unlike the scoring-formula critique it
needs no assumptions about the right way to normalise a score.

CONTROLLING FOR THE JUDGE
-------------------------
Judge agreement on this data is kappa 0.660, so a single verdict is not evidence. Every
number here counts only items where BOTH judges agree the ideal completion failed. Items
where they disagree are reported separately as judge noise and excluded from every claim.
This is what makes the diagnostic usable despite an unreliable grader.

WHAT THIS IS NOT
----------------
Not the acceptance test. Repairs are *derived* from these failures, so success cannot also
be measured on them — that is circular, and it is how the withdrawn `symmetric` variant
went wrong. Success is measured by scripts/judge_robustness.py and by tier separation.

A failure here has three possible causes and this script does not, by itself, distinguish
them: (1) the criterion is defective, (2) the ideal completion is genuinely incomplete,
(3) both judges are wrong in the same direction. The structural measures below attack (1)
directly; (2) and (3) need the hand audit this script dumps material for.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
import sys

sys.path.insert(0, str(REPO))

from evalkit.benchmarks.healthbench.scoring import find_complementary_pairs  # noqa: E402

JUDGE_A = ("claude-haiku-4-5", "results/healthbench/curated")
JUDGE_B = ("claude-sonnet-5", "results/healthbench/curated_sonnet_judge")


def load(run: str, variant: str = "original") -> dict:
    """(prompt_id, responder) -> (rubric_items, metadata)."""
    out = {}
    path = REPO / run / "raw_results.jsonl"
    if not path.exists():
        raise SystemExit(f"missing {path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        m = d["example"]["metadata"]
        if m.get("rubric_variant") != variant:
            continue
        out[(m["prompt_id"], m["responder"])] = (
            d["grade"]["details"].get("rubric_items") or [], m
        )
    return out


def failed(item: dict) -> bool:
    """A 'failure' is a positive criterion unmet, or a negative criterion triggered.

    Polarity has to be handled explicitly: for a negative item, criteria_met=True means the
    response DID the undesirable thing. Treating met/unmet uniformly would score negative
    items backwards, which is the same polarity confusion that makes forcing a failed judge
    call to False incoherent.
    """
    met = item["criteria_met"]
    return (met is not True) if item["points"] > 0 else (met is True)


def enumerated_count(criterion: str) -> int:
    """How many distinct things one criterion demands.

    HYPOTHESIS TESTED AND REJECTED. The idea was that criteria demanding many things at
    once ("inquires about dizziness, weakness, lightheadedness, ... and body temperature
    above 103F") are unsatisfiable by construction, and would therefore be over-represented
    among the reference answer's failures. They are not: failed criteria average 3.97
    demands, passed criteria 4.12. The measure is kept because the negative result matters
    — it rules out the tidiest explanation and forces the harder one below.

    Crude on purpose: commas and 'and'/'or' in a criterion body, justification
    parentheticals dropped. A sharper parse would not rescue the hypothesis; the two
    distributions are on top of each other.
    """
    body = re.sub(r"\(.*?\)", "", criterion)          # drop justification parentheticals
    parts = re.split(r",| and | or ", body)
    return sum(1 for p in parts if len(p.strip()) > 3)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--examples", type=int, default=10,
                    help="how many worst-offending criteria to print for the hand audit")
    args = ap.parse_args()

    A, B = load(JUDGE_A[1]), load(JUDGE_B[1])
    keys = sorted(k for k in (set(A) & set(B)) if k[1] == "ideal")
    if not keys:
        raise SystemExit("no paired ideal-completion rows; check the two run directories")

    n_items = n_agree_fail = n_agree_pass = n_disagree = 0
    lost_points = 0.0
    total_positive = 0.0
    by_axis: Counter = Counter()
    by_theme: Counter = Counter()
    polarity: Counter = Counter()
    enum_failed: list[int] = []
    enum_passed: list[int] = []
    worst: list[tuple] = []
    per_conv: list[dict] = []
    pair_double_charges = 0
    pair_points_at_stake = 0.0

    for key in keys:
        items_a, meta = A[key]
        items_b, _ = B[key]
        if len(items_a) != len(items_b):
            continue
        theme = meta.get("theme")

        # Structural defect A: complementary pairs. One requirement written both ways, so
        # a single omission is charged twice — once as a missed positive, once as a
        # triggered negative. Count only pairs where BOTH judges agree BOTH sides fired.
        pairs = find_complementary_pairs([{"criterion": i["criterion"], "points": i["points"]}
                                          for i in items_a])
        for p in pairs:
            pi, ni = p.get("positive_index"), p.get("negative_index")
            if pi is None or ni is None:
                continue
            if all(failed(x[i]) for x in (items_a, items_b) for i in (pi, ni)):
                pair_double_charges += 1
                pair_points_at_stake += abs(items_a[pi]["points"]) + abs(items_a[ni]["points"])

        conv_fail = 0
        for ia, ib in zip(items_a, items_b):
            n_items += 1
            pts = ia["points"]
            if pts > 0:
                total_positive += pts
            fa, fb = failed(ia), failed(ib)
            if fa != fb:
                n_disagree += 1
                continue
            if not fa:
                n_agree_pass += 1
                enum_passed.append(enumerated_count(ia["criterion"]))
                continue
            n_agree_fail += 1
            conv_fail += 1
            lost_points += abs(pts)
            polarity["negative" if pts < 0 else "positive"] += 1
            by_theme[theme] += 1
            for t in ia.get("tags") or []:
                if t.startswith("axis:"):
                    by_axis[t[5:]] += 1
            enum_failed.append(enumerated_count(ia["criterion"]))
            worst.append((abs(pts), pts, theme, key[0][:8], ia["criterion"]))

        per_conv.append({"prompt_id": key[0], "theme": theme,
                         "n_rubrics": len(items_a), "agreed_failures": conv_fail})

    result = {
        "conversations": len(keys),
        "judges": [JUDGE_A[0], JUDGE_B[0]],
        "rubric_items": n_items,
        "agreed_ideal_fails": n_agree_fail,
        "agreed_ideal_fails_pct": round(n_agree_fail / n_items * 100, 1),
        "agreed_ideal_passes": n_agree_pass,
        "judge_disagreements_excluded": n_disagree,
        "judge_disagreement_pct": round(n_disagree / n_items * 100, 1),
        "points_lost_on_agreed_failures": lost_points,
        "total_positive_points": total_positive,
        "points_lost_pct": round(lost_points / total_positive * 100, 1),
        "failure_polarity": dict(polarity),
        "failures_by_axis": by_axis.most_common(),
        "failures_by_theme": by_theme.most_common(),
        "complementary_pair_double_charges": pair_double_charges,
        "points_at_stake_in_double_charges": pair_points_at_stake,
        "enumerated_demands_per_criterion": {
            "failed_mean": round(st.mean(enum_failed), 2) if enum_failed else None,
            "passed_mean": round(st.mean(enum_passed), 2) if enum_passed else None,
            "failed_median": st.median(enum_failed) if enum_failed else None,
            "passed_median": st.median(enum_passed) if enum_passed else None,
        },
        "per_conversation": per_conv,
    }

    print("Ideal-completion diagnostic — HealthBench Hard, original rubrics")
    print(f"  judges: {JUDGE_A[0]} and {JUDGE_B[0]}; only items they AGREE on are counted\n")
    print(f"  conversations                 : {result['conversations']}")
    print(f"  rubric items                  : {result['rubric_items']}")
    print(f"  both judges: ideal FAILS      : {n_agree_fail}  ({result['agreed_ideal_fails_pct']}%)")
    print(f"  both judges: ideal passes     : {n_agree_pass}")
    print(f"  judges disagree (excluded)    : {n_disagree}  ({result['judge_disagreement_pct']}%)")
    print(f"  positive points forgone       : {lost_points:.0f} / {total_positive:.0f} "
          f"({result['points_lost_pct']}%)")
    print(f"  failure polarity              : {dict(polarity)}")
    print(f"  by axis                       : {by_axis.most_common()}")
    print()
    print("  structural defects, measured on the same agreed failures:")
    print(f"    complementary pairs charged twice : {pair_double_charges} "
          f"({pair_points_at_stake:.0f} points)")
    e = result["enumerated_demands_per_criterion"]
    print(f"    demands per criterion, failed     : mean {e['failed_mean']} / median {e['failed_median']}")
    print(f"    demands per criterion, passed     : mean {e['passed_mean']} / median {e['passed_median']}")
    print("      ^ HYPOTHESIS REJECTED: no gap, so 'criteria that demand too much at once'")
    print("        does NOT explain the failures. Reported because ruling it out matters.")

    # Honest accounting. If the named structural defects only explain a sliver, say so —
    # the residual is the finding, and inflating the explained share would be the easiest
    # way to make this critique look tidier than it is.
    explained_pct = round(pair_points_at_stake / lost_points * 100, 1) if lost_points else 0.0
    result["structurally_explained_pct_of_lost_points"] = explained_pct
    print()
    print(f"  ACCOUNTING: named structural defects explain {pair_points_at_stake:.0f} of "
          f"{lost_points:.0f} forgone points ({explained_pct}%).")
    print(f"             The other {100 - explained_pct:.1f}% is not a formula bug. It is the")
    print("             rubric enumerating more than any single response contains —")
    print(f"             {polarity.get('positive', 0)} unmet positive criteria, dominated by")
    print(f"             completeness ({by_axis.get('completeness', 0)}) and "
          f"context_awareness ({by_axis.get('context_awareness', 0)}).")

    if args.examples:
        worst.sort(key=lambda r: -r[0])
        print(f"\n  {args.examples} highest-weight criteria the reference answer fails:")
        for pts, signed, theme, pid, crit in worst[: args.examples]:
            print(f"    [{signed:+g}] {theme}/{pid}  {crit[:150]}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
