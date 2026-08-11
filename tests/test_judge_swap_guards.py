"""Guards added after a judge-swap run failed silently. No network, no API key.

The incident: `--judge claude-sonnet-5` returned
`400 invalid_request_error: 'temperature' is deprecated for this model` on all 598 calls.
The run printed `spend $0.0000`, wrote a complete raw_results.jsonl of empty verdicts, and
then died inside the analysis with `TypeError: unsupported operand type(s) for -: 'NoneType'
and 'NoneType'` — an error that says nothing about the cause.

Three separate failures, three fixes, tested here:
  1. the client sent a parameter the model rejects, and had no way to recover;
  2. nothing checked whether judging had actually worked;
  3. the analysis crashed on None instead of reporting the real problem.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.healthbench.aggregation import discordant_pairs  # noqa: E402

try:
    import anthropic  # noqa: F401
    HAVE_SDK = True
except ImportError:
    HAVE_SDK = False


class TestDeprecatedParamRecovery(unittest.TestCase):
    """Match on the API's own message, not on a hardcoded model list — a list goes stale
    silently and fails every call when it does."""

    def setUp(self):
        if not HAVE_SDK:
            self.skipTest("anthropic SDK not installed")
        from evalkit.models.claude import ClaudeModel
        self.M = ClaudeModel

    def _err(self, msg):
        import anthropic

        class FakeBadRequest(anthropic.BadRequestError):
            def __init__(self, m):
                Exception.__init__(self, m)
        return FakeBadRequest(msg)

    def test_identifies_the_real_sonnet_5_error(self):
        err = self._err("Error code: 400 - {'type': 'error', 'error': {'type': "
                        "'invalid_request_error', 'message': '`temperature` is deprecated "
                        "for this model.'}}")
        self.assertEqual(
            self.M._param_rejected_by_model(err, {"temperature": 0.0, "model": "x"}),
            "temperature",
        )

    def test_ignores_errors_that_are_not_about_a_parameter(self):
        err = self._err("Error code: 400 - credit balance is too low")
        self.assertIsNone(self.M._param_rejected_by_model(err, {"temperature": 0.0}))

    def test_does_not_claim_a_parameter_that_was_not_sent(self):
        err = self._err("`top_k` is not supported for this model")
        self.assertIsNone(self.M._param_rejected_by_model(err, {"temperature": 0.0}))

    def test_non_bad_request_errors_are_left_alone(self):
        self.assertIsNone(self.M._param_rejected_by_model(RuntimeError("boom"), {"temperature": 0}))


class TestDiscordantPairsWithMissingScores(unittest.TestCase):
    """A None score means the variant was undefined — usually every judge call for that
    conversation failed. It must not blow up the comparison."""

    def test_none_scores_are_skipped_not_crashed_on(self):
        # usable indices are 0, 2, 3 -> 3 pairs. Only (2,3) flips: a has 0.5 < 0.9 while
        # b has 0.9 > 0.4.
        a = [0.1, None, 0.5, 0.9]
        b = [0.2, None, 0.9, 0.4]
        reordered, pairs = discordant_pairs(a, b)
        self.assertEqual(pairs, 3)
        self.assertEqual(reordered, 1)

    def test_the_missing_conversation_is_dropped_not_treated_as_zero(self):
        """Treating a missing score as 0 would invent orderings that were never measured."""
        a = [0.5, None]
        b = [0.5, None]
        self.assertEqual(discordant_pairs(a, b), (0, 0))

    def test_all_none_yields_no_pairs_rather_than_an_exception(self):
        self.assertEqual(discordant_pairs([None, None], [None, None]), (0, 0))

    def test_unaffected_when_nothing_is_missing(self):
        self.assertEqual(discordant_pairs([1.0, 2.0], [2.0, 1.0]), (1, 1))


class TestJudgingHealthGuard(unittest.TestCase):
    """The run must refuse to report numbers when the judge mostly failed."""

    def setUp(self):
        import importlib.util
        p = Path(__file__).resolve().parents[1] / "scripts" / "curated_subset_experiment.py"
        spec = importlib.util.spec_from_file_location("cse", p)
        self.cse = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cse)

    def _rec(self, n_items, n_errors, err="BadRequestError: 400 `temperature` is deprecated"):
        from evalkit.core.types import Example, ExecutionTrace, GradeResult, RunRecord
        items = [{"criterion": f"c{i}", "points": 5.0,
                  "criteria_met": None if i < n_errors else True,
                  **({"judge_error": err} if i < n_errors else {})}
                 for i in range(n_items)]
        return RunRecord(Example(id="e"), ExecutionTrace(example_id="e"),
                         GradeResult("e", 0.0, None, {"rubric_items": items}), "m")

    class _Tracker:
        total_usd = 0.0

    def test_aborts_when_every_judge_call_failed(self):
        recs = [self._rec(10, 10) for _ in range(3)]
        with self.assertRaises(SystemExit) as cm:
            self.cse._assert_judging_worked(recs, self._Tracker())
        msg = str(cm.exception)
        self.assertIn("ABORTING", msg)
        self.assertIn("temperature", msg)      # the real cause is surfaced
        self.assertIn("$0.0000", msg)

    def test_tolerates_a_small_failure_rate(self):
        recs = [self._rec(100, 5)]
        self.cse._assert_judging_worked(recs, self._Tracker())   # must not raise

    def test_aborts_when_nothing_was_graded(self):
        with self.assertRaises(SystemExit):
            self.cse._assert_judging_worked([], self._Tracker())


if __name__ == "__main__":
    unittest.main()
