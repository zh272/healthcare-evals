"""MedCalc-Bench plugin registration."""

from __future__ import annotations

from html import escape

from ...core.executor import SingleTurnExecutor
from ...core.registry import BenchmarkPlugin, Renderers, register
from ...core.types import Example, ExecutionTrace, GradeResult
from .grader import MedCalcBenchGrader
from .loader import MedCalcBenchLoader
from .prompts import build_prompt


def _loader_factory(cfg):
    extra = getattr(cfg, "loader_options", None) or {}
    return MedCalcBenchLoader(**extra)


def _executor_factory(cfg, model_cfg):
    style = (getattr(cfg, "prompt_style", None) or "json_cot")
    return SingleTurnExecutor(
        prompt_builder=lambda ex: build_prompt(ex, style=style),
        max_tokens=model_cfg.max_tokens,
        temperature=model_cfg.temperature,
    )


def _grader_factory(cfg, grader_model=None):
    return MedCalcBenchGrader()


# -- report renderers -------------------------------------------------------


def _render_input(ex: Example) -> str:
    return (
        f"<div class='q'><b>Question:</b> {escape(ex.input.get('question',''))}</div>"
        f"<details><summary>Patient note</summary><pre>{escape(ex.input.get('patient_note',''))}</pre></details>"
        f"<div class='meta'>Calculator: {escape(ex.metadata.get('calculator_name',''))} "
        f"(id {escape(str(ex.metadata.get('calculator_id','')))}) &middot; "
        f"type: {escape(ex.metadata.get('answer_type',''))}</div>"
    )


def _render_output(tr: ExecutionTrace) -> str:
    text = tr.final_text or (tr.error or "")
    return f"<details><summary>Model output</summary><pre>{escape(text)}</pre></details>"


def _render_grade(g: GradeResult) -> str:
    d = g.details
    bits = [
        f"<div><b>extracted:</b> {escape(str(d.get('extracted_answer')))}</div>",
        f"<div><b>ground truth:</b> {escape(str(d.get('ground_truth')))}</div>",
    ]
    if d.get("bounds"):
        bits.append(f"<div><b>bounds:</b> {escape(str(d['bounds']))}</div>")
    if d.get("criterion"):
        bits.append(f"<div class='meta'>{escape(str(d['criterion']))}</div>")
    if d.get("reason"):
        bits.append(f"<div class='warn'>{escape(str(d['reason']))}</div>")
    if d.get("flagged"):
        bits.append(
            "<div class='warn'>ground truth may be unreliable — "
            f"{escape(str(d.get('flag_reason', 'flagged calculator')))}</div>"
        )
    if d.get("audit_note"):
        n = d["audit_note"]
        bits.append(
            f"<div class='meta'>audit note ({escape(str(n.get('category')))}): "
            f"{escape(str(n.get('issue')))}</div>"
        )
    return "".join(bits)


register(
    BenchmarkPlugin(
        name="medcalcbench",
        loader_factory=_loader_factory,
        executor_factory=_executor_factory,
        grader_factory=_grader_factory,
        env_factory=None,
        strata_keys=["category", "calculator_name", "answer_type"],
        sampling_key="calculator_name",
        renderers=Renderers(input=_render_input, output=_render_output, grade=_render_grade),
        notes=(
            "Equation-based answers are graded against the dataset's own ±5% lower/upper "
            "bounds; rule-based answers require exact match. Charlson Comorbidity Index and "
            "APACHE-II are flagged: the 2026 benchmark audit (arXiv 2603.02222) attributes "
            "incorrect ground-truth labels to both, so see overall_excluding_flagged. Other "
            "calculators carry audit notes for implementation bugs that were not confirmed to "
            "corrupt the shipped labels."
        ),
    )
)

__all__ = ["MedCalcBenchLoader", "MedCalcBenchGrader", "build_prompt"]
