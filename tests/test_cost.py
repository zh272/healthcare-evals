"""Pricing, prompt-cache block construction, budget guard, and cost estimation."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.core.caching import blocks_to_text, cached_blocks  # noqa: E402
from evalkit.core.pricing import (  # noqa: E402
    BudgetExceeded,
    CostTracker,
    estimate_tokens,
    price_for,
)

try:  # RunConfig needs pydantic; the pricing/caching tests above do not
    from evalkit.core.config import RunConfig  # noqa: F401

    HAS_PYDANTIC = True
except ImportError:  # pragma: no cover
    HAS_PYDANTIC = False

needs_pydantic = unittest.skipUnless(HAS_PYDANTIC, "pydantic not installed")


class TestPricing(unittest.TestCase):
    def test_known_models(self):
        self.assertEqual(price_for("claude-sonnet-4-5").input, 3.0)
        self.assertEqual(price_for("claude-sonnet-4-5").output, 15.0)
        self.assertEqual(price_for("claude-haiku-4-5-20251001").input, 1.0)
        self.assertEqual(price_for("claude-opus-5").output, 25.0)
        self.assertEqual(price_for("claude-sonnet-5").input, 2.0)   # introductory

    def test_longest_prefix_wins(self):
        # "claude-sonnet-4-5-..." must not resolve to "claude-sonnet-4"
        self.assertEqual(price_for("claude-sonnet-4-5-20250929").input, 3.0)

    def test_unknown_model_falls_back(self):
        self.assertEqual(price_for("some-future-model").input, 3.0)

    def test_overrides(self):
        p = price_for("claude-sonnet-4-5", {"claude-sonnet-4-5": {"input": 1.5, "output": 7.5}})
        self.assertEqual((p.input, p.output), (1.5, 7.5))
        self.assertEqual(p.cache_read, 0.30)     # untouched keys keep defaults

    def test_cost_arithmetic(self):
        p = price_for("claude-sonnet-4-5")
        cost = p.cost({"input_tokens": 1_000_000, "output_tokens": 1_000_000})
        self.assertAlmostEqual(cost, 18.0)

    def test_cache_reads_are_a_tenth_of_input(self):
        p = price_for("claude-sonnet-4-5")
        uncached = p.cost({"input_tokens": 1_000_000})
        cached = p.cost({"cache_read_input_tokens": 1_000_000})
        self.assertAlmostEqual(cached, uncached * 0.1)
        written = p.cost({"cache_creation_input_tokens": 1_000_000})
        self.assertAlmostEqual(written, uncached * 1.25)

    def test_batch_discount_is_half(self):
        p = price_for("claude-sonnet-4-5")
        full = p.cost({"input_tokens": 1_000_000, "output_tokens": 1_000_000})
        batch = p.cost({"input_tokens": 1_000_000, "output_tokens": 1_000_000}, batch_discount=True)
        self.assertAlmostEqual(batch, full / 2)


class TestCachedBlocks(unittest.TestCase):
    def test_split_preserves_the_prompt_exactly(self):
        prefix, suffix = "A" * 8000, "B" * 100
        blocks = cached_blocks(prefix, suffix, "claude-sonnet-4-5")
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks_to_text(blocks), prefix + suffix)
        self.assertEqual(blocks[0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("cache_control", blocks[1])

    def test_short_prefix_is_not_split(self):
        blocks = cached_blocks("short", "tail", "claude-sonnet-4-5")
        self.assertEqual(len(blocks), 1)
        self.assertNotIn("cache_control", blocks[0])
        self.assertEqual(blocks_to_text(blocks), "shorttail")

    def test_haiku_has_a_higher_threshold(self):
        prefix = "A" * 5000        # ~1250 tokens: over Sonnet's 1024, under Haiku's 2048
        self.assertEqual(len(cached_blocks(prefix, "x", "claude-sonnet-4-5")), 2)
        self.assertEqual(len(cached_blocks(prefix, "x", "claude-haiku-4-5")), 1)

    def test_blocks_to_text_handles_plain_strings(self):
        self.assertEqual(blocks_to_text("plain"), "plain")


class TestBudgetGuard(unittest.TestCase):
    def test_tracks_and_trips(self):
        t = CostTracker(max_spend_usd=0.01)
        p = price_for("claude-sonnet-4-5")
        t.check()                                     # under budget, no raise
        t.add("claude-sonnet-4-5", {"input_tokens": 1_000_000}, p)   # $3
        with self.assertRaises(BudgetExceeded):
            t.check()
        self.assertTrue(t.tripped)

    def test_no_cap_never_trips(self):
        t = CostTracker()
        t.add("m", {"input_tokens": 10_000_000}, price_for("claude-opus-5"))
        t.check()

    def test_summary_shape(self):
        t = CostTracker(max_spend_usd=5.0)
        p = price_for("claude-haiku-4-5")
        t.add("claude-haiku-4-5", {"input_tokens": 1000, "output_tokens": 500}, p)
        t.add("claude-haiku-4-5", {"cache_read_input_tokens": 2000}, p)
        s = t.summary()
        self.assertEqual(s["by_model"]["claude-haiku-4-5"]["calls"], 2)
        self.assertEqual(s["by_model"]["claude-haiku-4-5"]["cache_read_input_tokens"], 2000)
        self.assertGreater(s["total_usd"], 0)
        self.assertFalse(s["budget_exhausted"])

    def test_shared_tracker_pools_model_and_judge_spend(self):
        t = CostTracker(max_spend_usd=1.0)
        p = price_for("claude-sonnet-4-5")
        t.add("model-under-test", {"input_tokens": 100_000}, p)   # $0.30
        t.add("judge", {"input_tokens": 100_000}, p)              # $0.30
        self.assertAlmostEqual(t.total_usd, 0.60, places=4)
        t.check()                                                  # still under $1


@needs_pydantic
class TestEstimation(unittest.TestCase):
    def test_token_estimate_is_roughly_four_chars(self):
        self.assertEqual(estimate_tokens("a" * 400), 100)
        self.assertEqual(estimate_tokens(""), 1)

    def test_medcalc_estimate_runs_and_is_positive(self):
        from evalkit.benchmarks import medcalcbench  # noqa: F401
        from evalkit.core.config import ModelConfig, RunConfig
        from evalkit.estimate import estimate_run, format_estimate

        fixture = Path(__file__).parent / "fixtures" / "medcalc_sample.csv"
        cfg = RunConfig(
            benchmark="medcalcbench",
            models_under_test=[ModelConfig(name="claude-sonnet-4-5")],
            loader_options={"data_file": str(fixture)},
        )
        examples = medcalcbench.MedCalcBenchLoader(data_file=str(fixture)).load(fixture.parent)
        est = estimate_run(cfg, examples)
        self.assertEqual(est["examples"], 8)
        self.assertGreater(est["total_usd"], 0)
        self.assertAlmostEqual(est["total_usd_with_batch_api"], est["total_usd"] / 2, places=2)
        self.assertIn("projected total", format_estimate(est))

    def test_healthbench_estimate_includes_judge_line(self):
        from evalkit.benchmarks import healthbench  # noqa: F401
        from evalkit.core.config import GraderConfig, ModelConfig, RunConfig
        from evalkit.estimate import estimate_run

        fixture = Path(__file__).parent / "fixtures" / "healthbench_sample.jsonl"
        cfg = RunConfig(
            benchmark="healthbench",
            models_under_test=[ModelConfig(name="claude-sonnet-4-5")],
            grader=GraderConfig(type="llm_judge", model=ModelConfig(name="claude-haiku-4-5")),
            loader_options={"data_file": str(fixture)},
        )
        examples = healthbench.HealthBenchLoader(data_file=str(fixture)).load(
            fixture.parent, subset="hard"
        )
        est = estimate_run(cfg, examples)
        roles = [ln["role"] for ln in est["lines"]]
        self.assertIn("judge", roles)
        judge = [ln for ln in est["lines"] if ln["role"] == "judge"][0]
        self.assertGreater(judge["calls"], len(examples))   # one call per rubric item

    def test_caching_lowers_the_judge_estimate(self):
        from evalkit.benchmarks import healthbench  # noqa: F401
        from evalkit.core.config import GraderConfig, ModelConfig, RunConfig
        from evalkit.estimate import estimate_run

        fixture = Path(__file__).parent / "fixtures" / "healthbench_sample.jsonl"
        examples = healthbench.HealthBenchLoader(data_file=str(fixture)).load(
            fixture.parent, subset="hard"
        )

        def cost(caching):
            cfg = RunConfig(
                benchmark="healthbench",
                models_under_test=[ModelConfig(name="claude-sonnet-4-5")],
                grader=GraderConfig(type="llm_judge", model=ModelConfig(name="claude-sonnet-4-5")),
                loader_options={"data_file": str(fixture)},
                prompt_caching=caching,
            )
            est = estimate_run(cfg, examples)
            return [ln for ln in est["lines"] if ln["role"] == "judge"][0]["cost_usd"]

        self.assertLess(cost(True), cost(False))


if __name__ == "__main__":
    unittest.main()
