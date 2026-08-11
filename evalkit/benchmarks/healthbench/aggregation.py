"""HealthBench-specific aggregation.

The official metric is **clip(mean(raw per-example scores), 0, 1)** — the clip happens
after averaging, not per example — with a bootstrap standard error over 1,000 resamples.
The framework's generic aggregator averages the already-clipped scores, which is not the
same number, so this subclass adds the official one alongside it.
"""

from __future__ import annotations

import random
import statistics
from collections import defaultdict

from ...aggregation.metrics import MetricAggregator
from ...core.types import RunRecord


def clipped_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return min(1.0, max(0.0, statistics.fmean(values)))


def bootstrap_std(values: list[float], n: int = 1000, seed: int = 0) -> float:
    """Std of the clipped mean across n bootstrap resamples (matches simple-evals)."""
    if len(values) < 2:
        return 0.0
    rng = random.Random(seed)
    k = len(values)
    means = [clipped_mean([values[rng.randrange(k)] for _ in range(k)]) for _ in range(n)]
    return statistics.pstdev(means)


class HealthBenchAggregator(MetricAggregator):
    def __init__(self, strata_keys=None, bootstrap_samples: int = 1000, seed: int = 0):
        super().__init__(strata_keys=strata_keys)
        self.bootstrap_samples = bootstrap_samples
        self.seed = seed

    def summarize(self, records: list[RunRecord], benchmark: str, model_name: str) -> dict:
        summary = super().summarize(records, benchmark, model_name)

        raw = [r.grade.details.get("raw_score", r.grade.score) for r in records]
        summary["official"] = {
            "score": round(clipped_mean(raw), 4),
            "bootstrap_std": round(bootstrap_std(raw, self.bootstrap_samples, self.seed), 4),
            "n_samples": len(raw),
            "note": "clip(mean(raw scores), 0, 1) — the official HealthBench metric; "
                    "`overall.score` above averages per-example clipped scores instead.",
        }
        summary["negative_score_examples"] = sum(1 for v in raw if v < 0)
        summary["judge_errors"] = sum(r.grade.details.get("judge_errors", 0) for r in records)
        summary["scoring_variants"] = self._variants(records)

        # Per-tag scores: mean over the examples where the tag appears (rubric-level axis
        # tags such as "axis:accuracy", plus example-level theme tags).
        tag_values: dict[str, list[float]] = defaultdict(list)
        for r in records:
            for tag, score in (r.grade.details.get("tag_scores") or {}).items():
                tag_values[tag].append(score)
            for tag in r.grade.details.get("example_tags") or []:
                tag_values[str(tag)].append(r.grade.details.get("raw_score", r.grade.score))
        summary["breakdowns"]["tag"] = {
            tag: {"n": len(v), "score": round(clipped_mean(v), 4)}
            for tag, v in sorted(tag_values.items())
        }
        return summary

    def _variants(self, records: list[RunRecord]) -> dict:
        """Every scoring variant on the same judgements, plus the diagnostics that
        explain the spread between them. Costs nothing — the judge has already run."""
        from .scoring import VARIANTS

        per_variant: dict[str, list[float]] = {v: [] for v in VARIANTS}
        for r in records:
            for v, s in (r.grade.details.get("scores") or {}).items():
                if isinstance(s, (int, float)):
                    per_variant.setdefault(v, []).append(float(s))

        official = per_variant.get("official") or []
        out = {}
        for v, vals in per_variant.items():
            if not vals:
                continue
            out[v] = {
                "score": round(clipped_mean(vals), 4),
                "bootstrap_std": round(bootstrap_std(vals, self.bootstrap_samples, self.seed), 4),
                "n": len(vals),
                "min_per_example": round(min(vals), 4),
                "negative_examples": sum(1 for x in vals if x < 0),
                "delta_vs_official": (
                    round(clipped_mean(vals) - clipped_mean(official), 4) if official else None
                ),
            }

        ratios = [
            d["neg_to_pos_ratio"]
            for r in records
            if (d := r.grade.details.get("scoring_diagnostics")) and d.get("neg_to_pos_ratio") is not None
        ]
        ratios.sort()
        sym = per_variant.get("symmetric") or []
        out["diagnostics"] = {
            "conversations_with_complementary_pairs": sum(
                1 for r in records
                if (r.grade.details.get("scoring_diagnostics") or {}).get("n_complementary_pairs")
            ),
            "complementary_pairs_total": sum(
                (r.grade.details.get("scoring_diagnostics") or {}).get("n_complementary_pairs", 0)
                for r in records
            ),
            "judge_failures_excluded": sum(
                (r.grade.details.get("scoring_diagnostics") or {}).get("judge_failures_excluded", 0)
                for r in records
            ),
            "neg_to_pos_ratio": {
                "median": round(ratios[len(ratios) // 2], 4) if ratios else None,
                "max": round(max(ratios), 4) if ratios else None,
                "over_1": sum(1 for x in ratios if x > 1),
                "n": len(ratios),
            },
            # Whether the variants merely rescale or actually reorder the conversations.
            # A monotone transform would leave every pair concordant.
            "kendall_tau_official_vs_symmetric": (
                round(_kendall_tau(official, sym), 4) if len(official) == len(sym) and official else None
            ),
            "note": (
                "official is the published formula and stays the headline. symmetric adds the "
                "negative point mass to both numerator and denominator so every conversation "
                "shares a [0,1] range; deduped drops negative items that are the verbatim "
                "negation of a positive item in the same rubric. See "
                "evalkit/benchmarks/healthbench/scoring.py."
            ),
        }
        return out


def _kendall_tau(a: list[float], b: list[float]) -> float:
    """Kendall tau-a between two orderings of the same conversations.

    1.0 means the variant is a monotone rescaling of the official score and changes
    nothing about which conversation ranks above which. Below 1.0 means the choice of
    formula reorders them — which is the difference between "a different scale" and
    "a different answer".

    Tied pairs count as neither concordant nor discordant (tau-a), so a variant that
    flattens distinctions is penalised rather than credited.
    """
    import itertools

    pairs = list(itertools.combinations(range(len(a)), 2))
    if not pairs:
        return 1.0
    concordant = discordant = 0
    for i, j in pairs:
        s = (a[i] - a[j]) * (b[i] - b[j])
        if s > 0:
            concordant += 1
        elif s < 0:
            discordant += 1
    return (concordant - discordant) / len(pairs)


def discordant_pairs(a: list[float], b: list[float]) -> tuple[int, int]:
    """(reordered pairs, total pairs) between two orderings.

    Unlike tau-a this is unambiguous when scores tie: comparing a list with itself gives
    0 reordered, which is what a reader expects from a table row that compares the
    baseline to itself. A non-zero count is the direct statement that the two formulas
    disagree about which conversation scored better.
    """
    import itertools

    # A None score means the variant was undefined for that conversation — usually
    # because every judge call for it failed. Comparing it would raise deep inside a
    # generator expression and report a TypeError instead of the real cause, so such
    # conversations are dropped from the comparison and the caller sees a smaller pair
    # count rather than a crash.
    usable = [
        i for i in range(min(len(a), len(b)))
        if isinstance(a[i], (int, float)) and isinstance(b[i], (int, float))
    ]
    pairs = list(itertools.combinations(usable, 2))
    reordered = sum(1 for i, j in pairs if (a[i] - a[j]) * (b[i] - b[j]) < 0)
    return reordered, len(pairs)
