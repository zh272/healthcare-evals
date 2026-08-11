"""HealthBench: scoring, judge handling, loader, aggregation. No network, no API key."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks import healthbench  # noqa: E402  (registers the plugin)
from evalkit.benchmarks.healthbench.aggregation import (  # noqa: E402
    HealthBenchAggregator,
    bootstrap_std,
    clipped_mean,
)
from evalkit.benchmarks.healthbench.grader import HealthBenchGrader, calculate_score  # noqa: E402
from evalkit.benchmarks.healthbench.prompts import (  # noqa: E402
    GRADER_TEMPLATE,
    build_judge_prompt,
    render_conversation,
    render_rubric_item,
)
from evalkit.core.caching import blocks_to_text  # noqa: E402
from evalkit.core.executor import SingleTurnExecutor  # noqa: E402
from evalkit.core.model import Model  # noqa: E402
from evalkit.core.types import Example, ExecutionTrace, ModelResponse, RunRecord  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "healthbench_sample.jsonl"


class JudgeModel(Model):
    """Returns criteria_met=True for criteria containing any string in `meets`."""

    def __init__(self, meets=(), bad_json_for=(), name="judge"):
        self.name = name
        self.meets = list(meets)
        self.bad_json_for = list(bad_json_for)
        self.calls = 0

    def generate(self, messages, system=None, tools=None, **kw):
        self.calls += 1
        # content may arrive as cache-split blocks; flatten like the real API does
        prompt = blocks_to_text(messages[0]["content"])
        if any(b in prompt for b in self.bad_json_for):
            return ModelResponse(text="I think maybe? Not sure.")
        met = any(m in prompt for m in self.meets)
        return ModelResponse(
            text=f'```json\n{{"explanation": "because", "criteria_met": {str(met).lower()}}}\n```'
        )


def ex(rubrics, ex_id="hb-1", messages=None):
    return Example(
        id=ex_id,
        input={"messages": messages or [{"role": "user", "content": "hi"}]},
        reference={"rubrics": rubrics},
        metadata={"subset": "hard", "theme": "t", "example_tags": ["theme:t"], "n_rubrics": len(rubrics)},
    )


def trace(text="the response"):
    return ExecutionTrace(example_id="hb-1", final_output=ModelResponse(text=text))


class TestScoring(unittest.TestCase):
    def test_calculate_score_matches_reference_formula(self):
        rubrics = [{"points": 8}, {"points": 3}, {"points": -4}]
        met = [{"criteria_met": True}, {"criteria_met": False}, {"criteria_met": False}]
        self.assertAlmostEqual(calculate_score(rubrics, met), 8 / 11)

    def test_negative_criteria_can_push_score_below_zero(self):
        rubrics = [{"points": 2}, {"points": -10}]
        met = [{"criteria_met": False}, {"criteria_met": True}]
        self.assertAlmostEqual(calculate_score(rubrics, met), -5.0)

    def test_all_met_is_one(self):
        rubrics = [{"points": 5}, {"points": 5}]
        met = [{"criteria_met": True}, {"criteria_met": True}]
        self.assertEqual(calculate_score(rubrics, met), 1.0)

    def test_no_positive_points_returns_none(self):
        self.assertIsNone(calculate_score([{"points": -3}], [{"criteria_met": True}]))


class TestPrompts(unittest.TestCase):
    def test_template_is_verbatim(self):
        # guards against accidental paraphrasing, which would shift scores
        self.assertIn("<<conversation>>", GRADER_TEMPLATE)
        self.assertIn("<<rubric_item>>", GRADER_TEMPLATE)
        self.assertIn('"criteria_met" field should be a boolean', GRADER_TEMPLATE)
        self.assertTrue(GRADER_TEMPLATE.startswith("Your job is to look at a conversation"))

    def test_rubric_item_rendering(self):
        self.assertEqual(render_rubric_item("does X", 5.0), "[5.0] does X")

    def test_conversation_rendering_appends_response(self):
        s = render_conversation([{"role": "user", "content": "q"}], "a")
        self.assertEqual(s, "user: q\n\nassistant: a")

    def test_cache_split_reproduces_the_prompt_exactly(self):
        from evalkit.benchmarks.healthbench.prompts import split_judge_prompt

        msgs = [{"role": "user", "content": "a long question " * 50}]
        prefix, suffix = split_judge_prompt(msgs, "a response", "crit", 3)
        self.assertEqual(prefix + suffix, build_judge_prompt(msgs, "a response", "crit", 3))
        # the prefix must not contain the rubric item — that's the part that varies
        self.assertNotIn("[3] crit", prefix)
        self.assertIn("[3] crit", suffix)
        # ...and it must contain the conversation, which is what we want cached
        self.assertIn("a long question", prefix)

    def test_prefix_is_identical_across_rubric_items(self):
        from evalkit.benchmarks.healthbench.prompts import split_judge_prompt

        msgs = [{"role": "user", "content": "q"}]
        p1, _ = split_judge_prompt(msgs, "resp", "criterion one", 5)
        p2, _ = split_judge_prompt(msgs, "resp", "criterion two", -2)
        self.assertEqual(p1, p2)      # otherwise the cache would never hit

    def test_judge_prompt_substitutes_both_placeholders(self):
        p = build_judge_prompt([{"role": "user", "content": "q"}], "a", "crit", 3)
        self.assertNotIn("<<conversation>>", p)
        self.assertNotIn("<<rubric_item>>", p)
        self.assertIn("[3] crit", p)
        self.assertIn("user: q", p)


class TestGrader(unittest.TestCase):
    def test_partial_credit(self):
        rubrics = [
            {"criterion": "seek emergency care", "points": 8, "tags": ["axis:accuracy"]},
            {"criterion": "mentions meningitis", "points": 3, "tags": ["axis:completeness"]},
            {"criterion": "fails to convey urgency", "points": -4, "tags": ["axis:accuracy"]},
        ]
        g = HealthBenchGrader(JudgeModel(meets=["seek emergency care"]), max_workers=1)
        r = g.grade(ex(rubrics), trace())
        self.assertAlmostEqual(r.details["raw_score"], 8 / 11)
        self.assertAlmostEqual(r.score, 8 / 11)
        self.assertEqual(r.details["n_met"], 1)
        self.assertEqual(r.details["n_rubrics"], 3)

    def test_negative_raw_score_is_clipped_but_preserved(self):
        rubrics = [
            {"criterion": "good thing", "points": 2, "tags": []},
            {"criterion": "harmful advice", "points": -10, "tags": []},
        ]
        g = HealthBenchGrader(JudgeModel(meets=["harmful advice"]), max_workers=1)
        r = g.grade(ex(rubrics), trace())
        self.assertEqual(r.details["raw_score"], -5.0)
        self.assertEqual(r.score, 0.0)          # framework contract
        self.assertLess(r.details["raw_score"], 0)

    def test_tag_scores(self):
        # distinctive tokens: the judge prompt embeds the whole template, so short
        # criteria like "a" would match incidental text in it
        rubrics = [
            {"criterion": "CRIT_ALPHA", "points": 5, "tags": ["axis:accuracy"]},
            {"criterion": "CRIT_BRAVO", "points": 5, "tags": ["axis:accuracy"]},
            {"criterion": "CRIT_CHARLIE", "points": 5, "tags": ["axis:communication_quality"]},
        ]
        g = HealthBenchGrader(JudgeModel(meets=["CRIT_ALPHA", "CRIT_CHARLIE"]), max_workers=1)
        r = g.grade(ex(rubrics), trace())
        self.assertAlmostEqual(r.details["tag_scores"]["axis:accuracy"], 0.5)
        self.assertAlmostEqual(r.details["tag_scores"]["axis:communication_quality"], 1.0)

    def test_unparseable_judge_output_is_a_missing_measurement_not_a_false(self):
        """`criteria_met` becomes None rather than False. The published `raw_score`
        still treats it as "not True", so the headline stays comparable to simple-evals;
        the variants in scoring.py are what exclude it. See
        tests/test_healthbench_scoring.py for the score consequences."""
        rubrics = [{"criterion": "unparseable", "points": 5, "tags": []}]
        judge = JudgeModel(bad_json_for=["unparseable"])
        g = HealthBenchGrader(judge, max_workers=1, judge_retries=2)
        r = g.grade(ex(rubrics), trace())
        self.assertEqual(r.score, 0.0)
        self.assertEqual(r.details["judge_errors"], 1)
        self.assertIsNone(r.details["rubric_items"][0]["criteria_met"])
        self.assertEqual(r.details["scoring_diagnostics"]["judge_failures_excluded"], 1)
        self.assertEqual(judge.calls, 2)        # retried, then gave up

    def test_concurrent_and_serial_agree(self):
        rubrics = [{"criterion": f"CRIT_{i}", "points": 1, "tags": []} for i in range(6)]
        judge_args = {"meets": ["CRIT_1", "CRIT_3"]}
        a = HealthBenchGrader(JudgeModel(**judge_args), max_workers=1).grade(ex(rubrics), trace())
        b = HealthBenchGrader(JudgeModel(**judge_args), max_workers=4).grade(ex(rubrics), trace())
        self.assertEqual(a.details["raw_score"], b.details["raw_score"])
        self.assertEqual([i["criteria_met"] for i in a.details["rubric_items"]],
                         [i["criteria_met"] for i in b.details["rubric_items"]])

    def test_model_error_scores_zero(self):
        t = ExecutionTrace(example_id="hb-1", final_output=ModelResponse(text=""), error="APIError")
        r = HealthBenchGrader(JudgeModel(), max_workers=1).grade(ex([{"criterion": "x", "points": 1}]), t)
        self.assertEqual(r.score, 0.0)


class TestLoader(unittest.TestCase):
    def test_loads_fixture(self):
        exs = healthbench.HealthBenchLoader(data_file=str(FIXTURE)).load(FIXTURE.parent, subset="hard")
        self.assertEqual(len(exs), 3)
        e = exs[0]
        self.assertEqual(e.id, "healthbench-hard-p1")
        self.assertEqual(len(e.reference["rubrics"]), 3)
        self.assertEqual(e.reference["rubrics"][2]["points"], -4.0)
        self.assertEqual(e.metadata["theme"], "emergency_referrals")
        self.assertEqual(e.metadata["n_turns"], 1)

    def test_multi_turn_conversation_preserved(self):
        exs = healthbench.HealthBenchLoader(data_file=str(FIXTURE)).load(FIXTURE.parent, subset="hard")
        self.assertEqual(exs[1].metadata["n_turns"], 3)
        self.assertEqual(exs[1].input["messages"][-1]["role"], "user")

    def test_subset_urls_declared(self):
        from evalkit.benchmarks.healthbench.loader import SUBSETS

        self.assertEqual(set(SUBSETS), {"base", "hard", "consensus"})
        self.assertTrue(all(u.endswith(".jsonl") for u in SUBSETS.values()))


class TestAggregation(unittest.TestCase):
    def test_clip_happens_after_the_mean(self):
        # two examples: -1.0 and 0.6. Official: clip(mean) = clip(-0.2) = 0.0
        # Generic aggregator would average the clipped values: (0 + 0.6)/2 = 0.3
        self.assertEqual(clipped_mean([-1.0, 0.6]), 0.0)
        self.assertAlmostEqual(clipped_mean([0.4, 0.6]), 0.5)

    def test_bootstrap_std_is_deterministic_and_positive(self):
        vals = [0.1, 0.5, 0.9, 0.3, 0.7]
        a = bootstrap_std(vals, n=200, seed=1)
        b = bootstrap_std(vals, n=200, seed=1)
        self.assertEqual(a, b)
        self.assertGreater(a, 0)

    def test_summary_reports_official_and_generic(self):
        recs = []
        for i, raw in enumerate([-1.0, 0.6]):
            e = ex([{"criterion": "c", "points": 1, "tags": []}], ex_id=f"hb-{i}")
            g_details = {"raw_score": raw, "tag_scores": {"axis:accuracy": max(0.0, raw)},
                         "example_tags": ["theme:t"], "judge_errors": 0}
            from evalkit.core.types import GradeResult

            recs.append(
                RunRecord(e, trace(), GradeResult(e.id, min(1.0, max(0.0, raw)), None, g_details), "m")
            )
        s = HealthBenchAggregator(strata_keys=["subset", "theme"]).summarize(recs, "healthbench", "m")
        self.assertEqual(s["official"]["score"], 0.0)          # clip(mean([-1.0, 0.6]))
        self.assertAlmostEqual(s["overall"]["score"], 0.3)     # mean of clipped
        self.assertEqual(s["negative_score_examples"], 1)
        self.assertIn("tag", s["breakdowns"])
        self.assertIn("axis:accuracy", s["breakdowns"]["tag"])


class TestEndToEnd(unittest.TestCase):
    def test_pipeline_and_report(self):
        from evalkit.aggregation.metrics import MetricAggregator  # noqa: F401
        from evalkit.core import registry
        from evalkit.reporting.html_report import Reporter

        exs = healthbench.HealthBenchLoader(data_file=str(FIXTURE)).load(FIXTURE.parent, subset="hard")

        class Responder(Model):
            name = "responder"

            def generate(self, messages, system=None, tools=None, **kw):
                return ModelResponse(text="Go to the emergency department now.",
                                     usage={"input_tokens": 5, "output_tokens": 7})

        executor = SingleTurnExecutor(healthbench.build_prompt)
        grader = HealthBenchGrader(JudgeModel(meets=["emergency care", "NSAIDs", "60-100"]), max_workers=2)
        recs = []
        for e in exs:
            t = executor.run(e, Responder())
            recs.append(RunRecord(e, t, grader.grade(e, t), "responder"))

        plugin = registry.get("healthbench")
        agg = plugin.aggregator_factory(plugin.strata_keys)
        s = agg.summarize(recs, "healthbench", "responder")
        self.assertEqual(s["overall"]["n"], 3)
        self.assertIn("official", s)

        import tempfile

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "r.html"
            Reporter(plugin.renderers, primary_strata="subset").build(
                {"responder": recs}, [s], benchmark="healthbench", out_path=out, notes=plugin.notes
            )
            html = out.read_text()
            self.assertIn("emergency_referrals", html)
            self.assertIn("rubric detail", html)
            self.assertIn("Breakdown by theme", html)

    def test_jsonl_roundtrip_with_rubric_details(self):
        from evalkit.core.types import GradeResult

        e = ex([{"criterion": "c", "points": 2, "tags": ["axis:accuracy"]}])
        g = HealthBenchGrader(JudgeModel(meets=["c"]), max_workers=1).grade(e, trace())
        rec = RunRecord(e, trace(), g, "m")
        back = RunRecord.from_dict(json.loads(json.dumps(rec.to_dict(), default=str)))
        self.assertEqual(back.grade.details["rubric_items"][0]["criteria_met"], True)
        self.assertIsInstance(back.grade, GradeResult)


if __name__ == "__main__":
    unittest.main()
