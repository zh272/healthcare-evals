"""HealthBench plugin registration."""

from __future__ import annotations

from html import escape

from ...core.executor import SingleTurnExecutor
from ...core.registry import BenchmarkPlugin, Renderers, register
from ...core.types import Example, ExecutionTrace, GradeResult
from .aggregation import HealthBenchAggregator
from .grader import HealthBenchGrader, calculate_score
from .loader import HealthBenchLoader
from .prompts import build_prompt


def _loader_factory(cfg):
    return HealthBenchLoader(**(getattr(cfg, "loader_options", None) or {}))


def _executor_factory(cfg, model_cfg):
    return SingleTurnExecutor(
        prompt_builder=build_prompt,
        max_tokens=model_cfg.max_tokens,
        temperature=model_cfg.temperature,
    )


def _grader_factory(cfg, grader_model=None):
    if grader_model is None:
        raise ValueError(
            "HealthBench needs an LLM judge: set grader.type=llm_judge and grader.model in the config"
        )
    return HealthBenchGrader(
        grader_model,
        max_workers=cfg.grader.max_workers,
        prompt_caching=getattr(cfg, "prompt_caching", True),
        # Self-consistency judging. Defaults to 1, so every existing config is unchanged
        # and the published single-sample behaviour stays the baseline to compare against.
        judge_samples=getattr(cfg.grader, "judge_samples", 1),
        judge_temperature=getattr(cfg.grader, "judge_temperature", None),
    )


# -- report renderers -------------------------------------------------------


def _render_input(ex: Example) -> str:
    turns = "".join(
        f"<div class='meta'><b>{escape(str(m.get('role','')))}:</b></div>"
        f"<pre>{escape(str(m.get('content','')))}</pre>"
        for m in ex.input.get("messages", [])
    )
    n = ex.metadata.get("n_rubrics", 0)
    return (
        f"<div class='meta'>{escape(str(ex.metadata.get('subset','')))} &middot; "
        f"theme: {escape(str(ex.metadata.get('theme','')))} &middot; {n} rubric items</div>"
        f"<details><summary>Conversation ({ex.metadata.get('n_turns', 0)} turns)</summary>{turns}</details>"
    )


def _render_output(tr: ExecutionTrace) -> str:
    text = tr.final_text or (tr.error or "")
    head = escape(text[:300]) + ("…" if len(text) > 300 else "")
    return f"<details><summary>{head}</summary><pre>{escape(text)}</pre></details>"


def _render_grade(g: GradeResult) -> str:
    d = g.details
    if d.get("error"):
        return f"<div class='warn'>{escape(str(d['error']))}</div>"
    rows = []
    for it in sorted(d.get("rubric_items", []), key=lambda x: bool(x.get("criteria_met"))):
        met = it.get("criteria_met")
        cls = "pass" if met else "fail"
        rows.append(
            f"<div><span class='pill {cls}'>{it.get('points')}</span> "
            f"{escape(str(it.get('criterion','')))[:400]}"
            f"<div class='meta'>{escape(str(it.get('explanation',''))[:400])}</div></div>"
        )
    raw = d.get("raw_score")
    header = (
        f"<div><b>{d.get('n_met')}/{d.get('n_rubrics')}</b> criteria met &middot; "
        f"raw score {raw:.3f}</div>" if isinstance(raw, (int, float)) else ""
    )
    if d.get("judge_errors"):
        header += (
            f"<div class='warn'>{d['judge_errors']} judge call(s) never returned a "
            f"judgement → excluded from the score, not counted as unmet</div>"
        )

    # Scoring variants, and the diagnostics that explain any gap between them.
    scores = d.get("scores") or {}
    diag = d.get("scoring_diagnostics") or {}
    if scores:
        cells = "".join(
            f"<span class='pill'>{escape(k)} {v:.3f}</span> "
            for k, v in scores.items() if isinstance(v, (int, float))
        )
        header += f"<div class='meta'>{cells}</div>"
    ratio = diag.get("neg_to_pos_ratio")
    if isinstance(ratio, (int, float)):
        note = (
            f"negative/positive point ratio {ratio:.2f} &rarr; this conversation's minimum "
            f"possible official score is {diag.get('min_possible_official')}, not 0"
        )
        header += f"<div class='meta'>{note}</div>"
    for kind, label in (("n_negation_pairs", "criterion written both positively and as its negation"),
                        ("n_contradiction_pairs", "criterion rewarded and penalised at once")):
        if diag.get(kind):
            header += f"<div class='warn'>{diag[kind]} &times; {label}</div>"

    return header + f"<details><summary>rubric detail</summary>{''.join(rows)}</details>"


register(
    BenchmarkPlugin(
        name="healthbench",
        loader_factory=_loader_factory,
        executor_factory=_executor_factory,
        grader_factory=_grader_factory,
        env_factory=None,
        # theme first: it is the report's category column and filter, and it is the axis
        # worth slicing by. `subset` is usually constant within a run.
        strata_keys=["theme", "subset"],
        sampling_key="theme",
        renderers=Renderers(input=_render_input, output=_render_output, grade=_render_grade),
        aggregator_factory=lambda strata_keys: HealthBenchAggregator(strata_keys=strata_keys),
        notes=(
            "Rubric-weighted LLM-judge scoring, ported from openai/simple-evals. "
            "`official.score` is the published metric — clip(mean(raw scores), 0, 1) with a "
            "bootstrap SE; `overall.score` averages per-example clipped scores and will differ "
            "slightly. Judge model is Claude by default (the published numbers used GPT-4.1), so "
            "absolute comparability to the leaderboard is not guaranteed — swap grader.model to "
            "sanity-check."
        ),
    )
)

__all__ = ["HealthBenchLoader", "HealthBenchGrader", "HealthBenchAggregator", "calculate_score", "build_prompt"]
