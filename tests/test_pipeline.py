"""End-to-end pipeline test with no network: fixture CSV -> stub model -> grade -> report.

Also covers the loader, stratified sampling, the response cache, and the aggregator.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.aggregation.metrics import MetricAggregator  # noqa: E402
from evalkit.benchmarks import medcalcbench  # noqa: E402  (registers the plugin)
from evalkit.core import registry  # noqa: E402
from evalkit.core.cache import CachedModel, ResponseCache  # noqa: E402
from evalkit.core.dataloader import stratified_sample  # noqa: E402
from evalkit.core.executor import SingleTurnExecutor  # noqa: E402
from evalkit.core.model import EchoModel, Model  # noqa: E402
from evalkit.core.types import Example, ModelResponse, RunRecord  # noqa: E402
from evalkit.reporting.html_report import Reporter  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "medcalc_sample.csv"


class ScriptedModel(Model):
    """Answers correctly for the ids in `correct`, wrongly otherwise."""

    def __init__(self, name, correct: set[str]):
        self.name = name
        self.correct = correct
        self.calls = 0

    def generate(self, messages, system=None, tools=None, **kw):
        self.calls += 1
        ex_id = kw.get("example_id", "")
        answers = {
            "medcalc-1": "59.95",
            "medcalc-2": "12",
            "medcalc-3": "10/07/2024",
            "medcalc-4": "('10 weeks', '4 days')",
            "medcalc-5": "25.31",
            "medcalc-6": "5",
            "medcalc-7": "135.2",
            "medcalc-8": "Moderate",
        }
        a = answers.get(ex_id, "0") if ex_id in self.correct else "999"
        return ModelResponse(
            text=json.dumps({"step_by_step_thinking": "...", "answer": a}),
            usage={"input_tokens": 10, "output_tokens": 5},
        )


class TestLoader(unittest.TestCase):
    def test_loads_fixture(self):
        loader = medcalcbench.MedCalcBenchLoader(data_file=str(FIXTURE))
        examples = loader.load(FIXTURE.parent)
        self.assertEqual(len(examples), 8)
        by_id = {e.id: e for e in examples}
        self.assertEqual(by_id["medcalc-1"].metadata["answer_type"], "numeric")
        self.assertEqual(by_id["medcalc-3"].metadata["answer_type"], "date")
        self.assertEqual(by_id["medcalc-4"].metadata["answer_type"], "weeks_days")
        self.assertEqual(by_id["medcalc-8"].metadata["answer_type"], "categorical")
        self.assertEqual(by_id["medcalc-1"].reference["lower_limit"], "56.95")
        self.assertIn("66-year-old", by_id["medcalc-1"].input["patient_note"])

    def test_subset_filter(self):
        loader = medcalcbench.MedCalcBenchLoader(data_file=str(FIXTURE))
        got = loader.load(FIXTURE.parent, subset=["risk"])
        self.assertEqual({e.metadata["category"] for e in got}, {"risk"})

    def test_sources_are_declared_and_default_is_verified(self):
        from evalkit.benchmarks.medcalcbench.loader import DEFAULT_SOURCE, SOURCES

        self.assertEqual(DEFAULT_SOURCE, "verified")
        self.assertEqual(SOURCES["verified"]["expected_rows"], 1100)
        self.assertFalse(SOURCES["verified"]["gated"])
        self.assertTrue(SOURCES["v1.0"]["gated"])   # keep the DUA-free constraint visible
        self.assertEqual(medcalcbench.MedCalcBenchLoader().source, "verified")
        with self.assertRaises(ValueError):
            medcalcbench.MedCalcBenchLoader(source="nope")

    def test_row_count_mismatch_warns_but_does_not_raise(self):
        # fixture has 8 rows; with an explicit data_file the check is skipped entirely
        loader = medcalcbench.MedCalcBenchLoader(source="verified", data_file=str(FIXTURE))
        self.assertEqual(len(loader.load(FIXTURE.parent)), 8)

    def test_missing_data_file_raises_clearly(self):
        loader = medcalcbench.MedCalcBenchLoader(data_file="/nope/missing.csv")
        with self.assertRaises(FileNotFoundError):
            loader.load(FIXTURE.parent)

    def test_stratified_sample_is_deterministic_and_covers_strata(self):
        examples = [
            Example(id=f"e{i}", metadata={"category": "a" if i % 3 else "b"}) for i in range(30)
        ]
        s1 = stratified_sample(examples, 9, "category", seed=0)
        s2 = stratified_sample(examples, 9, "category", seed=0)
        self.assertEqual([e.id for e in s1], [e.id for e in s2])
        self.assertEqual(len(s1), 9)
        self.assertEqual({e.metadata["category"] for e in s1}, {"a", "b"})


class TestCache(unittest.TestCase):
    def test_cache_prevents_second_api_call(self):
        with tempfile.TemporaryDirectory() as td:
            cache = ResponseCache(Path(td) / "c.sqlite")
            inner = ScriptedModel("m", correct={"medcalc-1"})
            cached = CachedModel(inner, cache, "medcalcbench")
            msgs = [{"role": "user", "content": "hi"}]
            a = cached.generate(msgs, system="s", example_id="medcalc-1")
            b = cached.generate(msgs, system="s", example_id="medcalc-1")
            self.assertEqual(a.text, b.text)
            self.assertEqual(inner.calls, 1)
            self.assertEqual((cached.hits, cached.misses), (1, 1))
            # different prompt -> different key -> new call
            cached.generate([{"role": "user", "content": "other"}], system="s", example_id="medcalc-1")
            self.assertEqual(inner.calls, 2)
            cache.close()

    def test_errors_are_not_cached(self):
        class Failing(Model):
            name = "f"

            def __init__(self):
                self.calls = 0

            def generate(self, messages, system=None, tools=None, **kw):
                self.calls += 1
                return ModelResponse(error="boom")

        with tempfile.TemporaryDirectory() as td:
            cache = ResponseCache(Path(td) / "c.sqlite")
            inner = Failing()
            cached = CachedModel(inner, cache, "b")
            cached.generate([{"role": "user", "content": "x"}], example_id="1")
            cached.generate([{"role": "user", "content": "x"}], example_id="1")
            self.assertEqual(inner.calls, 2)
            cache.close()


class TestEndToEnd(unittest.TestCase):
    def _run(self, model):
        loader = medcalcbench.MedCalcBenchLoader(data_file=str(FIXTURE))
        examples = loader.load(FIXTURE.parent)
        executor = SingleTurnExecutor(lambda e: medcalcbench.build_prompt(e, "json_cot"))
        grader = medcalcbench.MedCalcBenchGrader(flags={"flagged_calculator_ids": ["71"]})
        records = []
        for e in examples:
            tr = executor.run(e, model)
            records.append(RunRecord(e, tr, grader.grade(e, tr), model.name))
        return records

    def test_scores_and_report(self):
        good = ScriptedModel("model-good", correct={f"medcalc-{i}" for i in range(1, 9)})
        half = ScriptedModel("model-half", correct={f"medcalc-{i}" for i in (1, 2, 3, 4)})
        recs_good, recs_half = self._run(good), self._run(half)

        self.assertTrue(all(r.grade.passed for r in recs_good))
        self.assertEqual(sum(1 for r in recs_half if r.grade.passed), 4)

        agg = MetricAggregator(strata_keys=registry.get("medcalcbench").strata_keys)
        s_good = agg.summarize(recs_good, "medcalcbench", "model-good")
        s_half = agg.summarize(recs_half, "medcalcbench", "model-half")

        self.assertEqual(s_good["overall"]["score"], 1.0)
        self.assertEqual(s_good["overall"]["n"], 8)
        self.assertEqual(s_half["overall"]["score"], 0.5)
        self.assertIn("category", s_half["breakdowns"])
        self.assertEqual(s_half["breakdowns"]["answer_type"]["date"]["score"], 1.0)
        # calculator 71 flagged in this run -> excluded rollup present
        self.assertEqual(s_good["flagged_examples"], 1)
        self.assertEqual(s_good["overall_excluding_flagged"]["n"], 7)
        self.assertEqual(s_good["usage"]["input_tokens"], 80)

        combined = MetricAggregator.combine([s_good, s_half])
        self.assertEqual(combined["matrix"]["medcalcbench"]["model-half"]["score"], 0.5)

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "report.html"
            plugin = registry.get("medcalcbench")
            Reporter(plugin.renderers, primary_strata="category").build(
                {"model-good": recs_good, "model-half": recs_half},
                [s_good, s_half],
                benchmark="medcalcbench",
                out_path=out,
                notes=plugin.notes,
                config_snapshot={"benchmark": "medcalcbench"},
            )
            html = out.read_text(encoding="utf-8")
            self.assertIn("model-good", html)
            self.assertIn("Breakdown by category", html)
            self.assertIn("medcalc-1", html)
            self.assertIn("66-year-old", html)          # input renderer ran
            self.assertIn("Creatinine Clearance", html)  # metadata surfaced
            self.assertGreater(len(html), 5000)

    def test_jsonl_roundtrip(self):
        recs = self._run(ScriptedModel("m", correct={"medcalc-1"}))
        line = json.dumps(recs[0].to_dict(), default=str)
        back = RunRecord.from_dict(json.loads(line))
        self.assertEqual(back.example.id, recs[0].example.id)
        self.assertEqual(back.grade.score, recs[0].grade.score)
        self.assertEqual(back.trace.final_text, recs[0].trace.final_text)

    def test_model_exception_does_not_kill_the_run(self):
        class Boom(Model):
            name = "boom"

            def generate(self, *a, **k):
                raise RuntimeError("network down")

        recs = self._run(Boom())
        self.assertEqual(len(recs), 8)
        self.assertTrue(all(r.grade.score == 0.0 for r in recs))
        self.assertIn("network down", recs[0].trace.error)

    def test_echo_model_dry_run_path(self):
        m = EchoModel(default='{"answer": "0"}')
        m.name = "dry"
        recs = self._run(m)
        self.assertEqual(len(recs), 8)


if __name__ == "__main__":
    unittest.main()
