"""Offline tests for multi-directory verdict reuse and per-directory judge detection.

No network, no API key. Directories are built as temporary fixtures.

WHY THESE EXIST
---------------
`--reuse-run` now accepts several directories, which is what widening from the curated 18
to the pinned 40 needs: the model's responses for the 22 new conversations live in the
runner's directory, while the Sonnet verdicts already paid for on the 18 live in the
curated directory.

That introduces the worst bug this codebase can have. `--reuse-judge` is a single value
describing every directory at once, so pointing at a Sonnet-judged run and a Haiku-judged
run silently mixes two judges' verdicts into one score, with no symptom in the output.
Cohen's kappa between those judges is 0.660 and swapping them moves a score by ~69% of its
own magnitude, so the mixture is not a small perturbation — it is larger than the effect
any experiment here is trying to measure.

`detect_judge` reads the judge off each directory instead of trusting the flag. These
tests pin that, including the case where it cannot tell and must refuse.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.curated_subset_experiment import detect_judge  # noqa: E402


def write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


class TestDetectJudge(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_reads_the_judge_this_script_recorded(self):
        d = self.root / "curated_sonnet"
        write(d / "analysis.json", {"run": {"judge": "claude-sonnet-5"}})
        self.assertEqual(detect_judge(d), "claude-sonnet-5")

    def test_reads_a_runner_directory_from_its_summary_spend(self):
        """A runner directory keeps spend inside <model>/summary.json, not spend.json.
        Missing this layout is what made the 40-conversation run report its judge as
        undeclared, which would have fallen back to trusting the flag."""
        d = self.root / "2026-08-10T16-25-51"
        write(d / "claude-haiku-4-5-20251001" / "summary.json",
              {"spend": {"by_model": {"claude-haiku-4-5-20251001": {"calls": 159}}}})
        self.assertEqual(detect_judge(d), "claude-haiku-4-5-20251001")

    def test_reads_a_plain_spend_file(self):
        d = self.root / "k3"
        write(d / "spend.json", {"by_model": {"claude-sonnet-5": {"calls": 1794}}})
        self.assertEqual(detect_judge(d), "claude-sonnet-5")

    def test_analysis_json_wins_over_spend(self):
        """A sweep bills two models — the one under test and the judge — so spend alone is
        ambiguous. The explicit record is authoritative."""
        d = self.root / "sweep"
        write(d / "analysis.json", {"run": {"judge": "claude-sonnet-5"}})
        write(d / "spend.json", {"by_model": {"claude-opus-5": {}, "claude-sonnet-5": {}}})
        self.assertEqual(detect_judge(d), "claude-sonnet-5")

    def test_two_billed_models_without_a_record_is_undecidable(self):
        """Refusing to guess is the point: a wrong guess mixes judges silently."""
        d = self.root / "ambiguous"
        write(d / "spend.json", {"by_model": {"claude-opus-5": {}, "claude-sonnet-5": {}}})
        self.assertIsNone(detect_judge(d))

    def test_empty_directory_is_undecidable(self):
        d = self.root / "empty"
        d.mkdir(parents=True)
        self.assertIsNone(detect_judge(d))

    def test_missing_directory_is_undecidable(self):
        self.assertIsNone(detect_judge(self.root / "nope"))

    def test_corrupt_json_does_not_raise(self):
        """A half-written file from an interrupted run must not take the next one down."""
        d = self.root / "corrupt"
        d.mkdir(parents=True)
        (d / "analysis.json").write_text("{not json", encoding="utf-8")
        write(d / "spend.json", {"by_model": {"claude-sonnet-5": {}}})
        self.assertEqual(detect_judge(d), "claude-sonnet-5")

    def test_a_haiku_directory_is_not_mistaken_for_the_sonnet_one(self):
        """The end-to-end property the whole mechanism exists for."""
        sonnet = self.root / "s"
        haiku = self.root / "h"
        write(sonnet / "analysis.json", {"run": {"judge": "claude-sonnet-5"}})
        write(haiku / "claude-haiku-4-5-20251001" / "summary.json",
              {"spend": {"by_model": {"claude-haiku-4-5-20251001": {}}}})
        wanted = "claude-sonnet-5"
        self.assertTrue(detect_judge(sonnet) == wanted)
        self.assertFalse(detect_judge(haiku) == wanted)


if __name__ == "__main__":
    unittest.main()
