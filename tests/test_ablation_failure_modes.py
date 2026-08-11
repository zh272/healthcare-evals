"""Regression tests for the ablation's failure handling.

Both cases here were real bugs, found on the first live run: every call failed TLS
verification, the failures were swallowed into scores of 0, and the runner wrote a
tidy summary.json reporting 0.000 accuracy in both conditions. A wall of zeros is
indistinguishable from a genuinely terrible model, which makes it the most dangerous
possible outcome for an eval harness.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.ablation.runner import _assert_run_is_gradeable  # noqa: E402


def rec(cond: str, i: int, error: str | None = None) -> dict:
    return {
        "condition": cond,
        "example_id": f"medcalc-{i}",
        "model": "m",
        "text": "" if error else '{"answer": "3"}',
        "usage": {},
        "stop_reason": None,
        "error": error,
    }


def responses(n: int, n_failed: int) -> dict:
    out: dict = {"full": {}, "blind": {}}
    k = 0
    for cond in out:
        for i in range(n):
            err = "AnthropicError: TLS failure" if k < n_failed else None
            out[cond][f"medcalc-{i}"] = rec(cond, i, err)
            k += 1
    return out


class TestAbortOnFailedCalls(unittest.TestCase):
    path = Path("/tmp/responses.jsonl")

    def test_clean_run_passes(self):
        _assert_run_is_gradeable(responses(30, 0), self.path)  # must not raise

    def test_total_failure_aborts_rather_than_reporting_zeros(self):
        with self.assertRaises(RuntimeError) as cm:
            _assert_run_is_gradeable(responses(30, 60), self.path)
        self.assertIn("60/60", str(cm.exception))

    def test_error_message_names_the_cause(self):
        with self.assertRaises(RuntimeError) as cm:
            _assert_run_is_gradeable(responses(30, 60), self.path)
        self.assertIn("TLS failure", str(cm.exception))

    def test_a_few_failures_warn_but_do_not_abort(self):
        _assert_run_is_gradeable(responses(30, 2), self.path)  # 3% < threshold

    def test_threshold_boundary_aborts(self):
        # 10 of 60 = 17%, above the 10% threshold
        with self.assertRaises(RuntimeError):
            _assert_run_is_gradeable(responses(30, 10), self.path)


class TestSslContext(unittest.TestCase):
    def test_build_ssl_context_finds_roots(self):
        from evalkit.ablation.client import build_ssl_context

        ctx = build_ssl_context()
        self.assertTrue(ctx.get_ca_certs(), "SSL context has no CA roots loaded")


if __name__ == "__main__":
    unittest.main()
