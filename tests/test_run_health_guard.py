"""Guards added before the first HealthBench run.

Two silent-failure paths existed on the HealthBench route, both of which produce a
number that looks like a score and isn't:

  1. Failed calls become scores. `evalkit/ablation/runner.py` grew an abort after a
     real incident (every call failed TLS verification, the run wrote a clean
     summary.json reading 0.000). `evalkit/runner.py` had no equivalent.
  2. A truncated or rotated download loads fine. The loader asserted no row count, so
     a partial file would be scored and reported without comment.

No network, no API key.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.healthbench.loader import EXPECTED_ROWS, HealthBenchLoader  # noqa: E402
from evalkit.core.types import (  # noqa: E402
    Example,
    ExecutionTrace,
    GradeResult,
    ModelResponse,
    RunRecord,
)
from evalkit.core.health import check_call_health as _check_call_health  # noqa: E402


def rec(ex_id="e", text="an answer", error=None, stop_reason="end_turn",
        n_rubrics=10, judge_errors=0, score=0.5):
    example = Example(id=ex_id, input={"messages": []}, reference={"rubrics": []}, metadata={})
    trace = ExecutionTrace(
        example_id=ex_id,
        final_output=ModelResponse(text=text, stop_reason=stop_reason),
        error=error,
    )
    grade = GradeResult(ex_id, score, None, {"n_rubrics": n_rubrics, "judge_errors": judge_errors})
    return RunRecord(example, trace, grade, "m")


class TestCallHealth(unittest.TestCase):
    def test_clean_run_is_ok(self):
        records = [rec(f"e{i}") for i in range(20)]
        h = _check_call_health(records, records)
        self.assertTrue(h["ok"])
        self.assertEqual(h["model_call_failures"], 0)
        self.assertEqual(h["judge_failure_rate"], 0.0)

    def test_all_calls_failed_is_not_ok(self):
        """The incident this guard exists for: every call fails, score reads 0.000."""
        records = [rec(f"e{i}", text="", error="TLS failure") for i in range(20)]
        h = _check_call_health(records, records)
        self.assertFalse(h["ok"])
        self.assertEqual(h["model_failure_rate"], 1.0)

    def test_empty_response_counts_as_failure_even_without_an_error(self):
        records = [rec(f"e{i}", text="") for i in range(10)]
        h = _check_call_health(records, records)
        self.assertFalse(h["ok"])

    def test_one_failure_in_twenty_is_tolerated(self):
        records = [rec(f"e{i}") for i in range(19)] + [rec("bad", text="", error="boom")]
        h = _check_call_health(records, records)
        self.assertTrue(h["ok"])
        self.assertEqual(h["model_call_failures"], 1)

    def test_judge_failures_are_counted_separately_and_can_abort_alone(self):
        """Model calls all fine, judge calls mostly failing — every failed judge call is
        scored as criteria_met=false, so the run would report a plausible low score."""
        records = [rec(f"e{i}", n_rubrics=10, judge_errors=5) for i in range(10)]
        h = _check_call_health(records, records)
        self.assertEqual(h["model_call_failures"], 0)
        self.assertEqual(h["judge_calls"], 100)
        self.assertEqual(h["judge_failures"], 50)
        self.assertFalse(h["ok"])

    def test_truncation_is_surfaced_but_does_not_abort(self):
        """max_tokens truncation is a real answer, just a cut-off one — worth a warning,
        not an abort."""
        records = [rec(f"e{i}", stop_reason="max_tokens") for i in range(10)]
        h = _check_call_health(records, records)
        self.assertEqual(h["responses_truncated"], 10)
        self.assertTrue(h["ok"])

    def test_zero_records_is_not_ok(self):
        h = _check_call_health([], [rec("e")])
        self.assertFalse(h["ok"])


class TestLoaderRowCounts(unittest.TestCase):
    ROW = {
        "prompt": [{"role": "user", "content": "hi"}],
        "rubrics": [{"criterion": "c", "points": 5, "tags": []}],
        "example_tags": ["theme:t"],
        "prompt_id": "p",
    }

    def _write(self, tmp: Path, subset: str, n: int) -> None:
        path = tmp / f"healthbench_{subset}.jsonl"
        path.write_text(
            "\n".join(json.dumps({**self.ROW, "prompt_id": f"p{i}"}) for i in range(n)),
            encoding="utf-8",
        )

    def test_expected_counts_are_the_published_sizes(self):
        self.assertEqual(EXPECTED_ROWS, {"base": 5000, "hard": 1000, "consensus": 3671})

    def test_truncated_download_raises_instead_of_scoring(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write(tmp, "hard", 12)          # should be 1,000
            with self.assertRaises(ValueError) as cm:
                HealthBenchLoader().load(tmp, subset="hard")
            self.assertIn("expected 1000", str(cm.exception))

    def test_strictness_can_be_disabled_deliberately(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write(tmp, "hard", 12)
            examples = HealthBenchLoader(strict_row_counts=False).load(tmp, subset="hard")
            self.assertEqual(len(examples), 12)

    def test_explicit_data_file_is_exempt(self):
        """Pointing at a local file is an explicit override — a fixture or a curated
        subset legitimately has a different size."""
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self._write(tmp, "hard", 12)
            examples = HealthBenchLoader(data_file="healthbench_hard.jsonl").load(tmp, subset="hard")
            self.assertEqual(len(examples), 12)


if __name__ == "__main__":
    unittest.main()
