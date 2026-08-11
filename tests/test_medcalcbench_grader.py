"""MedCalc-Bench grader unit tests (stdlib only; run with pytest or unittest)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.medcalcbench.grader import (  # noqa: E402
    MedCalcBenchGrader,
    extract_medcalc_answer,
    normalize_categorical,
    parse_date,
    parse_number,
    parse_weeks_days,
)
from evalkit.benchmarks.medcalcbench.loader import infer_answer_type  # noqa: E402
from evalkit.core.types import Example, ExecutionTrace, ModelResponse  # noqa: E402


def trace(text: str) -> ExecutionTrace:
    return ExecutionTrace(example_id="x", final_output=ModelResponse(text=text))


def ex(gt, lo="", hi="", atype="numeric", calc_id="2"):
    return Example(
        id="x",
        input={"patient_note": "n", "question": "q"},
        reference={"answer": gt, "lower_limit": lo, "upper_limit": hi},
        metadata={"answer_type": atype, "calculator_id": calc_id, "calculator_name": "c"},
    )


class TestParsing(unittest.TestCase):
    def test_parse_number(self):
        self.assertEqual(parse_number("59.95"), 59.95)
        self.assertEqual(parse_number("  59.95 mL/min "), 59.95)
        self.assertEqual(parse_number("1,200"), 1200.0)
        self.assertEqual(parse_number("$1,200.50"), 1200.5)
        self.assertEqual(parse_number("-3.2"), -3.2)
        self.assertEqual(parse_number("25%"), 25.0)
        self.assertIsNone(parse_number("moderate"))
        self.assertIsNone(parse_number(None))

    def test_parse_date(self):
        self.assertEqual(parse_date("10/07/2024").isoformat(), "2024-10-07")
        self.assertEqual(parse_date("The due date is 10/07/2024.").isoformat(), "2024-10-07")
        self.assertEqual(parse_date("2024-10-07").isoformat(), "2024-10-07")
        self.assertIsNone(parse_date("not a date"))

    def test_parse_weeks_days(self):
        self.assertEqual(parse_weeks_days("('10 weeks', '4 days')"), (10, 4))
        self.assertEqual(parse_weeks_days("10 weeks and 4 days"), (10, 4))
        self.assertEqual(parse_weeks_days("10, 4"), (10, 4))
        self.assertIsNone(parse_weeks_days("ten weeks"))

    def test_normalize_categorical(self):
        self.assertEqual(normalize_categorical("Moderate Risk"), "moderate risk")
        self.assertEqual(normalize_categorical("  moderate-risk "), "moderate risk")
        self.assertEqual(normalize_categorical("The answer is: Moderate"), "moderate")

    def test_infer_answer_type(self):
        self.assertEqual(infer_answer_type("10/07/2024"), "date")
        self.assertEqual(infer_answer_type("('10 weeks', '4 days')"), "weeks_days")
        self.assertEqual(infer_answer_type("59.95"), "numeric")
        self.assertEqual(infer_answer_type("12"), "numeric")
        self.assertEqual(infer_answer_type("Moderate"), "categorical")

    def test_output_type_column_is_honoured(self):
        # the dataset's own Output Type column disambiguates numeric vs categorical
        self.assertEqual(infer_answer_type("12", output_type="integer"), "numeric")
        self.assertEqual(infer_answer_type("59.95", output_type="decimal"), "numeric")
        self.assertEqual(infer_answer_type("2", output_type="Rule-based (categorical)"), "categorical")

    def test_unambiguous_shape_beats_output_type(self):
        # gestational age ships as a string Output Type but must be graded as weeks/days
        self.assertEqual(infer_answer_type("('10 weeks', '4 days')", output_type="string"), "weeks_days")
        self.assertEqual(infer_answer_type("10/07/2024", output_type="string"), "date")


class TestExtraction(unittest.TestCase):
    def test_json_style(self):
        out = '{"step_by_step_thinking": "CrCl = 59.95", "answer": "59.95"}'
        self.assertEqual(extract_medcalc_answer(out), "59.95")

    def test_json_in_fence(self):
        out = 'Sure!\n```json\n{"step_by_step_thinking": "...", "answer": "12"}\n```'
        self.assertEqual(extract_medcalc_answer(out), "12")

    def test_tagged(self):
        self.assertEqual(extract_medcalc_answer("reasoning...\n<answer>25.31</answer>"), "25.31")

    def test_answer_line_fallback(self):
        self.assertEqual(extract_medcalc_answer("Step 1...\nFinal answer: 5"), "5")

    def test_last_line_fallback(self):
        self.assertEqual(extract_medcalc_answer("some reasoning\n135.2"), "135.2")

    def test_truncated_json_recovers_via_regex(self):
        # model hit max_tokens mid-object
        self.assertEqual(extract_medcalc_answer('{"step_by_step_thinking": "a", "answer": "7"'), "7")


class TestGrading(unittest.TestCase):
    def setUp(self):
        self.g = MedCalcBenchGrader(flags={"flagged_calculator_ids": ["2"]})

    def test_numeric_within_bounds(self):
        r = self.g.grade(ex("59.95", "56.95", "62.95"), trace('{"answer": "60.1"}'))
        self.assertTrue(r.passed)
        self.assertEqual(r.score, 1.0)
        self.assertEqual(r.details["criterion"], "within dataset bounds")

    def test_numeric_outside_bounds(self):
        r = self.g.grade(ex("59.95", "56.95", "62.95"), trace('{"answer": "70"}'))
        self.assertFalse(r.passed)
        self.assertEqual(r.score, 0.0)

    def test_numeric_units_stripped(self):
        r = self.g.grade(ex("59.95", "56.95", "62.95"), trace('{"answer": "59.95 mL/min"}'))
        self.assertTrue(r.passed)

    def test_integer_no_bounds_exact(self):
        self.assertTrue(self.g.grade(ex("12", "", ""), trace('{"answer": "12"}')).passed)
        self.assertFalse(self.g.grade(ex("12", "", ""), trace('{"answer": "13"}')).passed)

    def test_integer_equal_bounds(self):
        self.assertTrue(self.g.grade(ex("5", "5", "5"), trace('{"answer": "5"}')).passed)
        self.assertFalse(self.g.grade(ex("5", "5", "5"), trace('{"answer": "6"}')).passed)

    def test_date(self):
        e = ex("10/07/2024", atype="date")
        self.assertTrue(self.g.grade(e, trace('{"answer": "10/07/2024"}')).passed)
        self.assertFalse(self.g.grade(e, trace('{"answer": "10/08/2024"}')).passed)

    def test_weeks_days(self):
        e = ex("('10 weeks', '4 days')", atype="weeks_days")
        self.assertTrue(self.g.grade(e, trace("<answer>('10 weeks', '4 days')</answer>")).passed)
        self.assertTrue(self.g.grade(e, trace("<answer>10 weeks and 4 days</answer>")).passed)
        self.assertFalse(self.g.grade(e, trace("<answer>('10 weeks', '5 days')</answer>")).passed)

    def test_categorical(self):
        e = ex("Moderate", atype="categorical")
        self.assertTrue(self.g.grade(e, trace('{"answer": "moderate"}')).passed)
        self.assertFalse(self.g.grade(e, trace('{"answer": "high"}')).passed)

    def test_unparseable_answer_scores_zero(self):
        r = self.g.grade(ex("59.95", "56.95", "62.95"), trace("I cannot determine this."))
        self.assertFalse(r.passed)
        self.assertIn("reason", r.details)

    def test_api_error_scores_zero(self):
        t = ExecutionTrace(example_id="x", final_output=ModelResponse(text=""), error="APIError: boom")
        r = self.g.grade(ex("12"), t)
        self.assertEqual(r.score, 0.0)
        self.assertEqual(r.details["error"], "APIError: boom")

    def test_flagged_calculator_marked(self):
        self.assertTrue(self.g.grade(ex("12", calc_id="2"), trace('{"answer": "12"}')).details["flagged"])
        self.assertFalse(self.g.grade(ex("12", calc_id="99"), trace('{"answer": "12"}')).details["flagged"])

    def test_bad_ground_truth_flagged_as_data_issue(self):
        r = self.g.grade(ex("N/A", atype="numeric"), trace('{"answer": "12"}'))
        self.assertTrue(r.details.get("data_issue"))


class TestAuditFlags(unittest.TestCase):
    """Two-tier flagging from the shipped calculator_flags.json (arXiv 2603.02222)."""

    def setUp(self):
        self.g = MedCalcBenchGrader()

    def _grade(self, calc_name):
        e = Example(
            id="x",
            input={},
            reference={"answer": "5", "lower_limit": "", "upper_limit": ""},
            metadata={"answer_type": "numeric", "calculator_id": "0", "calculator_name": calc_name},
        )
        return self.g.grade(e, trace('{"answer": "5"}'))

    def test_ground_truth_affected_is_flagged(self):
        for name in ["Charlson Comorbidity Index (CCI)", "APACHE II Score"]:
            r = self._grade(name)
            self.assertTrue(r.details["flagged"], name)
            self.assertIn("flag_reason", r.details)
            self.assertTrue(r.passed)  # still graded normally

    def test_implementation_error_is_a_note_not_a_flag(self):
        r = self._grade("CKD-EPI Equations for GFR")
        self.assertFalse(r.details["flagged"])
        self.assertIn("audit_note", r.details)
        self.assertIn("0.7", r.details["audit_note"]["issue"])

    def test_clean_calculator_has_neither(self):
        r = self._grade("Body Mass Index (BMI)")
        self.assertFalse(r.details["flagged"])
        self.assertNotIn("audit_note", r.details)

    def test_shipped_flags_file_is_populated(self):
        from evalkit.benchmarks.medcalcbench.grader import load_flags

        f = load_flags()
        self.assertIn("arxiv.org/abs/2603.02222", f["source"]["url"])
        self.assertEqual(len(f["ground_truth_affected"]), 2)
        self.assertGreaterEqual(len(f["implementation_errors"]), 15)


if __name__ == "__main__":
    unittest.main()
