"""Tests for the unstated-scoring-convention defect and its treatment condition.

The defect: 242 of the 1,100 MedCalc-Bench Verified rows carry gold labels that can
only be derived by applying conventions the prompt never states -- chiefly that a
finding the patient note does not mention counts as absent rather than unknown.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.ablation.underspec import (  # noqa: E402
    affected,
    assumption_count,
    is_affected,
    survey,
)
from evalkit.benchmarks.medcalcbench.prompts import build_prompt, convention_rules  # noqa: E402
from evalkit.core.types import Example  # noqa: E402


def ex(i: int, explanation: str, calc: str = "PERC Rule") -> Example:
    return Example(
        id=f"medcalc-{i}",
        input={"patient_note": "note", "question": "How many criteria are met?"},
        reference={"answer": "1", "explanation": explanation},
        metadata={
            "calculator_name": calc,
            "category": "risk",
            "output_type": "integer",
            "answer_type": "numeric",
        },
    )


CLEAN = "The patient is 66 years old, so we increment the count to 1."
ASSUMES = (
    "The patient is 66 years old, so we increment the count to 1. "
    "The patient note does not report a status on 'unilateral leg swelling', "
    "so we assume it is absent. The total remains at 1."
)


class TestDetection(unittest.TestCase):
    def test_clean_derivation_is_not_flagged(self):
        self.assertFalse(is_affected(ex(1, CLEAN)))
        self.assertEqual(assumption_count(ex(1, CLEAN)), 0)

    def test_assumption_is_detected(self):
        self.assertTrue(is_affected(ex(1, ASSUMES)))

    def test_assumptions_are_counted_not_just_detected(self):
        # "does not report" and "we assume" are two separate matches
        self.assertEqual(assumption_count(ex(1, ASSUMES)), 2)

    def test_missing_explanation_is_safe(self):
        e = Example(id="x", reference=None, metadata={})
        self.assertEqual(assumption_count(e), 0)
        self.assertFalse(is_affected(e))

    def test_detection_is_case_insensitive(self):
        self.assertTrue(is_affected(ex(1, "The Note Does Not Report hemoptysis.")))

    def test_affected_filters_the_population(self):
        pool = [ex(1, CLEAN), ex(2, ASSUMES), ex(3, CLEAN), ex(4, ASSUMES)]
        self.assertEqual({e.id for e in affected(pool)}, {"medcalc-2", "medcalc-4"})


class TestSurvey(unittest.TestCase):
    def test_survey_reports_share_and_intensity(self):
        pool = [ex(1, CLEAN), ex(2, ASSUMES), ex(3, ASSUMES), ex(4, CLEAN)]
        s = survey(pool)
        self.assertEqual(s["n_total"], 4)
        self.assertEqual(s["n_affected"], 2)
        self.assertAlmostEqual(s["share_affected"], 0.5)
        self.assertAlmostEqual(s["assumptions_per_affected_row"]["mean"], 2.0)

    def test_survey_on_empty_population_does_not_divide_by_zero(self):
        s = survey([])
        self.assertEqual(s["n_affected"], 0)
        self.assertEqual(s["share_affected"], 0.0)


class TestConventionPrompt(unittest.TestCase):
    def test_baseline_is_a_strict_prefix_of_treatment(self):
        # The two conditions must differ by exactly the convention block, or the
        # comparison measures prompt length and phrasing rather than the conventions.
        e = ex(1, ASSUMES)
        _, base = build_prompt(e, "json_cot")
        _, treat = build_prompt(e, "convention")
        base_body = base[0]["content"].rsplit("\n\n", 1)[0]   # drop the format hint
        self.assertTrue(treat[0]["content"].startswith(base_body))

    def test_system_prompt_is_identical_across_conditions(self):
        e = ex(1, ASSUMES)
        self.assertEqual(build_prompt(e, "json_cot")[0], build_prompt(e, "convention")[0])

    def test_treatment_states_both_conventions(self):
        text = build_prompt(ex(1, ASSUMES), "convention")[1][0]["content"]
        self.assertIn("treat it as ABSENT", text)
        self.assertIn("count of risk factors present", text)

    def test_convention_text_leaks_no_answer_or_formula(self):
        # It must supply task specification only. Anything numeric would make this
        # open-book prompting, which is the audit's contribution, not ours.
        rules = convention_rules()
        for leak in ("points for age", ">=50", "score of", "the answer is"):
            self.assertNotIn(leak.lower(), rules.lower())

    def test_format_hint_survives_in_both_conditions(self):
        e = ex(1, ASSUMES)
        hint = "Your final answer should be a number, with no units."
        self.assertIn(hint, build_prompt(e, "json_cot")[1][0]["content"])
        self.assertIn(hint, build_prompt(e, "convention")[1][0]["content"])


if __name__ == "__main__":
    unittest.main()
