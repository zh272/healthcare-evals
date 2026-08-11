"""Call-health accounting: refuse to report a score built mostly out of failures.

Kept here rather than in `runner.py` for the reason `types.py` gives — stdlib only, so
it is testable without pydantic or the anthropic SDK.

Why this exists. `evalkit/ablation/runner.py` grew an abort after a real incident:
every API call failed TLS verification and the run still wrote a tidy `summary.json`
reading 0.000 accuracy in both conditions. Nothing in the output said the calls had
failed. The main runner had no equivalent guard, and the LLM-judge path has a second
way to fail silently: a judge response that never parses is recorded as
`criteria_met=False`, which in the summary is indistinguishable from a genuine
"criterion not met". Both failure modes produce a plausible low score.

Truncation is treated differently on purpose. A response that hit `max_tokens` is a
real answer, just a cut-off one; it warrants a warning, not an abort.
"""

from __future__ import annotations

DEFAULT_THRESHOLD = 0.10


def check_call_health(records, examples, threshold: float = DEFAULT_THRESHOLD) -> dict:
    """Summarise how many calls actually succeeded.

    `records` are RunRecords, `examples` the Examples that were attempted. Returns a
    dict with an `ok` flag; the caller decides whether to abort. Purely descriptive so
    it can be stored in `summary.json` whatever the decision.
    """
    n = len(records)
    attempted = len(examples)
    model_failures = sum(
        1 for r in records if r.trace.error or not (r.trace.final_text or "").strip()
    )
    judge_calls = sum((r.grade.details.get("n_rubrics") or 0) for r in records)
    judge_failures = sum((r.grade.details.get("judge_errors") or 0) for r in records)
    judge_refusals = sum((r.grade.details.get("judge_refusals") or 0) for r in records)
    truncated = sum(
        1 for r in records
        if r.trace.final_output is not None
        and getattr(r.trace.final_output, "stop_reason", None) == "max_tokens"
    )

    health = {
        "examples_attempted": attempted,
        "examples_completed": n,
        "model_call_failures": model_failures,
        "model_failure_rate": round(model_failures / n, 4) if n else 1.0,
        "responses_truncated": truncated,
        "judge_calls": judge_calls,
        "judge_failures": judge_failures,
        "judge_failure_rate": round(judge_failures / judge_calls, 4) if judge_calls else 0.0,
        # Refusals are a subset of failures, broken out because they carry a different
        # meaning: a non-Claude judge that declines to grade emergency or self-harm
        # criteria is not noisy, it is systematically blind to the hardest part of the
        # rubric. Comparing a judge with refusals against one without is comparing
        # scores over different item sets.
        "judge_refusals": judge_refusals,
        "judge_refusal_rate": round(judge_refusals / judge_calls, 4) if judge_calls else 0.0,
        "threshold": threshold,
    }
    health["ok"] = (
        n > 0
        and health["model_failure_rate"] <= threshold
        and health["judge_failure_rate"] <= threshold
    )
    return health
