"""Offline tests for the OpenAI-compatible adapter (Gemini / GPT judges).

No network, no API key, no SDK. A stub session stands in for `requests.Session`, so
every branch that would otherwise only be exercised by spending money is covered here.

The cases that matter are the ones that would corrupt a score silently:
  * a safety refusal must not become a judgement,
  * thinking must actually be off, and provably so,
  * cached prompt tokens must not be billed twice,
  * an unknown Gemini name must not inherit a Claude price.
"""

from __future__ import annotations

import json
import unittest

# `evalkit.core.config` needs pydantic, which `pip install -e ".[dev]"` provides. Skip
# rather than error if someone runs the suite in a bare interpreter — an import error at
# collection time looks like a broken test, and this one is only a missing dependency.
try:
    import pydantic  # noqa: F401
except ImportError:  # pragma: no cover
    raise unittest.SkipTest("pydantic not installed — pip install -e \".[dev]\"")

from evalkit.core.config import ModelConfig
from evalkit.core.pricing import CostTracker, price_for
from evalkit.models.claude import build_model
from evalkit.models.openai_compat import ContentFiltered, OpenAICompatModel, TransientAPIError


class StubResponse:
    def __init__(self, payload, status_code=200):
        self.status_code = status_code
        self._payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload)

    def json(self):
        if isinstance(self._payload, str):
            raise ValueError("not json")
        return self._payload


class StubSession:
    """Records requests and replays a scripted list of responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def post(self, url, headers=None, json=None, timeout=None):  # noqa: A002
        self.requests.append({"url": url, "headers": headers, "json": json})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def completion(text="ok", prompt_tokens=100, completion_tokens=20,
               reasoning_tokens=0, cached_tokens=0, finish_reason="stop"):
    return StubResponse({
        "choices": [{"message": {"content": text}, "finish_reason": finish_reason}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
            "prompt_tokens_details": {"cached_tokens": cached_tokens},
        },
    })


def make_model(session, **kw):
    kw.setdefault("name", "gemini-3.5-flash-lite")
    kw.setdefault("base_url", "https://example.invalid/v1beta/openai/")
    kw.setdefault("api_key", "test-key")
    return OpenAICompatModel(session=session, **kw)


class TestRequestShape(unittest.TestCase):
    def test_system_prompt_becomes_first_message(self):
        s = StubSession([completion()])
        make_model(s).generate([{"role": "user", "content": "hi"}], system="be terse")
        msgs = s.requests[0]["json"]["messages"]
        self.assertEqual(msgs[0], {"role": "system", "content": "be terse"})
        self.assertEqual(msgs[1], {"role": "user", "content": "hi"})

    def test_cache_control_blocks_are_flattened_to_text(self):
        """Anthropic prompt-caching blocks have no equivalent here; they must not be
        posted as raw dicts, which the endpoint would reject."""
        s = StubSession([completion()])
        content = [
            {"type": "text", "text": "prefix ", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "suffix"},
        ]
        make_model(s).generate([{"role": "user", "content": content}])
        self.assertEqual(s.requests[0]["json"]["messages"][0]["content"], "prefix suffix")

    def test_endpoint_is_joined_without_double_slash(self):
        s = StubSession([completion()])
        make_model(s, base_url="https://example.invalid/v1/").generate([{"role": "user", "content": "x"}])
        self.assertEqual(s.requests[0]["url"], "https://example.invalid/v1/chat/completions")

    def test_missing_api_key_fails_loudly(self):
        with self.assertRaises(RuntimeError):
            OpenAICompatModel(name="gemini-3.5-flash", base_url="https://x.invalid/",
                              api_key=None, api_key_env="NO_SUCH_KEY_ENV_VAR_12345")


class TestThinkingIsOff(unittest.TestCase):
    def test_reasoning_effort_defaults_to_none(self):
        s = StubSession([completion()])
        make_model(s).generate([{"role": "user", "content": "x"}])
        self.assertEqual(s.requests[0]["json"]["reasoning_effort"], "none")

    def test_reasoning_tokens_are_recorded(self):
        """The knob is only worth having if you can check it stuck. A judge run whose
        reasoning_tokens are non-zero has silently blown its cost estimate."""
        s = StubSession([completion(reasoning_tokens=1500)])
        resp = make_model(s).generate([{"role": "user", "content": "x"}])
        self.assertEqual(resp.usage["reasoning_tokens"], 1500)

    def test_model_that_cannot_disable_thinking_steps_up_one_rung(self):
        """Gemini 3.x and 2.5 Pro reject reasoning_effort="none" outright. The run must
        continue at the lowest accepted setting rather than dying on every call."""
        s = StubSession([
            StubResponse("reasoning_effort: none is not supported for this model", status_code=400),
            completion(text="graded"),
        ])
        resp = make_model(s, name="gemini-3.1-pro").generate([{"role": "user", "content": "x"}])
        self.assertEqual(resp.text, "graded")
        self.assertEqual(s.requests[0]["json"]["reasoning_effort"], "none")
        self.assertEqual(s.requests[1]["json"]["reasoning_effort"], "minimal")

    def test_a_real_bad_request_is_not_mistaken_for_a_reasoning_rejection(self):
        s = StubSession([StubResponse("model not found", status_code=400)])
        with self.assertRaises(ValueError):
            make_model(s).generate([{"role": "user", "content": "x"}])


class TestRefusals(unittest.TestCase):
    def test_content_filter_finish_reason_sets_error_not_empty_text(self):
        s = StubSession([completion(text="", finish_reason="content_filter")])
        resp = make_model(s).generate([{"role": "user", "content": "x"}])
        self.assertIsNone(resp.text)
        self.assertTrue(resp.error.startswith("content_filtered"))

    def test_safety_400_is_a_refusal_not_a_crash(self):
        s = StubSession([StubResponse('{"error":{"message":"blocked by safety settings"}}',
                                      status_code=400)])
        m = make_model(s)
        resp = m.generate([{"role": "user", "content": "x"}])
        self.assertTrue(resp.error.startswith("content_filtered"))
        self.assertEqual(m.total_usage["refusals"], 1)

    def test_refusals_are_counted_separately(self):
        s = StubSession([completion(text="", finish_reason="content_filter")])
        m = make_model(s)
        m.generate([{"role": "user", "content": "x"}])
        self.assertEqual(m.total_usage["refusals"], 1)

    def test_empty_completion_without_filter_is_an_error_but_not_a_refusal(self):
        s = StubSession([completion(text="", finish_reason="length")])
        m = make_model(s)
        resp = m.generate([{"role": "user", "content": "x"}])
        self.assertIn("empty completion", resp.error)
        self.assertEqual(m.total_usage["refusals"], 0)


class TestCostAccounting(unittest.TestCase):
    def test_cached_prompt_tokens_are_not_billed_as_fresh_input(self):
        s = StubSession([completion(prompt_tokens=1000, cached_tokens=800)])
        resp = make_model(s).generate([{"role": "user", "content": "x"}])
        self.assertEqual(resp.usage["input_tokens"], 200)
        self.assertEqual(resp.usage["cache_read_input_tokens"], 800)

    def test_spend_accumulates_on_the_shared_tracker(self):
        tracker = CostTracker()
        s = StubSession([completion(prompt_tokens=1_000_000, completion_tokens=1_000_000)])
        make_model(s, cost_tracker=tracker).generate([{"role": "user", "content": "x"}])
        # gemini-3.5-flash-lite: $0.30 input + $2.50 output per MTok
        self.assertAlmostEqual(tracker.total_usd, 2.80, places=4)

    def test_budget_guard_blocks_before_spending(self):
        tracker = CostTracker(max_spend_usd=0.0)
        s = StubSession([completion()])
        from evalkit.core.pricing import BudgetExceeded

        with self.assertRaises(BudgetExceeded):
            make_model(s, cost_tracker=tracker).generate([{"role": "user", "content": "x"}])
        self.assertEqual(s.requests, [])


class TestPricing(unittest.TestCase):
    def test_known_gemini_models_resolve(self):
        self.assertAlmostEqual(price_for("gemini-3.5-flash-lite").output, 2.50)
        self.assertAlmostEqual(price_for("gemini-3-flash-preview").output, 3.00)

    def test_unknown_gemini_name_does_not_inherit_a_claude_price(self):
        """Falling back to Sonnet would over-report a free-tier run by ~10x and could
        trip a budget guard on a run that costs nothing."""
        p = price_for("gemini-9-something-unreleased")
        self.assertLess(p.output, 10.0)
        self.assertNotEqual(p, price_for("claude-sonnet-4-5"))

    def test_claude_prices_are_unchanged(self):
        self.assertAlmostEqual(price_for("claude-haiku-4-5-20251001").input, 1.0)
        self.assertAlmostEqual(price_for("claude-sonnet-5").output, 10.0)


class TestRetries(unittest.TestCase):
    def test_429_is_retried_then_succeeds(self):
        s = StubSession([StubResponse("rate limited", status_code=429), completion(text="ok")])
        resp = make_model(s, max_retries=3, retry_wait_initial=0).generate(
            [{"role": "user", "content": "x"}]
        )
        self.assertEqual(resp.text, "ok")
        self.assertEqual(len(s.requests), 2)

    def test_connection_error_is_retried(self):
        import requests as _requests

        s = StubSession([_requests.ConnectionError("boom"), completion(text="ok")])
        resp = make_model(s, max_retries=3, retry_wait_initial=0).generate(
            [{"role": "user", "content": "x"}]
        )
        self.assertEqual(resp.text, "ok")

    def test_retries_are_capped(self):
        s = StubSession([StubResponse("rate limited", status_code=429)] * 10)
        with self.assertRaises(TransientAPIError):
            make_model(s, max_retries=3, retry_wait_initial=0).generate(
                [{"role": "user", "content": "x"}]
            )
        self.assertEqual(len(s.requests), 3)

    def test_refusal_is_never_retried(self):
        s = StubSession([StubResponse("blocked for safety", status_code=400)])
        make_model(s, max_retries=5, retry_wait_initial=0).generate(
            [{"role": "user", "content": "x"}]
        )
        self.assertEqual(len(s.requests), 1)


class TestConfigAndFactory(unittest.TestCase):
    def test_default_provider_is_anthropic_so_existing_configs_are_unchanged(self):
        cfg = ModelConfig(name="claude-haiku-4-5-20251001")
        self.assertEqual(cfg.provider, "anthropic")
        self.assertEqual(cfg.api_key_env, "ANTHROPIC_API_KEY")
        self.assertFalse(cfg.uses_openai_compat)

    def test_gemini_provider_fills_in_key_env_and_base_url(self):
        cfg = ModelConfig(name="gemini-3.5-flash-lite", provider="gemini")
        self.assertEqual(cfg.api_key_env, "GEMINI_API_KEY")
        self.assertIn("generativelanguage.googleapis.com", cfg.base_url)
        self.assertTrue(cfg.uses_openai_compat)

    def test_explicit_values_are_not_overwritten(self):
        cfg = ModelConfig(name="gemini-3.5-flash", provider="gemini",
                          api_key_env="MY_KEY", base_url="https://proxy.invalid/v1/")
        self.assertEqual(cfg.api_key_env, "MY_KEY")
        self.assertEqual(cfg.base_url, "https://proxy.invalid/v1/")

    def test_build_model_dispatches_to_the_compat_adapter(self):
        import os

        os.environ["GEMINI_API_KEY"] = "test-key"
        try:
            cfg = ModelConfig(name="gemini-3.5-flash-lite", provider="gemini")
            m = build_model(cfg)
            self.assertIsInstance(m, OpenAICompatModel)
            self.assertEqual(m.reasoning_effort, "none")
        finally:
            os.environ.pop("GEMINI_API_KEY", None)


class TestGraderRefusalHandling(unittest.TestCase):
    """A refused rubric item must be a missing measurement, not a False."""

    def _grader_with(self, model):
        from evalkit.benchmarks.healthbench.grader import HealthBenchGrader

        return HealthBenchGrader(model, max_workers=1, judge_retries=3, prompt_caching=False)

    def test_refusal_yields_criteria_met_none_and_does_not_retry(self):
        from evalkit.core.types import ModelResponse

        calls = []

        class RefusingJudge:
            name = "gemini-3.5-flash-lite"

            def generate(self, messages, system=None, tools=None, **kw):
                calls.append(kw.get("example_id"))
                return ModelResponse(text=None, error="content_filtered: finish_reason=content_filter")

        g = self._grader_with(RefusingJudge())
        out = g._grade_rubric_item([{"role": "user", "content": "q"}], "answer",
                                   {"criterion": "c", "points": 5}, "ex#rubric0")
        self.assertIsNone(out["criteria_met"])
        self.assertTrue(out["judge_refused"])
        self.assertEqual(len(calls), 1, "a deterministic refusal must not be retried")

    def test_unparseable_reply_still_retries_and_is_not_a_refusal(self):
        from evalkit.core.types import ModelResponse

        calls = []

        class BabblingJudge:
            name = "gemini-3.5-flash-lite"

            def generate(self, messages, system=None, tools=None, **kw):
                calls.append(1)
                return ModelResponse(text="not json at all")

        g = self._grader_with(BabblingJudge())
        out = g._grade_rubric_item([{"role": "user", "content": "q"}], "answer",
                                   {"criterion": "c", "points": 5}, "ex#rubric0")
        self.assertIsNone(out["criteria_met"])
        self.assertNotIn("judge_refused", out)
        self.assertEqual(len(calls), 3)


class TestHealthReporting(unittest.TestCase):
    def test_refusal_rate_is_reported(self):
        from evalkit.core.health import check_call_health

        class T:
            error = None
            final_text = "answer"
            final_output = None

        class G:
            details = {"n_rubrics": 10, "judge_errors": 4, "judge_refusals": 3}

        class R:
            trace = T()
            grade = G()

        h = check_call_health([R()], [object()])
        self.assertEqual(h["judge_refusals"], 3)
        self.assertAlmostEqual(h["judge_refusal_rate"], 0.3)


if __name__ == "__main__":
    unittest.main()
