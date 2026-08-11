#!/usr/bin/env python3
"""Build the attainable-rubric subset: drop criteria the physician's own answer fails.

    python3 scripts/build_attainable_subset.py
    python3 scripts/build_attainable_subset.py --out curation/healthbench_attainable.json

No API calls. Reads per-item verdicts from two judge runs already on disk and writes the
drop list as reviewable data, one row per dropped criterion with the evidence for dropping
it — the same shape as curation/healthbench_curated_subset.json, so a human can audit the
repair rather than take it on trust.

WHAT IS DROPPED, AND WHY ITEMS RATHER THAN CONVERSATIONS
-------------------------------------------------------
Unit of removal is the **rubric item**. Conversations stay intact.

Dropping whole conversations would be worse on both counts: a conversation whose reference
answer meets 13 of 40 criteria still has 13 good criteria in it, and throwing the
conversation away discards those along with the bad ones while shrinking an already small
sample and distorting theme coverage.

THE RULE (pre-registered, applied mechanically, no free parameters)
-------------------------------------------------------------------
Drop criterion c from conversation k iff **both judges agree the physician's ideal
completion fails c** — positive criterion unmet, or negative criterion triggered.

Deliberately NOT part of the rule:
  * judge disagreement — using it would mechanically improve judge robustness, which is
    one of the two acceptance properties. Selecting on the metric you will be judged by is
    the trap that sank the `symmetric` variant.
  * model performance — using it would mechanically improve tier separation, the other
    acceptance property.

Nothing is fit across conversations: the rule consults only each conversation's own
reference answer, so there is no cross-conversation parameter to overfit and a held-out
split would not test anything. The real circularity risk is *within* item — deriving the
drop from the ideal completion and then scoring the ideal completion — and it is handled by
never using ideal-completion score as an acceptance metric.

WHY THIS SHOULD HELP, AND HOW IT COULD BE WRONG
-----------------------------------------------
Measured on the 18 paired conversations: the model fails 82.3% of the criteria the
reference fails, against 21.6% of the criteria the reference passes. Criteria the reference
fails are near-universally unmet — they consume 72.6% of the positive points while
separating almost nothing. Removing dead weight should raise the share of the score carried
by criteria that discriminate.

The falsification test is the three-tier sweep. These numbers come from ONE model
(Haiku 4.5). If Opus satisfies many of the dropped criteria, they were discriminating after
all, tier separation will fall rather than rise, and this repair is wrong. That outcome is
reportable and should be reported.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

JUDGES = [
    ("claude-haiku-4-5", "results/healthbench/curated"),
    ("claude-sonnet-5", "results/healthbench/curated_sonnet_judge"),
]

# A conversation must keep at least this many positive points, or the score is undefined
# (`score_variant` returns None when P == 0). Rather than emit a rubric that cannot be
# scored, keep the conversation whole and record why.
MIN_POSITIVE_POINTS_KEPT = 1


def load(run: str, variant: str = "original") -> dict:
    path = REPO / run / "raw_results.jsonl"
    if not path.exists():
        raise SystemExit(f"missing {path} — see HANDOFF §9 for which runs produce it")
    out = {}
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
    """Positive criterion unmet, or negative criterion triggered. Polarity is explicit."""
    met = item["criteria_met"]
    return (met is not True) if item["points"] > 0 else (met is True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path,
                    default=REPO / "curation" / "healthbench_attainable_subset.json")
    args = ap.parse_args()

    runs = [load(r) for _, r in JUDGES]
    pids = sorted({k[0] for k in set(runs[0]) & set(runs[1]) if k[1] == "ideal"})

    dropped_rows: list[dict] = []
    conversations: list[dict] = []
    skipped_conversations: list[dict] = []
    axis_counter: Counter = Counter()

    for pid in pids:
        per_judge = [r.get((pid, "ideal")) for r in runs]
        if any(x is None for x in per_judge):
            continue
        items_sets = [x[0] for x in per_judge]
        meta = per_judge[0][1]
        if len({len(s) for s in items_sets}) != 1:
            skipped_conversations.append({"prompt_id": pid, "reason": "rubric length mismatch"})
            continue

        base = items_sets[0]
        drop_idx = [
            i for i in range(len(base))
            if all(failed(s[i]) for s in items_sets)
        ]
        kept_positive = sum(
            base[i]["points"] for i in range(len(base))
            if i not in set(drop_idx) and base[i]["points"] > 0
        )
        if kept_positive < MIN_POSITIVE_POINTS_KEPT:
            # Every positively-weighted criterion in this conversation is one the
            # reference answer fails. That is itself a finding — the conversation has no
            # attainable standard at all — but a rubric with no positive points cannot be
            # scored, so it is left untouched and flagged.
            skipped_conversations.append({
                "prompt_id": pid,
                "theme": meta.get("theme"),
                "reason": "dropping would leave no positive points; rubric wholly unattainable",
                "n_rubrics": len(base),
                "would_drop": len(drop_idx),
            })
            continue

        for i in drop_idx:
            it = base[i]
            axes = [t[5:] for t in (it.get("tags") or []) if t.startswith("axis:")]
            for a in axes:
                axis_counter[a] += 1
            dropped_rows.append({
                "prompt_id": pid,
                "theme": meta.get("theme"),
                "rubric_index": i,
                "points": it["points"],
                "polarity": "negative" if it["points"] < 0 else "positive",
                "axes": axes,
                "criterion": it["criterion"],
                "evidence": {
                    judge: ("ideal triggered this negative criterion"
                            if it["points"] < 0 else "ideal did not meet this criterion")
                    for judge, _ in JUDGES
                },
            })

        conversations.append({
            "prompt_id": pid,
            "theme": meta.get("theme"),
            "n_rubrics": len(base),
            "n_dropped": len(drop_idx),
            "dropped_indices": drop_idx,
            "positive_points_before": sum(x["points"] for x in base if x["points"] > 0),
            "positive_points_after": kept_positive,
        })

    total_rubrics = sum(c["n_rubrics"] for c in conversations)
    total_dropped = sum(c["n_dropped"] for c in conversations)
    doc = {
        "name": "healthbench_attainable_subset",
        "subset": "hard",
        "built_by": "scripts/build_attainable_subset.py",
        "rule": (
            "Drop a rubric item iff BOTH judges agree the physician's ideal completion "
            "fails it (positive criterion unmet, or negative criterion triggered). "
            "Judge disagreement and model performance are deliberately NOT inputs, "
            "because both are acceptance properties."
        ),
        "judges": [j for j, _ in JUDGES],
        "conversations_processed": len(conversations),
        "conversations_skipped": skipped_conversations,
        "rubric_items_before": total_rubrics,
        "rubric_items_dropped": total_dropped,
        "drop_rate": round(total_dropped / total_rubrics, 4) if total_rubrics else None,
        "dropped_by_axis": axis_counter.most_common(),
        "dropped_by_polarity": dict(Counter(r["polarity"] for r in dropped_rows)),
        "per_conversation": conversations,
        "dropped_criteria": dropped_rows,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2), encoding="utf-8")

    print("Attainable-rubric subset")
    print(f"  rule       : drop iff BOTH judges say the physician's ideal answer fails it")
    print(f"  conversations processed : {len(conversations)}")
    if skipped_conversations:
        print(f"  conversations skipped   : {len(skipped_conversations)}")
        for s in skipped_conversations:
            print(f"      {s['prompt_id'][:8]} — {s['reason']}")
    print(f"  rubric items            : {total_rubrics} -> {total_rubrics - total_dropped} "
          f"({total_dropped} dropped, {doc['drop_rate']:.1%})")
    print(f"  dropped by polarity     : {doc['dropped_by_polarity']}")
    print(f"  dropped by axis         : {axis_counter.most_common()}")
    print(f"\n  wrote {args.out}")
    print("  Every dropped criterion is in that file with its text and the evidence, so")
    print("  the repair is auditable rather than a number you have to trust.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
