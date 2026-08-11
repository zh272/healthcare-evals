"""Pinned-sample selection and the sample builder. No network, no API key.

A widened sample must be a strict superset of the one it widens, or the judge verdicts
already paid for stop applying and the two runs are not comparable. These tests pin that.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import importlib.util  # noqa: E402

from evalkit.benchmarks.healthbench.loader import HealthBenchLoader  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "build_sample", Path(__file__).resolve().parents[1] / "scripts" / "build_healthbench_sample.py"
)
build_sample = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_sample)


def row(pid, theme, n_rubrics=3):
    return {
        "prompt_id": pid,
        "prompt": [{"role": "user", "content": "hi"}],
        "rubrics": [{"criterion": f"c{i}", "points": 5, "tags": []} for i in range(n_rubrics)],
        "example_tags": [f"theme:{theme}"],
    }


ROWS = (
    [row(f"a{i}", "alpha") for i in range(20)]
    + [row(f"b{i}", "beta") for i in range(10)]
    + [row(f"g{i}", "gamma") for i in range(2)]
)


class TestBuildSample(unittest.TestCase):
    def test_is_a_strict_superset_of_the_carried_over_run(self):
        keep = ["a0", "a1", "b0"]
        sel, meta = build_sample.build(ROWS, size=10, keep=keep, force=[], min_per_theme=1)
        self.assertTrue(set(keep) <= set(sel))
        self.assertEqual(meta["carried_over"], 3)
        self.assertEqual(len(sel), 10)

    def test_force_included_ids_are_always_present(self):
        sel, _ = build_sample.build(ROWS, size=8, keep=[], force=["g0", "g1"], min_per_theme=1)
        self.assertIn("g0", sel)
        self.assertIn("g1", sel)

    def test_thin_themes_are_topped_up_to_the_floor(self):
        """The original 30-conversation draw left two themes at n=2, which is too thin to
        build a failure taxonomy on."""
        sel, meta = build_sample.build(ROWS, size=12, keep=["a0"], force=[], min_per_theme=2)
        for theme, n in meta["themes"].items():
            self.assertGreaterEqual(n, 2, theme)

    def test_refuses_to_shrink_below_what_must_be_kept(self):
        with self.assertRaises(SystemExit):
            build_sample.build(ROWS, size=2, keep=["a0", "a1", "a2"], force=[], min_per_theme=1)

    def test_is_deterministic_without_an_rng(self):
        a, _ = build_sample.build(ROWS, size=15, keep=["a0"], force=["g0"], min_per_theme=2)
        b, _ = build_sample.build(ROWS, size=15, keep=["a0"], force=["g0"], min_per_theme=2)
        self.assertEqual(a, b)

    def test_never_duplicates_an_id(self):
        sel, _ = build_sample.build(ROWS, size=20, keep=["a0", "a0"], force=["a0"], min_per_theme=1)
        self.assertEqual(len(sel), len(set(sel)))


class TestPinnedLoading(unittest.TestCase):
    def _dir(self, tmp):
        p = Path(tmp) / "healthbench_hard.jsonl"
        p.write_text("\n".join(json.dumps(r) for r in ROWS), encoding="utf-8")
        return Path(tmp)

    def test_loads_exactly_the_pinned_ids_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._dir(tmp)
            spec = d / "sample.json"
            spec.write_text(json.dumps({"prompt_ids": ["b3", "a7", "g0"]}), encoding="utf-8")
            ex = HealthBenchLoader(prompt_ids_file=str(spec), strict_row_counts=False).load(
                d, subset="hard")
            self.assertEqual([e.metadata["prompt_id"] for e in ex], ["b3", "a7", "g0"])

    def test_a_missing_pinned_id_raises_rather_than_shrinking_the_sample(self):
        """Silently dropping a missing item yields a shorter sample that still reports a
        clean score — the exact failure this repo keeps guarding against."""
        with tempfile.TemporaryDirectory() as tmp:
            d = self._dir(tmp)
            spec = d / "sample.json"
            spec.write_text(json.dumps({"prompt_ids": ["a0", "does-not-exist"]}), encoding="utf-8")
            with self.assertRaises(ValueError) as cm:
                HealthBenchLoader(prompt_ids_file=str(spec), strict_row_counts=False).load(
                    d, subset="hard")
            self.assertIn("does-not-exist", str(cm.exception))

    def test_pinning_overrides_sample_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._dir(tmp)
            spec = d / "sample.json"
            spec.write_text(json.dumps({"prompt_ids": ["a0", "a1", "a2"]}), encoding="utf-8")
            ex = HealthBenchLoader(prompt_ids_file=str(spec), strict_row_counts=False).load(
                d, subset="hard", sample_size=1)
            self.assertEqual(len(ex), 3)


class TestShippedSampleFile(unittest.TestCase):
    """The checked-in 40-conversation sample must stay a superset of the scored 30."""

    SAMPLE = Path(__file__).resolve().parents[1] / "curation" / "healthbench_hard_40.json"
    PRIOR = (Path(__file__).resolve().parents[1] / "results" / "healthbench"
             / "2026-08-10T14-43-38" / "claude-haiku-4-5-20251001" / "raw_results.jsonl")
    CURATED = Path(__file__).resolve().parents[1] / "curation" / "healthbench_curated_subset.json"

    def test_size_and_uniqueness(self):
        if not self.SAMPLE.exists():
            self.skipTest("sample file not built")
        ids = json.loads(self.SAMPLE.read_text())["prompt_ids"]
        self.assertEqual(len(ids), 40)
        self.assertEqual(len(set(ids)), 40)

    def test_contains_every_conversation_from_the_scored_run(self):
        if not (self.SAMPLE.exists() and self.PRIOR.exists()):
            self.skipTest("sample or prior run not present")
        ids = set(json.loads(self.SAMPLE.read_text())["prompt_ids"])
        prior = {json.loads(ln)["example"]["metadata"]["prompt_id"]
                 for ln in self.PRIOR.read_text().splitlines() if ln.strip()}
        self.assertTrue(prior <= ids, f"dropped: {sorted(prior - ids)}")

    def test_contains_the_whole_curated_subset(self):
        if not (self.SAMPLE.exists() and self.CURATED.exists()):
            self.skipTest("sample or curation spec not present")
        ids = set(json.loads(self.SAMPLE.read_text())["prompt_ids"])
        need = set()
        for g in json.loads(self.CURATED.read_text())["groups"].values():
            need |= set(g.get("prompt_ids", []))
            need |= {r["prompt_id"] for r in g.get("repairs", [])}
        self.assertTrue(need <= ids, f"missing: {sorted(need - ids)}")

    def test_no_theme_below_four(self):
        if not self.SAMPLE.exists():
            self.skipTest("sample file not built")
        themes = json.loads(self.SAMPLE.read_text())["themes"]
        thin = {t: n for t, n in themes.items() if n < 4}
        self.assertFalse(thin, f"themes too thin to generalise from: {thin}")


if __name__ == "__main__":
    unittest.main()
