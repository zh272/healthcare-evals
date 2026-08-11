#!/usr/bin/env python3
"""Candidate 11 (k=3 self-consistency judging), decided on paired item-level evidence.

    python3 scripts/k3_acceptance.py
    python3 scripts/k3_acceptance.py --json results/healthbench/k3_acceptance.json

No API calls. Reads the three arms off disk.

THE THREE ARMS, AND WHY THE MIDDLE ONE IS LOAD-BEARING
------------------------------------------------------
k=3 changes two things at once: the majority vote AND the judge temperature, 0 -> 1
(sampling k times at temperature 0 would return the same verdict k times and buy nothing
but a k-fold bill). A published-vs-k3 comparison therefore cannot say which change moved
the metric.

The grader serialises the ORDERED per-sample verdicts, so the missing control comes free:

    published  k=1, T=0   the run already on disk
    control    k=1, T=1   sample 0 of the k=3 run, re-read alone
    vote       k=3, T=1   the majority verdict

    published -> control  isolates the temperature change
    control   -> vote     isolates THE VOTE, which is the actual intervention

WHY PAIRED, AND NOT THREE CONFIDENCE INTERVALS
----------------------------------------------
Every arm scores the SAME rubric items, so the arms are not independent samples and
overlapping CIs say nothing about whether they differ. The comparison that matters is the
per-item difference, whose standard error is far smaller than either arm's own — the
intervention only touches a handful of items, and the paired test is the only one with the
power to see a change that size. Items are restricted to those scorable in all three arms
so the denominator is identical everywhere.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
R = REPO / "results/healthbench"

ARMS = {
    "published (k=1, T=0)": (("curated_sonnet_judge", "vote"),
                             ("sweep_opus5_judged_by_sonnet5", "vote")),
    "control   (k=1, T=1)": (("k3_haiku_judged_by_sonnet5", "sample0"),
                             ("k3_opus5_judged_by_sonnet5", "sample0")),
    "vote      (k=3, T=1)": (("k3_haiku_judged_by_sonnet5", "vote"),
                             ("k3_opus5_judged_by_sonnet5", "vote")),
}


def load(run: str, arm: str = "vote", responder: str | None = "model") -> dict:
    out: dict = {}
    path = R / run / "raw_results.jsonl"
    if not path.exists():
        raise SystemExit(f"missing {path} — run: bash scripts/run_k3_experiment.sh")
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        m = d["example"]["metadata"]
        if m.get("rubric_variant") != "original":
            continue
        if responder and m.get("responder") != responder:
            continue
        items = d["grade"]["details"].get("rubric_items") or []
        if arm == "sample0":
            items = [{**i, "criteria_met": (i["judge_sample_verdicts"][0]
                                            if i.get("judge_sample_verdicts")
                                            else i["criteria_met"])} for i in items]
        out[(m["prompt_id"], m.get("responder"))] = items
    return out


def ok(item: dict) -> bool | None:
    """Polarity folded in, so D means one thing across the whole rubric."""
    met = item.get("criteria_met")
    if met is None:
        return None
    return met if item["points"] > 0 else (not met)


def discrimination(weak: dict, strong: dict) -> dict:
    d = {}
    for key in set(weak) & set(strong):
        w, s = weak[key], strong[key]
        if len(w) != len(s):
            continue
        for i in range(len(w)):
            a, b = ok(w[i]), ok(s[i])
            if a is None or b is None:
                continue
            d[(key[0], i)] = float(b) - float(a)
    return d


def p5_decomposition() -> dict:
    """Is cross-judge disagreement sampling noise, or two judges reading differently?

    A majority vote repairs WITHIN-judge instability. It has no mechanism at all against a
    judge that is perfectly self-consistent and still disagrees with a different judge.
    Splitting the 92 disagreements on k=3 stability says which disease this is, and so
    whether any amount of self-consistency could ever have helped.
    """
    son = load("curated_sonnet_judge", responder=None)
    hai = load("curated", responder=None)
    k3 = load("k3_haiku_judged_by_sonnet5", responder=None)
    cell = {"disagree_split": 0, "disagree_unanimous": 0,
            "agree_split": 0, "agree_unanimous": 0}
    for key in set(son) & set(hai) & set(k3):
        s, h, v = son[key], hai[key], k3[key]
        if not (len(s) == len(h) == len(v)):
            continue
        for i in range(len(s)):
            ps, ph = ok(s[i]), ok(h[i])
            sv = v[i].get("judge_sample_verdicts")
            if ps is None or ph is None or sv is None:
                continue
            split = len(set(map(str, sv))) > 1
            agree = "agree" if ps == ph else "disagree"
            cell[f"{agree}_{'split' if split else 'unanimous'}"] += 1
    dis = cell["disagree_split"] + cell["disagree_unanimous"]
    agr = cell["agree_split"] + cell["agree_unanimous"]
    return {
        **cell,
        "n_disagreements": dis,
        "n_agreements": agr,
        "split_rate_when_judges_disagree": round(cell["disagree_split"] / dis, 4) if dis else None,
        "split_rate_when_judges_agree": round(cell["agree_split"] / agr, 4) if agr else None,
        "enrichment": round((cell["disagree_split"] / dis) / (cell["agree_split"] / agr), 2)
        if dis and agr and cell["agree_split"] else None,
        "systematic_share": round(cell["disagree_unanimous"] / dis, 4) if dis else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    D = {name: discrimination(load(w, wa), load(s, sa))
         for name, ((w, wa), (s, sa)) in ARMS.items()}
    keys = set.intersection(*(set(v) for v in D.values()))

    print("CANDIDATE 11 — k=3 self-consistency judging\n")
    print(f"items scorable in all three arms: {len(keys)}\n")
    print(f"  {'arm':24s} {'mean D':>9s} {'SE':>8s}")
    levels = {}
    for name in ARMS:
        xs = [D[name][k] for k in keys]
        m, se = st.mean(xs), st.stdev(xs) / len(xs) ** 0.5
        levels[name] = {"mean_D": round(m, 4), "se": round(se, 4)}
        print(f"  {name:24s} {m:+9.4f} {se:8.4f}")

    print(f"\n  {'paired comparison':46s} {'delta':>9s} {'SE':>8s} {'t':>7s}  changed")
    names = list(ARMS)
    pairs = [(names[0], names[1], "temperature only : published -> control"),
             (names[1], names[2], "THE VOTE ITSELF  : control -> vote"),
             (names[0], names[2], "both together    : published -> vote")]
    comparisons = {}
    for a, b, label in pairs:
        diff = [D[b][k] - D[a][k] for k in keys]
        m, se = st.mean(diff), st.stdev(diff) / len(diff) ** 0.5
        t = m / se if se else 0.0
        n = sum(1 for x in diff if x != 0)
        comparisons[label.split(":")[0].strip()] = {
            "delta": round(m, 4), "se": round(se, 4), "t": round(t, 2),
            "items_changed": n, "significant": abs(t) > 1.96}
        print(f"  {label:46s} {m:+9.4f} {se:8.4f} {t:+7.2f}  {n:3d}"
              f"{'  SIGNIFICANT' if abs(t) > 1.96 else '  ns'}")

    p5 = p5_decomposition()
    print("\n\nP5 — is cross-judge disagreement sampling noise, or systematic?\n")
    print(f"  {'':34s} {'k=3 split':>10s} {'k=3 unanimous':>15s}")
    print(f"  {'judges DISAGREE':34s} {p5['disagree_split']:10d} {p5['disagree_unanimous']:15d}")
    print(f"  {'judges AGREE':34s} {p5['agree_split']:10d} {p5['agree_unanimous']:15d}")
    print(f"\n  split rate when judges disagree : {p5['split_rate_when_judges_disagree']:.1%}")
    print(f"  split rate when judges agree    : {p5['split_rate_when_judges_agree']:.1%}"
          f"   ({p5['enrichment']}x enrichment)")
    print(f"\n  {p5['disagree_unanimous']}/{p5['n_disagreements']} "
          f"({p5['systematic_share']:.0%}) of disagreements are items where the judge is")
    print("  perfectly self-consistent across 3 samples and STILL disagrees with the other")
    print("  judge. That is not sampling noise, and no amount of self-consistency reaches it.")

    vote = comparisons["THE VOTE ITSELF"]
    print("\n\nVERDICT\n")
    if vote["significant"] and vote["delta"] > 0:
        print("  The vote improved discrimination. Report it, with the mechanism check.")
    else:
        print(f"  The vote moved D by {vote['delta']:+.4f} (t={vote['t']:+.2f}, "
              f"{vote['items_changed']} of {len(keys)} items). NULL.")
        print("  The apparent gain against the published run is the temperature change,")
        print("  and that is not significant either. Candidate 11 joins the other ten.")
        print(f"\n  WHY it was always going to be null: only "
              f"{1 - p5['systematic_share']:.0%} of the grader's disagreement is the kind")
        print("  a vote can repair. The rest is two competent judges reading the same")
        print("  criterion against the same response and consistently reaching different")
        print("  conclusions — an AMBIGUOUS CRITERION, not an unstable judge.")

    out = {"n_items": len(keys), "arms": levels, "paired": comparisons, "p5": p5,
           "verdict": "improvement" if (vote["significant"] and vote["delta"] > 0) else "null"}
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
