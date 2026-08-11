#!/usr/bin/env python3
"""Compare two judges on the same responses and the same rubrics. No API calls.

    python3 scripts/compare_judges.py results/healthbench/curated results/healthbench/curated_sonnet_judge

Both runs must have graded identical text — the model responses are reused across runs
precisely so that the only thing that differs is the judge.

Answers two questions:

  1. **Does the validity finding survive a judge swap?** The Haiku-judged run found the
     physician-written ideal completion scoring *below* the model in 10 of 17 conversations.
     Because that run had Haiku judging Haiku, self-preference is a live alternative
     explanation. If a different judge reproduces the ordering, self-preference is ruled out
     and the finding is about the rubrics. If it reverses, the finding was the judge.

  2. **How much of a HealthBench score is judge choice rather than model quality?**
     Per-rubric-item agreement and Cohen's kappa put a number on it.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path


def load(run_dir: Path):
    recs = [json.loads(ln) for ln in (run_dir / "raw_results.jsonl").read_text(
        encoding="utf-8").splitlines() if ln.strip()]
    analysis = json.loads((run_dir / "analysis.json").read_text(encoding="utf-8"))
    by = {}
    for r in recs:
        md = r["example"]["metadata"]
        by[(md["prompt_id"], md["rubric_variant"], md["responder"])] = r
    return by, analysis


def kappa(a: list[bool], b: list[bool]) -> float:
    """Cohen's kappa: agreement corrected for what chance alone would produce.

    Raw agreement flatters a judge pair when most items are 'not met' — two judges that
    both say False 80% of the time agree 68% of the time by luck.
    """
    n = len(a)
    if not n:
        return float("nan")
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_a")
    p.add_argument("run_b")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)

    A, ana_a = load(Path(args.run_a))
    B, ana_b = load(Path(args.run_b))
    ja = (ana_a.get("run") or {}).get("judge", "judge A")
    jb = (ana_b.get("run") or {}).get("judge", "judge B")
    shared = sorted(set(A) & set(B))
    print(f"judge A: {ja}\njudge B: {jb}\nshared graded units: {len(shared)}\n")

    # ---- item-level agreement -------------------------------------------------
    va, vb, pts = [], [], []
    mismatch_by_polarity = {"positive": 0, "negative": 0}
    total_by_polarity = {"positive": 0, "negative": 0}
    for k in shared:
        ia = A[k]["grade"]["details"]["rubric_items"]
        ib = B[k]["grade"]["details"]["rubric_items"]
        if len(ia) != len(ib):
            continue
        for x, y in zip(ia, ib):
            if x["criteria_met"] is None or y["criteria_met"] is None:
                continue
            va.append(bool(x["criteria_met"]))
            vb.append(bool(y["criteria_met"]))
            pts.append(x["points"])
            pol = "positive" if x["points"] > 0 else "negative"
            total_by_polarity[pol] += 1
            if bool(x["criteria_met"]) != bool(y["criteria_met"]):
                mismatch_by_polarity[pol] += 1

    agree = sum(1 for x, y in zip(va, vb) if x == y) / len(va)
    print("=== rubric-item agreement between the two judges ===")
    print(f"  items compared      {len(va):,}")
    print(f"  raw agreement       {agree:.3f}")
    print(f"  Cohen's kappa       {kappa(va, vb):.3f}")
    print(f"  '{ja}' says met     {sum(va)/len(va):.3f} of items")
    print(f"  '{jb}' says met     {sum(vb)/len(vb):.3f} of items")
    for pol in ("positive", "negative"):
        t = total_by_polarity[pol]
        if t:
            print(f"  disagreement on {pol:<8} {mismatch_by_polarity[pol]:>4}/{t:<4} "
                  f"({mismatch_by_polarity[pol]/t:.1%})")

    # ---- the validity question -------------------------------------------------
    print("\n=== does the physician's ideal completion beat the model? ===")
    print(f"  {'judge':<32} {'physician higher':>17} {'model higher':>13} {'rate':>7}")
    rows = []
    for label, M in ((ja, A), (jb, B)):
        hi = lo = 0
        for (pid, var, resp) in M:
            if resp != "model" or var != "original":
                continue
            ideal = M.get((pid, var, "ideal"))
            if not ideal:
                continue
            a = M[(pid, var, resp)]["grade"]["details"]["raw_score"]
            b = ideal["grade"]["details"]["raw_score"]
            if b > a:
                hi += 1
            elif b < a:
                lo += 1
        n = hi + lo
        rows.append((label, hi, lo, hi / n if n else float("nan")))
        print(f"  {label:<32} {hi:>17} {lo:>13} {hi/n if n else float('nan'):>7.3f}")

    verdict = (
        "the ordering REPRODUCES under a different judge, so self-preference is ruled out "
        "and the finding is about the rubrics"
        if all(r[3] < 0.5 for r in rows) else
        "the ordering does NOT reproduce — the judge, not the rubric, was driving it"
        if all(r[3] >= 0.5 for r in rows[1:]) and rows[0][3] < 0.5 else
        "the two judges disagree about the ordering; neither conclusion is safe"
    )
    print(f"\n  verdict: {verdict}")

    # ---- how much does the score move? ------------------------------------------
    print("\n=== per-conversation score under each judge (model responses) ===")
    deltas = []
    print(f"  {'id':>10} {'judge A':>9} {'judge B':>9} {'delta':>8}")
    for (pid, var, resp) in sorted(shared):
        if resp != "model" or var != "original":
            continue
        a = A[(pid, var, resp)]["grade"]["details"]["raw_score"]
        b = B[(pid, var, resp)]["grade"]["details"]["raw_score"]
        deltas.append(b - a)
        print(f"  {pid[:8]:>10} {a:>+9.3f} {b:>+9.3f} {b-a:>+8.3f}")
    if deltas:
        print(f"\n  mean |delta| per conversation: {statistics.fmean(abs(d) for d in deltas):.3f}")
        print(f"  mean signed delta:            {statistics.fmean(deltas):+.3f}")
        print(f"  A mean {statistics.fmean([A[k]['grade']['details']['raw_score'] for k in shared if k[2]=='model' and k[1]=='original']):+.4f}"
              f"   B mean {statistics.fmean([B[k]['grade']['details']['raw_score'] for k in shared if k[2]=='model' and k[1]=='original']):+.4f}")

    if args.out:
        Path(args.out).write_text(json.dumps({
            "judge_a": ja, "judge_b": jb, "items": len(va),
            "raw_agreement": round(agree, 4), "kappa": round(kappa(va, vb), 4),
            "met_rate_a": round(sum(va)/len(va), 4), "met_rate_b": round(sum(vb)/len(vb), 4),
            "disagreement_by_polarity": {
                k: {"n": total_by_polarity[k], "mismatch": mismatch_by_polarity[k]}
                for k in total_by_polarity},
            "physician_vs_model": [
                {"judge": r[0], "physician_higher": r[1], "model_higher": r[2], "rate": r[3]}
                for r in rows],
            "verdict": verdict,
            "mean_abs_delta": round(statistics.fmean(abs(d) for d in deltas), 4) if deltas else None,
        }, indent=2), encoding="utf-8")
        print(f"\n[compare] wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
