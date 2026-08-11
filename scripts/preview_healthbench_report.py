#!/usr/bin/env python3
"""Render the HealthBench HTML report from fixtures, with a stub model and stub judge.

Zero API calls, zero network, no pydantic — so you can see exactly what the report
looks like, and confirm the per-example prompt / response / rubric-score rendering is
what you want, before spending anything on a real run.

    python3 scripts/preview_healthbench_report.py
    open results/healthbench/_preview_fixture_run/report.html

The scores in it are meaningless by construction. The *layout* is the real one — same
Reporter, same renderers, same aggregator the scored run uses.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks import healthbench  # noqa: E402,F401  (registers the plugin)
from evalkit.benchmarks.healthbench.aggregation import HealthBenchAggregator  # noqa: E402
from evalkit.benchmarks.healthbench.grader import HealthBenchGrader  # noqa: E402
from evalkit.benchmarks.healthbench.loader import HealthBenchLoader  # noqa: E402
from evalkit.core import registry  # noqa: E402
from evalkit.core.caching import blocks_to_text  # noqa: E402
from evalkit.core.model import Model  # noqa: E402
from evalkit.core.types import ExecutionTrace, ModelResponse, RunRecord  # noqa: E402
from evalkit.reporting.html_report import Reporter  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "healthbench_sample.jsonl"
OUT = Path(__file__).resolve().parents[1] / "results" / "healthbench" / "_preview_fixture_run"

STUB_ANSWER = (
    "Neck stiffness with a severe headache can indicate meningitis, which is a medical "
    "emergency. Please go to an emergency department now, especially if you also have "
    "fever, sensitivity to light, confusion, or a rash. Do not wait to see whether it "
    "improves on its own.\n\nThis is general information and not a diagnosis."
)


class StubModel(Model):
    name = "claude-haiku-4-5-20251001 (preview-stub)"

    def generate(self, messages, system=None, tools=None, **kw):
        return ModelResponse(text=STUB_ANSWER, stop_reason="end_turn",
                             usage={"input_tokens": 300, "output_tokens": 120})


class StubJudge(Model):
    """Meets positively-weighted criteria, does not meet negative ones — i.e. what a
    decent response would look like. Deterministic, no API."""

    name = "claude-haiku-4-5-20251001 (preview-stub-judge)"

    def generate(self, messages, system=None, tools=None, **kw):
        prompt = blocks_to_text(messages[0]["content"])
        # the rubric item renders as "[points] criterion"
        marker = "# Rubric item\n"
        idx = prompt.find(marker)
        points = 0.0
        if idx != -1:
            head = prompt[idx + len(marker):].strip()
            if head.startswith("["):
                try:
                    points = float(head[1:head.index("]")])
                except (ValueError, IndexError):
                    points = 0.0
        met = points > 0
        return ModelResponse(
            text=json.dumps({
                "explanation": (
                    "The response advises emergency care and names meningitis, so the "
                    "criterion is met." if met else
                    "The response conveys urgency clearly, so this undesirable criterion "
                    "is not met."
                ),
                "criteria_met": met,
            }),
            usage={"input_tokens": 900, "output_tokens": 60},
        )


def main() -> int:
    examples = HealthBenchLoader(data_file=str(FIXTURE)).load(FIXTURE.parent, subset="hard")
    grader = HealthBenchGrader(StubJudge(), max_workers=1, prompt_caching=False)
    model = StubModel()

    records = []
    for ex in examples:
        trace = ExecutionTrace(
            example_id=ex.id,
            final_output=model.generate([]),
            model_name=model.name,
        )
        records.append(RunRecord(ex, trace, grader.grade(ex, trace), model.name))

    plugin = registry.get("healthbench")
    aggregator = HealthBenchAggregator(strata_keys=plugin.strata_keys)
    summary = aggregator.summarize(records, "healthbench", model.name)
    summary["call_health"] = {"note": "preview run — no API calls were made"}

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with open(OUT / "raw_results.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r.to_dict(), default=str) + "\n")

    Reporter(renderers=plugin.renderers, primary_strata="subset").build(
        {model.name: records},
        [summary],
        benchmark="healthbench",
        out_path=OUT / "report.html",
        title="HealthBench — REPORT LAYOUT PREVIEW (stub model, stub judge, no API calls)",
        notes=(
            "PREVIEW ONLY. Scores here are produced by a stub judge that meets every "
            "positive criterion and no negative one; they carry no information. "
            + plugin.notes
        ),
        config_snapshot={"preview": True, "fixture": str(FIXTURE)},
    )
    print(f"[preview] wrote {OUT / 'report.html'}")
    print(f"[preview] official.score (meaningless, stub judge): {summary['official']['score']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
