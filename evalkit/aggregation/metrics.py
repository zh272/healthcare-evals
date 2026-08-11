"""Aggregate GradeResults into summary metrics (overall + per-category breakdowns)."""

from __future__ import annotations

import math
from collections import defaultdict

from ..core.types import RunRecord


def _stats(scores: list[float], passes: list[bool | None]) -> dict:
    n = len(scores)
    mean = sum(scores) / n if n else 0.0
    var = sum((s - mean) ** 2 for s in scores) / (n - 1) if n > 1 else 0.0
    stderr = math.sqrt(var / n) if n else 0.0
    graded_passes = [p for p in passes if p is not None]
    return {
        "n": n,
        "score": round(mean, 4),
        "stderr": round(stderr, 4),
        "ci95": [round(mean - 1.96 * stderr, 4), round(mean + 1.96 * stderr, 4)] if n else None,
        "pass_rate": round(sum(1 for p in graded_passes if p) / len(graded_passes), 4)
        if graded_passes
        else None,
    }


class MetricAggregator:
    """Rolls per-example results up to (benchmark, model) summaries."""

    def __init__(self, strata_keys: list[str] | None = None):
        self.strata_keys = strata_keys or ["category"]

    def summarize(self, records: list[RunRecord], benchmark: str, model_name: str) -> dict:
        scores = [r.grade.score for r in records]
        passes = [r.grade.passed for r in records]

        summary: dict = {
            "benchmark": benchmark,
            "model": model_name,
            "overall": _stats(scores, passes),
            "breakdowns": {},
            "errors": sum(1 for r in records if r.trace.error),
            "unparsed_answers": sum(
                1 for r in records if r.grade.details.get("extracted_answer") in (None, "")
            ),
            "data_issues": sum(1 for r in records if r.grade.details.get("data_issue")),
        }

        flagged = [r for r in records if r.grade.details.get("flagged")]
        if flagged:
            keep = [r for r in records if not r.grade.details.get("flagged")]
            summary["flagged_examples"] = len(flagged)
            summary["overall_excluding_flagged"] = _stats(
                [r.grade.score for r in keep], [r.grade.passed for r in keep]
            )

        for key in self.strata_keys:
            buckets: dict[str, list[RunRecord]] = defaultdict(list)
            for r in records:
                buckets[str(r.example.metadata.get(key, "unknown"))].append(r)
            summary["breakdowns"][key] = {
                k: _stats([x.grade.score for x in v], [x.grade.passed for x in v])
                for k, v in sorted(buckets.items())
            }

        usage = defaultdict(int)
        cost = 0.0
        for r in records:
            u = (r.trace.final_output.usage if r.trace.final_output else {}) or {}
            for f in ("input_tokens", "output_tokens",
                      "cache_creation_input_tokens", "cache_read_input_tokens"):
                if isinstance(u.get(f), int):
                    usage[f] += u[f]
            if isinstance(u.get("cost_usd"), (int, float)):
                cost += u["cost_usd"]
        summary["usage"] = dict(usage)
        # Final-turn cost only — the authoritative per-run total is `spend`, which the
        # runner fills in from the shared CostTracker (it also sees judge and
        # intermediate agent-loop calls, which never appear on the final response).
        summary["usage"]["final_turn_cost_usd"] = round(cost, 4)
        return summary

    @staticmethod
    def combine(summaries: list[dict]) -> dict:
        """all_summary.json: cross-benchmark, cross-model rollup."""
        out: dict = {"runs": summaries, "matrix": {}}
        for s in summaries:
            out["matrix"].setdefault(s["benchmark"], {})[s["model"]] = {
                "score": s["overall"]["score"],
                "n": s["overall"]["n"],
                "stderr": s["overall"]["stderr"],
            }
        return out
