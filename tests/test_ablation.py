"""Tests for the note-blind ablation (stdlib only; run with pytest or unittest)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.ablation.floor import loo_modal_floor  # noqa: E402
from evalkit.ablation.sample import draw_sample, read_sample, write_sample  # noqa: E402
from evalkit.ablation.stats import (  # noqa: E402
    mcnemar_exact,
    note_informativeness,
    wilson_interval,
)
from evalkit.benchmarks.medcalcbench.prompts import build_prompt  # noqa: E402
from evalkit.core.types import Example  # noqa: E402


def ex(i: int, gt: str, calc: str = "Test Calc", otype: str = "integer") -> Example:
    return Example(
        id=f"medcalc-{i}",
        input={"patient_note": f"note body {i}", "question": "What is the score?"},
        reference={"answer": gt, "lower_limit": "", "upper_limit": ""},
        metadata={
            "calculator_id": "1",
            "calculator_name": calc,
            "category": "risk",
            "output_type": otype,
            "answer_type": "numeric",
        },
    )


class TestStats(unittest.TestCase):
    def test_wilson_stays_in_unit_interval_at_the_edges(self):
        lo, hi = wilson_interval(0, 30)
        self.assertEqual(lo, 0.0)
        self.assertGreater(hi, 0.0)
        lo, hi = wilson_interval(30, 30)
        self.assertEqual(hi, 1.0)
        self.assertLess(lo, 1.0)

    def test_wilson_empty_sample(self):
        self.assertEqual(wilson_interval(0, 0), (0.0, 0.0))

    def test_note_informativeness_semantics(self):
        # captured all headroom above the floor
        self.assertAlmostEqual(note_informativeness(1.0, 0.2), 1.0)
        # bought nothing over the floor
        self.assertAlmostEqual(note_informativeness(0.2, 0.2), 0.0)
        # the note actively hurt
        self.assertLess(note_informativeness(0.1, 0.2), 0.0)
        # undefined when the floor is a ceiling
        self.assertIsNone(note_informativeness(1.0, 1.0))

    def test_mcnemar_uses_only_discordant_pairs(self):
        a = mcnemar_exact(both=5, only_full=10, only_blind=0, neither=5)
        b = mcnemar_exact(both=0, only_full=10, only_blind=0, neither=15)
        self.assertAlmostEqual(a["p_value"], b["p_value"])
        self.assertAlmostEqual(a["p_value"], 2 / 1024)

    def test_mcnemar_no_discordant_pairs_is_not_significant(self):
        self.assertEqual(mcnemar_exact(10, 0, 0, 20)["p_value"], 1.0)

    def test_mcnemar_symmetric_split_is_null(self):
        self.assertEqual(mcnemar_exact(0, 5, 5, 0)["p_value"], 1.0)


class TestFloor(unittest.TestCase):
    def test_leave_one_out_never_peeks_at_its_own_label(self):
        # A calculator whose labels are all distinct: a LOO modal guess can never
        # be right, whereas a naive modal baseline would score 1/n by self-peeking.
        examples = [ex(i, str(i)) for i in range(1, 6)]
        r = loo_modal_floor(examples)
        self.assertEqual(r["n"], 5)
        self.assertEqual(r["floor"], 0.0)

    def test_lopsided_labels_produce_a_real_floor(self):
        # 4 of 5 share a label; LOO gets those 4 right and misses the singleton.
        examples = [ex(i, "3") for i in range(1, 5)] + [ex(5, "9")]
        r = loo_modal_floor(examples)
        self.assertAlmostEqual(r["floor"], 0.8)

    def test_floor_is_computed_per_calculator_not_pooled(self):
        examples = [ex(i, "3", calc="A") for i in range(1, 4)] + [
            ex(i, "7", calc="B") for i in range(4, 7)
        ]
        r = loo_modal_floor(examples)
        # Pooling would blur A and B together; per-calculator both hit 1.0.
        self.assertAlmostEqual(r["floor"], 1.0)
        self.assertEqual(set(r["by_calculator"]), {"A", "B"})

    def test_singleton_group_is_skipped_not_counted_correct(self):
        r = loo_modal_floor([ex(1, "3", calc="solo")])
        self.assertEqual(r["n"], 0)


class TestSample(unittest.TestCase):
    def setUp(self):
        self.pool = (
            [ex(i, str(i % 4), calc=f"C{i % 6}", otype="decimal") for i in range(1, 61)]
            + [ex(i, str(i % 3), calc=f"D{i % 5}", otype="integer") for i in range(61, 101)]
        )

    def test_draw_is_deterministic(self):
        a = [e.id for e in draw_sample(self.pool, 30)]
        b = [e.id for e in draw_sample(self.pool, 30)]
        self.assertEqual(a, b)

    def test_draw_hits_the_requested_size_exactly(self):
        for n in (20, 30, 37):
            self.assertEqual(len(draw_sample(self.pool, n)), n)

    def test_strata_are_proportional(self):
        s = draw_sample(self.pool, 30)
        dec = sum(1 for e in s if e.metadata["output_type"] == "decimal")
        # pool is 60/40 decimal/integer -> 18/12 of 30
        self.assertEqual(dec, 18)

    def test_pinned_sample_round_trips(self):
        import tempfile

        s = draw_sample(self.pool, 30)
        with tempfile.TemporaryDirectory() as d:
            p = write_sample(s, Path(d) / "sample.json")
            back = read_sample(self.pool, p)
        self.assertEqual([e.id for e in s], [e.id for e in back])

    def test_pinned_sample_fails_loudly_on_dataset_drift(self):
        import tempfile

        s = draw_sample(self.pool, 30)
        with tempfile.TemporaryDirectory() as d:
            p = write_sample(s, Path(d) / "sample.json")
            with self.assertRaises(ValueError):
                read_sample(self.pool[:5], p)


class TestNoteBlindPrompt(unittest.TestCase):
    def test_blind_condition_removes_the_note(self):
        e = ex(1, "3")
        _, blind = build_prompt(e, "noteblind")
        self.assertNotIn("note body 1", blind[0]["content"])

    def test_blind_condition_keeps_the_question_and_format_hint(self):
        e = ex(1, "3")
        _, full = build_prompt(e, "json_cot")
        _, blind = build_prompt(e, "noteblind")
        self.assertIn("What is the score?", blind[0]["content"])
        # the answer-format hint must be identical across conditions, or the
        # comparison is confounded by formatting guidance rather than the note
        hint = "Your final answer should be a number, with no units."
        self.assertIn(hint, full[0]["content"])
        self.assertIn(hint, blind[0]["content"])

    def test_blind_system_prompt_forbids_refusal(self):
        system, _ = build_prompt(ex(1, "3"), "noteblind")
        self.assertIn("Do not refuse", system)

    def test_default_style_is_unchanged_by_the_ablation(self):
        e = ex(1, "3")
        _, full = build_prompt(e, "json_cot")
        self.assertIn("note body 1", full[0]["content"])


if __name__ == "__main__":
    unittest.main()
