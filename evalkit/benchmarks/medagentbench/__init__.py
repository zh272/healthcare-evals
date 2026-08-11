"""MedAgentBench plugin registration."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

from ...core.executor import AgentLoopExecutor
from ...core.registry import BenchmarkPlugin, Renderers, register
from ...core.types import Example, ExecutionTrace, GradeResult
from .environment import DEFAULT_API_BASE, FhirEnvironment, OfflineFhirEnvironment
from .executor import MedAgentTextExecutor, build_prompt_text, parse_finish
from .grader import MedAgentBenchGrader
from .loader import MedAgentBenchLoader
from .tools import claude_tool_schemas


def _loader_factory(cfg):
    return MedAgentBenchLoader(**(getattr(cfg, "loader_options", None) or {}))


def _env_options(cfg) -> dict:
    return dict(getattr(cfg, "env_options", None) or {})


def _env_factory(cfg):
    opts = _env_options(cfg)
    if opts.pop("offline", False):
        responses = opts.pop("offline_responses", None)
        if isinstance(responses, str):
            with open(responses, encoding="utf-8") as f:
                responses = json.load(f)
        return OfflineFhirEnvironment(responses=responses, api_base=opts.get("api_base", DEFAULT_API_BASE))
    return FhirEnvironment(**opts)


def _executor_factory(cfg, model_cfg):
    opts = _env_options(cfg)
    api_base = opts.get("api_base", DEFAULT_API_BASE)
    mode = getattr(cfg, "interaction_mode", None) or "text"

    if mode == "tools":
        return AgentLoopExecutor(
            prompt_builder=lambda ex: (
                None,
                [{"role": "user", "content": f"Context: {ex.input.get('context','')}\n"
                                             f"Question: {ex.input.get('instruction','')}"}],
            ),
            tools=claude_tool_schemas(),
            max_steps=cfg.max_agent_steps,
            max_tokens=model_cfg.max_tokens,
            temperature=model_cfg.temperature,
            is_done=lambda r: any((tc.get("name") == "finish") for tc in (r.tool_calls or []))
            or not r.tool_calls,
        )

    loader = _loader_factory(cfg)
    funcs = loader.load_funcs(cfg.data_dir)
    return MedAgentTextExecutor(
        funcs=funcs,
        api_base=api_base,
        max_steps=cfg.max_agent_steps,
        max_tokens=model_cfg.max_tokens,
        temperature=model_cfg.temperature,
        prompt_caching=getattr(cfg, "prompt_caching", True),
    )


def _grader_factory(cfg, grader_model=None):
    opts = dict(getattr(cfg, "grader_options", None) or {})
    opts.setdefault("fhir_api_base", _env_options(cfg).get("api_base", DEFAULT_API_BASE))
    return MedAgentBenchGrader(**opts)


# -- report renderers -------------------------------------------------------


def _render_input(ex: Example) -> str:
    return (
        f"<div class='q'><b>{escape(ex.input.get('instruction',''))}</b></div>"
        f"<div class='meta'>{escape(ex.metadata.get('task_id',''))} &middot; "
        f"category {escape(ex.metadata.get('category',''))}</div>"
        f"<details><summary>Context</summary><pre>{escape(ex.input.get('context',''))}</pre></details>"
    )


def _render_output(tr: ExecutionTrace) -> str:
    state = tr.env_final_state or {}
    bits = [f"<div class='meta'>status: {escape(str(state.get('status')))} &middot; "
            f"{len(state.get('gets', []))} GET / {len(state.get('posts', []))} POST</div>"]
    if state.get("finish_answers") is not None:
        bits.append(f"<div><b>FINISH:</b> {escape(json.dumps(state['finish_answers'])[:400])}</div>")
    steps = []
    for t in tr.turns:
        role = t.get("role")
        if role == "tool_result":
            steps.append(
                f"<div class='meta'>{escape(str(t.get('name')))} "
                f"{escape(json.dumps(t.get('input', {}))[:200])}</div>"
                f"<pre>{escape(json.dumps(t.get('output', {}), default=str)[:1500])}</pre>"
            )
        else:
            steps.append(f"<div class='meta'><b>{escape(str(role))}</b></div>"
                         f"<pre>{escape(str(t.get('content'))[:1500])}</pre>")
    bits.append(f"<details><summary>Transcript ({len(tr.turns)} turns)</summary>{''.join(steps)}</details>")
    return "".join(bits)


def _render_grade(g: GradeResult) -> str:
    d = g.details
    bits = []
    if d.get("unofficial"):
        bits.append("<div class='warn'>UNOFFICIAL scoring (builtin backend) — not comparable "
                    "to published MedAgentBench numbers</div>")
    if d.get("criterion"):
        bits.append(f"<div class='meta'>{escape(str(d['criterion']))}</div>")
    if d.get("expected") is not None:
        bits.append(f"<div><b>expected:</b> {escape(json.dumps(d['expected'])[:300])}</div>")
    if d.get("finish_answers") is not None:
        bits.append(f"<div><b>answered:</b> {escape(json.dumps(d['finish_answers'])[:300])}</div>")
    if d.get("reason"):
        bits.append(f"<div class='warn'>{escape(str(d['reason']))}</div>")
    if d.get("error"):
        bits.append(f"<div class='warn'>{escape(str(d['error']))}</div>")
    return "".join(bits)


register(
    BenchmarkPlugin(
        name="medagentbench",
        loader_factory=_loader_factory,
        executor_factory=_executor_factory,
        grader_factory=_grader_factory,
        env_factory=_env_factory,
        strata_keys=["category"],
        sampling_key="category",
        renderers=Renderers(input=_render_input, output=_render_output, grade=_render_grade),
        notes=(
            "Official protocol: the agent emits literal GET/POST/FINISH text and POSTs are "
            "NOT executed against the FHIR server — write tasks are graded from the POST "
            "payloads in the transcript. Official grading needs refsol.py, which upstream "
            "distributes via a manual Box download; without it the builtin backend gives "
            "unofficial, smoke-test-only scores."
        ),
    )
)

__all__ = [
    "MedAgentBenchLoader",
    "MedAgentBenchGrader",
    "MedAgentTextExecutor",
    "FhirEnvironment",
    "OfflineFhirEnvironment",
    "claude_tool_schemas",
    "build_prompt_text",
    "parse_finish",
]
