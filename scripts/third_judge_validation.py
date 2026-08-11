#!/usr/bin/env python3
"""Is criterion ambiguity a property of the ITEM, or of one unlucky pair of judges?

    python3 scripts/third_judge_validation.py
    python3 scripts/third_judge_validation.py --json results/healthbench/third_judge.json

No API calls. Reads three judge runs already on disk.

WHAT THIS TEST DOES AND DOES NOT SHOW — read this before quoting the numbers
---------------------------------------------------------------------------
An earlier version of this script reported an "8.13x enrichment" by comparing the third
judge's disagreement rate on contested items (46.7%) against its rate on agreed items
(5.7%). **That comparison is misleading and the ratio has been withdrawn.**

The reason: on a contested item the first two judges already split, one MET and one
NOT_MET. A third judge must pick one of the two. If it picked at random it would disagree
with the reference judge 50% of the time **by construction**. So 46.7% is not a large
number against its own ceiling — it is a coin flip. Comparing it to a rate whose ceiling is
100% inflates the ratio.

Three hypotheses were live, and this test separates only one of them:

  H1  the CRITERION is ambiguous; competent judges draw from ~50/50   -> predicts ~50%
  H2  the criterion is fine, one judge randomly erred                 -> ALSO predicts ~50%
  H3  Haiku is simply the weaker judge and is usually the wrong one   -> predicts the third
      judge sides with the reference WELL above 50%, e.g. 75-85%

Observed: the third judge sided with the reference 49 times against 43, p = 0.60 on a
two-sided binomial test against 50/50. **That refutes H3** — a capable independent judge
finds Haiku's dissent exactly as defensible as Sonnet-5's position, which it would not if
Haiku were merely wrong. H3 was the strongest alternative explanation on the table, so
removing it matters.

**It does not separate H1 from H2**, because both predict a coin flip. That separation
comes from `k3_acceptance.py` instead: 67 of 92 contested items had a judge that answered
identically three times running, which is incompatible with H2's random error.

The one comparison that survives intact is the **agreed** half: on items the first two
judges agreed about, the third judge concurs 94.3% of the time. Judges are not diffusely
noisy — they converge strongly almost everywhere and fail to converge on a specific,
identifiable minority. Contested items are a distinct population, not the tail of a smooth
noise distribution.

Note this holds judge family fixed on purpose. A cross-family judge would confound family,
capability and ambiguity with n=18 conversations and no way to separate them; see
`not_done.md`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
R = REPO / "results/healthbench"

RUNS = {
    "sonnet-5 (reference)": "curated_sonnet_judge",
    "haiku-4-5 (judge 2)": "curated",
    "sonnet-4-5 (judge 3)": "curated_sonnet45_judge",
}


def load(run: str) -> dict:
    path = R / run / "raw_results.jsonl"
    if not path.exists():
        raise SystemExit(
            f"missing {path}\n"
            "  the third-judge run is:\n"
            "  python3 scripts/curated_subset_experiment.py --model claude-haiku-4-5-20251001 \\\n"
            "      --judge claude-sonnet-4-5 --reuse-judge claude-sonnet-4-5 \\\n"
            "      --reuse-run results/healthbench/curated_sonnet_judge \\\n"
            "      --out results/healthbench/curated_sonnet45_judge --only-original --max-spend 6"
        )
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        m = d["example"]["metadata"]
        if m.get("rubric_variant") != "original":
            continue
        out[(m["prompt_id"], m.get("responder"))] = d["grade"]["details"].get("rubric_items") or []
    return out


def ok(item: dict) -> bool | None:
    met = item.get("criteria_met")
    if met is None:
        return None
    return met if item["points"] > 0 else (not met)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    ref, j2, j3 = (load(RUNS[k]) for k in RUNS)
    cell = {"contested_third_disagrees": 0, "contested_third_agrees": 0,
            "agreed_third_disagrees": 0, "agreed_third_agrees": 0}

    for key in set(ref) & set(j2) & set(j3):
        a, b, c = ref[key], j2[key], j3[key]
        if not (len(a) == len(b) == len(c)):
            continue
        for i in range(len(a)):
            pa, pb, pc = ok(a[i]), ok(b[i]), ok(c[i])
            if None in (pa, pb, pc):
                continue
            half = "contested" if pa != pb else "agreed"
            side = "third_disagrees" if pc != pa else "third_agrees"
            cell[f"{half}_{side}"] += 1

    from math import comb

    A = cell["contested_third_disagrees"] + cell["contested_third_agrees"]
    B = cell["agreed_third_disagrees"] + cell["agreed_third_agrees"]
    ra = cell["contested_third_disagrees"] / A if A else 0.0
    rb = cell["agreed_third_disagrees"] / B if B else 0.0
    enrich = ra / rb if rb else float("inf")

    print("THIRD-JUDGE VALIDATION — does ambiguity live in the item or the judge pair?\n")
    print(f"  {'':44s} {'3rd judge DISAGREES':>20s} {'agrees':>8s}")
    print(f"  {'items the first two judges FOUGHT over':44s} "
          f"{cell['contested_third_disagrees']:20d} {cell['contested_third_agrees']:8d}")
    print(f"  {'items the first two judges AGREED on':44s} "
          f"{cell['agreed_third_disagrees']:20d} {cell['agreed_third_agrees']:8d}")
    print()
    k = cell["contested_third_disagrees"]
    pval = 2 * sum(comb(A, i) for i in range(0, min(k, A - k) + 1)) / 2 ** A if A else 1.0

    print(f"  CONTESTED half (n={A}) — the third judge must pick one of two verdicts,")
    print(f"  so 50% is the coin-flip null, NOT {rb:.1%}.")
    print(f"    sided with the reference : {A - k}  ({1 - ra:.1%})")
    print(f"    sided against it         : {k}  ({ra:.1%})")
    print(f"    two-sided binomial vs 50/50 : p = {min(pval, 1.0):.2f}")
    print()
    print(f"  AGREED half (n={B}) — the third judge concurs {1 - rb:.1%} of the time.")
    print()
    if min(pval, 1.0) > 0.05:
        print("  => The third judge is AT CHANCE on contested items. This REFUTES the")
        print("     hypothesis that one judge is simply the weaker one and usually wrong;")
        print("     a capable third judge finds the dissent as defensible as the reference.")
        print("     It does NOT by itself separate criterion ambiguity from random judge")
        print("     error — both predict a coin flip. That separation comes from the k=3")
        print("     self-consistency result in scripts/k3_acceptance.py.")
    else:
        print("  => The third judge sides with the reference above chance. One judge may")
        print("     simply be weaker on these items; the ambiguity claim needs softening.")
    print()
    print(f"  NOT a valid headline: {ra:.1%} vs {rb:.1%} as a {enrich:.1f}x 'enrichment'.")
    print("  The two rates have different ceilings (50% vs 100%) and are not comparable.")

    out = {**cell, "n_contested": A, "n_agreed": B,
           "rate_contested": round(ra, 4), "rate_agreed": round(rb, 4),
           "binomial_p_vs_coin_flip": round(min(pval, 1.0), 4),
           "third_judge_concurs_on_agreed_half": round(1 - rb, 4),
           "naive_enrichment_WITHDRAWN": round(enrich, 2),
           "judges": dict(RUNS),
           "refutes": "H3: one judge is simply weaker and usually wrong",
           "does_not_separate": "H1 criterion ambiguity vs H2 random judge error "
                                "(both predict a coin flip); see k3_acceptance.py",
           "conclusion": ("third judge is at chance on contested items"
                          if min(pval, 1.0) > 0.05
                          else "third judge sides with reference above chance")}
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
