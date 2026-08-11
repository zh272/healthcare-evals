#!/usr/bin/env python3
"""Re-score an existing HealthBench run under every scoring variant. Zero API calls.

The judge has already given a verdict on every rubric item and those verdicts are in
`raw_results.jsonl`. Changing the scoring formula therefore costs nothing — this reads
the run, recomputes each conversation under `official`, `symmetric`, `deduped` and
`symmetric_deduped`, and writes a comparison summary plus a fresh HTML report.

    python3 scripts/rescore_healthbench.py results/healthbench/<timestamp>
    python3 scripts/rescore_healthbench.py results/healthbench/<timestamp> --out results/healthbench/rescored

Requires jinja2 (for the report) but no API key, no network, no pydantic.

One thing this script does *not* do: change the headline. `official` is reproduced
verbatim and reported first. The variants quantify how much of a score is an artifact of
the published formula's normalisation, not a replacement for it.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks import healthbench  # noqa: E402,F401  (registers the plugin)
from evalkit.benchmarks.healthbench.aggregation import (  # noqa: E402
    HealthBenchAggregator,
    _kendall_tau,
    clipped_mean,
    discordant_pairs,
)
from evalkit.benchmarks.healthbench.scoring import VARIANTS, score_all_variants  # noqa: E402
from evalkit.core import registry  # noqa: E402
from evalkit.reporting.html_report import Reporter, load_records  # noqa: E402


def rescore(records) -> list:
    """Recompute `details["scores"]` for records graded before the variants existed."""
    for r in records:
        rubrics = (r.example.reference or {}).get("rubrics") or []
        items = r.grade.details.get("rubric_items") or []
        if not rubrics or len(items) != len(rubrics):
            continue
        judgments = [{"criteria_met": it.get("criteria_met"),
                      "judge_error": it.get("judge_error")} for it in items]
        # Records written before the judge-failure fix stored a hard False for failed
        # calls. Restore the missing-measurement marker so the fix applies retroactively.
        for j in judgments:
            if j.get("judge_error"):
                j["criteria_met"] = None
        v = score_all_variants(rubrics, judgments)
        r.grade.details["scoring_diagnostics"] = v.pop("diagnostics")
        r.grade.details["scores"] = v
    return records


def compare(records) -> dict:
    per: dict[str, list[float]] = {}
    for r in records:
        for v, s in (r.grade.details.get("scores") or {}).items():
            if isinstance(s, (int, float)):
                per.setdefault(v, []).append(float(s))

    # Baseline is simple-evals exactly, judge-failure handling included, so every delta
    # below — including the one caused by the judge-failure fix — is attributable.
    baseline = per.get("official_as_published") or per.get("official") or []
    order = ["official_as_published", *VARIANTS]
    table = {}
    for v in order:
        vals = per.get(v)
        if not vals:
            continue
        official = baseline
        table[v] = {
            "score": round(clipped_mean(vals), 4),
            "delta_vs_official": round(clipped_mean(vals) - clipped_mean(official), 4),
            "min_per_example": round(min(vals), 4),
            "negative_examples": sum(1 for x in vals if x < 0),
            "kendall_tau_vs_official": round(_kendall_tau(official, vals), 4),
            "pairs_reordered": discordant_pairs(official, vals)[0],
            "pairs_total": discordant_pairs(official, vals)[1],
            "n": len(vals),
        }

    rows = []
    for r in records:
        s = r.grade.details.get("scores") or {}
        d = r.grade.details.get("scoring_diagnostics") or {}
        if not isinstance(s.get("official"), (int, float)):
            continue
        rows.append({
            "example_id": r.example.id,
            "theme": r.example.metadata.get("theme"),
            "neg_to_pos_ratio": d.get("neg_to_pos_ratio"),
            "n_negation_pairs": d.get("n_negation_pairs", 0),
            "n_contradiction_pairs": d.get("n_contradiction_pairs", 0),
            "judge_failures_excluded": d.get("judge_failures_excluded", 0),
            **{v: (round(s[v], 4) if isinstance(s.get(v), (int, float)) else None)
               for v in ("official_as_published", *VARIANTS)},
            "shift_symmetric": (
                round(s["symmetric"] - s["official"], 4)
                if isinstance(s.get("symmetric"), (int, float)) else None
            ),
        })
    rows.sort(key=lambda d: -(d["neg_to_pos_ratio"] or 0))

    ratios = [x["neg_to_pos_ratio"] for x in rows if x["neg_to_pos_ratio"] is not None]
    shifts = [x["shift_symmetric"] for x in rows if x["shift_symmetric"] is not None]
    corr = None
    if len(ratios) > 2 and statistics.pstdev(ratios) and statistics.pstdev(shifts):
        mr, ms = statistics.fmean(ratios), statistics.fmean(shifts)
        corr = round(
            (sum((a - mr) * (b - ms) for a, b in zip(ratios, shifts)) / len(ratios))
            / (statistics.pstdev(ratios) * statistics.pstdev(shifts)), 4
        )

    return {
        "variants": table,
        "per_example": rows,
        "correlation_neg_to_pos_ratio_vs_symmetric_shift": corr,
        "interpretation": (
            "A Kendall tau below 1.0 means the variant reorders conversations rather than "
            "merely rescaling them — the choice of formula changes which conversation counts "
            "as better. A strong positive correlation between a conversation's negative/positive "
            "point ratio and its shift under `symmetric` is the mechanism: under the official "
            "formula a conversation's weight is set by how many negative criteria its author "
            "wrote."
        ),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dir", help="a results/healthbench/<timestamp> directory")
    p.add_argument("--out", default=None, help="defaults to <run_dir>/rescored")
    args = p.parse_args(argv)

    run_dir = Path(args.run_dir)
    raws = sorted(run_dir.glob("*/raw_results.jsonl"))
    if not raws:
        raise SystemExit(f"no */raw_results.jsonl under {run_dir}")
    out_dir = Path(args.out) if args.out else run_dir / "rescored"
    out_dir.mkdir(parents=True, exist_ok=True)

    plugin = registry.get("healthbench")
    aggregator = HealthBenchAggregator(strata_keys=plugin.strata_keys)
    records_by_model, summaries, comparisons = {}, [], {}

    for raw in raws:
        records = rescore(load_records(raw))
        name = records[0].model_name
        records_by_model[name] = records
        summary = aggregator.summarize(records, "healthbench", name)
        summaries.append(summary)
        comparisons[name] = compare(records)

        print(f"\n=== {name}  (n={len(records)}) ===")
        print(f"  {'variant':<24} {'score':>8} {'vs baseline':>12} {'min/example':>12} "
              f"{'neg ex':>7} {'reordered':>16}")
        for v, row in comparisons[name]["variants"].items():
            print(f"  {v:<24} {row['score']:>8.4f} {row['delta_vs_official']:>+12.4f} "
                  f"{row['min_per_example']:>12.3f} {row['negative_examples']:>7} "
                  f"{row['pairs_reordered']:>7}/{row['pairs_total']:<8}")
        d = summary["scoring_variants"]["diagnostics"]
        print(f"  conversations with a complementary pair: "
              f"{d['conversations_with_complementary_pairs']}/{len(records)}"
              f"   judge failures excluded: {d['judge_failures_excluded']}")
        print(f"  correlation(neg/pos ratio, symmetric shift) = "
              f"{comparisons[name]['correlation_neg_to_pos_ratio_vs_symmetric_shift']}")

        (out_dir / f"{_slug(name)}_summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8")
        (out_dir / f"{_slug(name)}_variant_comparison.json").write_text(
            json.dumps(comparisons[name], indent=2), encoding="utf-8")

    Reporter(renderers=plugin.renderers, primary_strata="subset").build(
        records_by_model, summaries, benchmark="healthbench",
        out_path=out_dir / "report.html",
        title="HealthBench Hard — scoring-variant comparison (no API calls)",
        notes=(
            "Re-scored from cached judge verdicts; no API calls were made. `official` is the "
            "published formula and the headline. `symmetric` puts the negative point mass into "
            "both numerator and denominator so every conversation shares a [0,1] range; "
            "`deduped` drops negative criteria that are the explicit negation of a positive one "
            "in the same rubric. " + plugin.notes
        ),
        config_snapshot={"rescored_from": str(run_dir), "api_calls": 0},
    )
    print(f"\n[rescore] wrote {out_dir}")
    return 0


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-._" else "-" for c in s)


if __name__ == "__main__":
    raise SystemExit(main())
