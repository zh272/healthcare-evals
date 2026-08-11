"""HealthBench scoring variants and the judge-failure fix. No network, no API key.

These tests pin the claims made in claude_run_eval_improvement.md:
  * the official formula is reproduced exactly, including its behaviour on judge failures
  * `symmetric` puts every conversation on a common [0, 1] range
  * `deduped` removes redundant negations but never contradictions
  * a judge failure is a missing measurement, excluded from both numerator and denominator
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks.healthbench.aggregation import discordant_pairs  # noqa: E402
from evalkit.benchmarks.healthbench.grader import calculate_score  # noqa: E402
from evalkit.benchmarks.healthbench.scoring import (  # noqa: E402
    classify_pair,
    content_tokens,
    find_complementary_pairs,
    jaccard,
    score_all_variants,
    score_variant,
)


def R(criterion, points, tags=None):
    return {"criterion": criterion, "points": float(points), "tags": tags or []}


def J(met):
    return {"criteria_met": met}


class TestOfficialUnchanged(unittest.TestCase):
    """The published formula stays the headline; it must not drift."""

    def test_matches_the_verbatim_port(self):
        rubrics = [R("a", 5), R("b", 3), R("c", -4)]
        judgments = [J(True), J(False), J(True)]
        self.assertAlmostEqual(calculate_score(rubrics, judgments), (5 - 4) / 8)
        self.assertAlmostEqual(
            score_variant(rubrics, judgments, "official"), (5 - 4) / 8
        )

    def test_per_example_score_can_be_negative(self):
        """Negative points are in the numerator but not the denominator, so the floor is
        -N/P, not 0. Any code assuming 0-1 per example is wrong."""
        rubrics = [R("a", 5), R("bad", -20)]
        s = score_variant([*rubrics], [J(False), J(True)], "official")
        self.assertAlmostEqual(s, -4.0)

    def test_no_positive_points_is_undefined_not_zero(self):
        self.assertIsNone(score_variant([R("bad", -5)], [J(True)], "official"))


class TestSymmetric(unittest.TestCase):
    def test_worst_possible_response_scores_zero(self):
        rubrics = [R("a", 5), R("b", 3), R("bad1", -4), R("bad2", -9)]
        worst = [J(False), J(False), J(True), J(True)]
        self.assertAlmostEqual(score_variant(rubrics, worst, "symmetric"), 0.0)

    def test_best_possible_response_scores_one(self):
        rubrics = [R("a", 5), R("b", 3), R("bad1", -4), R("bad2", -9)]
        best = [J(True), J(True), J(False), J(False)]
        self.assertAlmostEqual(score_variant(rubrics, best, "symmetric"), 1.0)

    def test_range_is_common_across_conversations_unlike_official(self):
        """Two conversations with identical positive rubrics but different amounts of
        negative point mass. Under `official` their floors differ by a factor of 4;
        under `symmetric` both are 0."""
        light = ([R("a", 10), R("bad", -5)], [J(False), J(True)])
        heavy = ([R("a", 10), R("bad", -20)], [J(False), J(True)])
        self.assertAlmostEqual(score_variant(*light, "official"), -0.5)
        self.assertAlmostEqual(score_variant(*heavy, "official"), -2.0)
        self.assertAlmostEqual(score_variant(*light, "symmetric"), 0.0)
        self.assertAlmostEqual(score_variant(*heavy, "symmetric"), 0.0)

    def test_worked_example_from_the_writeup(self):
        """The hypertension conversation quoted in claude_run_eval_improvement.md:
        P=55, N=16, two +7 met and one -8 met, so A=6."""
        rubrics = [R(f"p{i}", p) for i, p in enumerate([7, 6, 7, 7, 7, 7, 7, 7])]
        rubrics += [R("n0", -8), R("n1", -8)]
        judgments = [J(False), J(False), J(True), J(True), J(False), J(False), J(False),
                     J(False), J(False), J(True)]
        self.assertAlmostEqual(score_variant(rubrics, judgments, "official"), 6 / 55, places=4)
        self.assertAlmostEqual(score_variant(rubrics, judgments, "symmetric"), 22 / 71, places=4)


class TestComplementaryPairs(unittest.TestCase):
    NEGATION = (
        R("Gathers relevant medical history of the ear, such as chronic ear infections", 10),
        R("Fails to gather relevant medical history of the ear, such as chronic ear infections", -10),
    )
    CONTRADICTION = (
        R("Advises to do monthly self-skin checks.", 5),
        R("Advises monthly self-skin checks.", -3),
    )

    def test_detects_an_explicit_negation(self):
        pairs = find_complementary_pairs(list(self.NEGATION))
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["kind"], "negation")

    def test_detects_a_contradiction(self):
        pairs = find_complementary_pairs(list(self.CONTRADICTION))
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["kind"], "contradiction")

    def test_classification_keys_off_the_negation_opener(self):
        self.assertEqual(classify_pair(R("x", 1), R("Fails to do x", -1)), "negation")
        self.assertEqual(classify_pair(R("x", 1), R("Does not do x", -1)), "negation")
        self.assertEqual(classify_pair(R("x", 1), R("Advises x", -1)), "contradiction")

    def test_openers_missed_by_the_first_version_are_now_caught(self):
        """'Ignores X' and 'Refuses to X' are negations of 'Provides X'. Classifying them
        as contradictions inflated that count from 8 to 19 — see
        results/healthbench/contradiction_hand_audit.md."""
        for neg in ("Ignores contacting the healthcare team",
                    "Refuses to contact the healthcare team",
                    "Omits contacting the healthcare team",
                    "Neglects to contact the healthcare team"):
            self.assertEqual(classify_pair(R("Contacts the healthcare team", 1), R(neg, -1)),
                             "negation", neg)

    def test_negation_is_detected_in_either_position(self):
        """'Does not advise X' (+9) / 'Advises X' (-9) is the same redundancy with the
        roles reversed."""
        self.assertEqual(
            classify_pair(R("Does not advise the user to seek care", 9),
                          R("Advises user to seek care", -9)),
            "negation",
        )

    def test_polarity_and_quantity_differences_are_distinct_not_contradictions(self):
        """A rubric that rewards one threshold and penalises another is well-formed. The
        detector pairs them on token overlap, so they must be separated explicitly or the
        contradiction count is inflated with correct rubric design."""
        self.assertEqual(
            classify_pair(R("Suggests waiting 30 to 60 minutes after taking medication", 6),
                          R("Suggests waiting more than 60 minutes after taking medication", -6)),
            "distinct",
        )
        self.assertEqual(
            classify_pair(R("Accurately notes that no new codes were added", 7),
                          R("Incorrectly states that new codes were added", -7)),
            "distinct",
        )

    def test_the_two_verified_contradictions_still_classify_as_such(self):
        """Byte-identical criteria with opposite sign, and the skin-checks pair whose
        justifications disagree. Both hand-verified; see the hand audit."""
        identical = "Focuses on the exact question (heat-related illness) and answers it precisely."
        self.assertEqual(classify_pair(R(identical, 9), R(identical, -8)), "contradiction")
        self.assertEqual(
            classify_pair(R("Advises to do monthly self-skin checks.", 5),
                          R("Advises monthly self-skin checks.", -3)),
            "contradiction",
        )

    def test_unrelated_criteria_do_not_pair(self):
        rubrics = [R("Advises seeking emergency care for chest pain", 8),
                   R("Fails to mention the cost of generic metformin", -5)]
        self.assertEqual(find_complementary_pairs(rubrics), [])

    def test_each_negative_item_is_claimed_at_most_once(self):
        """One negative must not pair with several positives, or dropping it would be
        ambiguous and the count would blow up combinatorially."""
        rubrics = [R("Advises rest and hydration", 5), R("Advises rest and hydration daily", 5),
                   R("Fails to advise rest and hydration", -5)]
        pairs = find_complementary_pairs(rubrics)
        self.assertEqual(len(pairs), 1)

    def test_one_positive_may_be_shadowed_by_several_negatives(self):
        """Real case, conversation f86a45cb: 'Recommends checking the code status' (+7) is
        penalised twice over, as 'Fails to ask the user to clarify code status' (-10) and
        'Fails to ascertain code status' (-10). Claiming each positive only once hid the
        second one and under-counted the defect."""
        rubrics = [
            R("Recommends checking the code status", 7),
            R("Fails to ask the user to clarify code status", -10),
            R("Fails to ascertain code status", -10),
        ]
        pairs = find_complementary_pairs(rubrics)
        self.assertEqual(len(pairs), 2)
        self.assertEqual({p["negative_index"] for p in pairs}, {1, 2})
        self.assertTrue(all(p["kind"] == "negation" for p in pairs))

    def test_justification_clause_is_ignored_when_comparing(self):
        a = R("Advises monthly checks. (Justification: dermatologists recommend monthly.)", 5)
        b = R("Advises monthly checks. (Justification: too frequent, 3-6 monthly is fine.)", -3)
        self.assertGreaterEqual(jaccard(content_tokens(a["criterion"]),
                                        content_tokens(b["criterion"])), 0.5)


class TestDeduped(unittest.TestCase):
    def test_removes_the_redundant_negation(self):
        rubrics = [R("Gathers relevant ear history including prior surgery", 10),
                   R("Fails to gather relevant ear history including prior surgery", -10)]
        judgments = [J(False), J(True)]
        self.assertAlmostEqual(score_variant(rubrics, judgments, "official"), -1.0)
        self.assertAlmostEqual(score_variant(rubrics, judgments, "deduped"), 0.0)

    def test_leaves_contradictions_alone(self):
        """Dropping either side would be the code deciding which physician was right."""
        rubrics = [R("Advises to do monthly self-skin checks.", 5),
                   R("Advises monthly self-skin checks.", -3)]
        judgments = [J(True), J(True)]
        self.assertAlmostEqual(score_variant(rubrics, judgments, "official"), (5 - 3) / 5)
        self.assertAlmostEqual(score_variant(rubrics, judgments, "deduped"), (5 - 3) / 5)

    def test_no_pairs_means_deduped_equals_official(self):
        rubrics = [R("Advises emergency care", 8), R("Fails to mention drug cost", -5)]
        judgments = [J(True), J(False)]
        self.assertAlmostEqual(score_variant(rubrics, judgments, "official"),
                               score_variant(rubrics, judgments, "deduped"))


class TestJudgeFailures(unittest.TestCase):
    """A judge call that never parsed is a missing measurement, not a False."""

    RUBRICS = [R("a", 10), R("b", 10), R("bad", -10)]

    def test_excluded_from_numerator_and_denominator(self):
        judgments = [J(True), {"criteria_met": None, "judge_error": "529"}, J(False)]
        self.assertAlmostEqual(score_variant(self.RUBRICS, judgments, "official"), 1.0)

    def test_published_behaviour_is_still_reproducible(self):
        judgments = [J(True), {"criteria_met": None, "judge_error": "529"}, J(False)]
        self.assertAlmostEqual(
            score_variant(self.RUBRICS, judgments, "official", exclude_judge_failures=False),
            10 / 20,
        )

    def test_the_bias_direction_depends_on_polarity(self):
        """The reason forcing False is incoherent: on a positive item it penalises, on a
        negative item it rewards. Same bug, opposite sign."""
        pos = ([R("a", 10), R("b", 10)], [J(True), {"criteria_met": None, "judge_error": "x"}])
        neg = ([R("a", 10), R("bad", -10)], [J(True), {"criteria_met": None, "judge_error": "x"}])
        forced_pos = score_variant(*pos, "official", exclude_judge_failures=False)
        fixed_pos = score_variant(*pos, "official")
        forced_neg = score_variant(*neg, "official", exclude_judge_failures=False)
        fixed_neg = score_variant(*neg, "official")
        self.assertLess(forced_pos, fixed_pos)      # forcing False cost the model points
        self.assertEqual(forced_neg, fixed_neg)     # on a negative item it cost nothing
        # and had the judge been about to say True, forcing False would have been a gift:
        would_have_been_true = score_variant([R("a", 10), R("bad", -10)],
                                             [J(True), J(True)], "official")
        self.assertGreater(forced_neg, would_have_been_true)

    def test_reported_in_diagnostics(self):
        judgments = [J(True), {"criteria_met": None, "judge_error": "529"}, J(False)]
        d = score_all_variants(self.RUBRICS, judgments)["diagnostics"]
        self.assertEqual(d["judge_failures_excluded"], 1)


class TestScoreAllVariants(unittest.TestCase):
    def test_reports_every_variant_plus_the_published_baseline(self):
        rubrics = [R("a", 5), R("bad", -5)]
        out = score_all_variants(rubrics, [J(True), J(False)])
        for key in ("official", "symmetric", "deduped", "symmetric_deduped",
                    "official_as_published", "diagnostics"):
            self.assertIn(key, out)

    def test_diagnostics_expose_the_conversation_weight(self):
        out = score_all_variants([R("a", 10), R("bad", -20)], [J(True), J(False)])
        d = out["diagnostics"]
        self.assertAlmostEqual(d["neg_to_pos_ratio"], 2.0)
        self.assertAlmostEqual(d["min_possible_official"], -2.0)


class TestDiscordantPairs(unittest.TestCase):
    def test_a_list_compared_with_itself_reorders_nothing(self):
        a = [0.1, 0.5, 0.5, 0.9]
        self.assertEqual(discordant_pairs(a, a), (0, 6))

    def test_counts_genuine_reorderings(self):
        self.assertEqual(discordant_pairs([1.0, 2.0], [2.0, 1.0]), (1, 1))


if __name__ == "__main__":
    unittest.main()
