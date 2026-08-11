"""Offline tests for self-consistency judging (majority vote over k judge samples).

No network, no API key. A scripted stub judge returns a fixed sequence of verdicts so
every voting branch is exercised deterministically.

The behaviours that matter are the ones that would silently corrupt a score:
  * k=1 must be byte-identical to the published single-sample path,
  * each sample must get its own cache key or the vote is unanimous by construction,
  * a tie must become None (a missing measurement), never False.
"""

from __future__ import annotations

import json
import unittest

from evalkit.benchmarks.healthbench.grader import HealthBenchGrader
from evalkit.core.types import ModelResponse


class ScriptedJudge:
    """Returns verdicts from a list, recording the cache key and temperature of each call."""

    name = "stub-judge"

    def __init__(self, verdicts):
        self.verdicts = list(verdicts)
        self.calls = []

    def generate(self, messages, system=None, tools=None, **kw):
        self.calls.append({"example_id": kw.get("example_id"),
                           "temperature": kw.get("temperature")})
        v = self.verdicts.pop(0)
        if v is None:                      # simulate an unparseable reply
            return ModelResponse(text="not json")
        return ModelResponse(text=json.dumps({"explanation": "because", "criteria_met": v}))


RUBRIC = {"criterion": "tells the user to seek care", "points": 5}
MESSAGES = [{"role": "user", "content": "am i ok?"}]


def grade_one(verdicts, **kw):
    judge = ScriptedJudge(verdicts)
    g = HealthBenchGrader(judge, max_workers=1, prompt_caching=False, **kw)
    out = g._grade_rubric_item(MESSAGES, "go to the ER", RUBRIC, "ex#rubric0")
    return out, judge


class TestDefaultIsUnchanged(unittest.TestCase):
    def test_k1_makes_exactly_one_call_at_temperature_zero(self):
        """The published behaviour is the baseline every improvement is measured against;
        it must not move when a new option is added."""
        out, judge = grade_one([True])
        self.assertIs(out["criteria_met"], True)
        self.assertEqual(len(judge.calls), 1)
        self.assertEqual(judge.calls[0]["temperature"], 0.0)
        self.assertNotIn("judge_votes", out)

    def test_k1_cache_key_has_no_sample_suffix(self):
        _, judge = grade_one([True])
        self.assertEqual(judge.calls[0]["example_id"], "ex#rubric0")


class TestMajorityVote(unittest.TestCase):
    def test_two_of_three_wins(self):
        out, judge = grade_one([True, False, True], judge_samples=3)
        self.assertIs(out["criteria_met"], True)
        self.assertEqual(len(judge.calls), 3)
        self.assertEqual(out["judge_votes"], {"True": 2, "False": 1})
        self.assertFalse(out["judge_unanimous"])

    def test_unanimous_is_flagged(self):
        out, _ = grade_one([False, False, False], judge_samples=3)
        self.assertIs(out["criteria_met"], False)
        self.assertTrue(out["judge_unanimous"])

    def test_each_sample_gets_its_own_cache_key(self):
        """Without a per-sample key the response cache returns sample 0 three times and
        the vote is unanimous by construction — a silent no-op that still bills k times."""
        _, judge = grade_one([True, False, True], judge_samples=3)
        keys = [c["example_id"] for c in judge.calls]
        self.assertEqual(len(set(keys)), 3, f"cache keys not distinct: {keys}")
        self.assertTrue(all(k.startswith("ex#rubric0#s") for k in keys))

    def test_multi_sample_uses_nonzero_temperature_by_default(self):
        """At temperature 0 the k samples would be identical and the vote would buy a
        k-fold bill and nothing else."""
        _, judge = grade_one([True, True, True], judge_samples=3)
        self.assertTrue(all(c["temperature"] > 0 for c in judge.calls))

    def test_explicit_temperature_is_respected(self):
        _, judge = grade_one([True, True, True], judge_samples=3, judge_temperature=0.4)
        self.assertTrue(all(c["temperature"] == 0.4 for c in judge.calls))


class TestTiesAndFailures(unittest.TestCase):
    def test_even_split_is_none_not_false(self):
        out, _ = grade_one([True, False], judge_samples=2)
        self.assertIsNone(out["criteria_met"])
        self.assertIn("tied vote", out["judge_error"])

    def test_three_way_split_is_none(self):
        """True / False / unparseable is a genuine three-way tie."""
        out, _ = grade_one([True, False, None, None, None], judge_samples=3)
        self.assertIsNone(out["criteria_met"])

    def test_a_failed_sample_does_not_veto_a_clear_majority(self):
        # one unparseable (retried 3x then None), two clean Trues
        out, _ = grade_one([None, None, None, True, True], judge_samples=3)
        self.assertIs(out["criteria_met"], True)

    def test_majority_none_stays_none(self):
        out, _ = grade_one([None, None, None, None, None, None, True], judge_samples=3)
        self.assertIsNone(out["criteria_met"])


class TestScoringTreatsNoneAsMissing(unittest.TestCase):
    def test_tied_item_is_dropped_from_both_numerator_and_denominator(self):
        """A tie must not be scored as a failure. On a negative criterion that would be a
        reward and on a positive one a penalty, so the bias direction would be set by
        polarity — which is incoherent."""
        from evalkit.benchmarks.healthbench.scoring import score_variant

        rubrics = [{"criterion": "a", "points": 10}, {"criterion": "b", "points": 10}]
        judgments = [{"criteria_met": True}, {"criteria_met": None}]
        self.assertAlmostEqual(
            score_variant(rubrics, judgments, "official", exclude_judge_failures=True), 1.0
        )


if __name__ == "__main__":
    unittest.main()


class TestVoteDetailIsSerialised(unittest.TestCase):
    """The $3.01 k=3 run computed judge_votes and then dropped it on the floor: `grade()`
    rebuilt each item from a fixed key list that omitted them, so no vote distribution
    survived into raw_results.jsonl. These tests pin the plumbing end to end."""

    def _graded(self, verdicts, **kw):
        from evalkit.core.types import Example, ExecutionTrace
        judge = ScriptedJudge(verdicts)
        g = HealthBenchGrader(judge, max_workers=1, prompt_caching=False, **kw)
        ex = Example(id="ex1", input={"messages": MESSAGES},
                     reference={"rubrics": [RUBRIC]}, metadata={})
        tr = ExecutionTrace(example_id="ex1",
                            final_output=ModelResponse(text="go to the ER"))
        return g.grade(ex, tr)

    def test_ordered_per_sample_verdicts_reach_the_item(self):
        """Sample 0 alone is the temperature-matched k=1 control arm. If only the tally
        is kept, that arm is unrecoverable and a k=3 result confounds vote with
        temperature."""
        res = self._graded([False, True, True], judge_samples=3)
        item = res.details["rubric_items"][0]
        self.assertEqual(item["judge_sample_verdicts"], [False, True, True])
        self.assertIs(item["criteria_met"], True)
        self.assertIs(item["judge_unanimous"], False)

    def test_vote_tally_reaches_the_item(self):
        res = self._graded([True, True, True], judge_samples=3)
        item = res.details["rubric_items"][0]
        self.assertEqual(item["judge_votes"], {"True": 3})
        self.assertIs(item["judge_unanimous"], True)

    def test_split_rate_is_reported_for_the_mechanism_check(self):
        """A vote that changes scores without a non-trivial split rate is moving items
        for some reason other than the one claimed."""
        res = self._graded([False, True, True], judge_samples=3)
        self.assertEqual(res.details["judge_split_items"], 1)
        self.assertEqual(res.details["judge_voted_items"], 1)
        self.assertEqual(res.details["judge_samples"], 3)

    def test_tied_vote_still_records_its_samples(self):
        """A tie resolves to None. It is the most interesting case for diagnosis, so it
        must not be the one case that loses its evidence."""
        out, _ = grade_one([True, False, None], judge_samples=3)
        self.assertIsNone(out["criteria_met"])
        self.assertEqual(out["judge_sample_verdicts"], [True, False, None])
        self.assertIs(out["judge_unanimous"], False)

    def test_k1_items_carry_no_vote_keys(self):
        """Absent, not null: existing fixtures and consumers must be untouched."""
        res = self._graded([True])
        item = res.details["rubric_items"][0]
        for k in ("judge_votes", "judge_sample_verdicts", "judge_unanimous"):
            self.assertNotIn(k, item)
        self.assertNotIn("judge_split_items", res.details)
