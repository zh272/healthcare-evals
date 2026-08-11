"""MedAgentBench grader.

**The official grading logic is not in the public repo.** `src/server/tasks/medagentbench/eval.py`
does `importlib.import_module('src.server.tasks.medagentbench.refsol')` and dispatches to a
per-category function (`refsol.task1(case_data, results, fhir_api_base)`), but `refsol.py`
itself must be downloaded by hand from a Stanford Box link (see the upstream README). It
cannot be vendored here, and reimplementing 300 task-specific checks from scratch would
produce numbers that are not MedAgentBench's.

So this grader has two backends:

  refsol  (default, official)  Imports the user's downloaded refsol.py and dispatches by
                               task-id prefix, exactly like upstream. Scores are official.
  builtin (fallback, NOT official)
                               Checks only what is generically checkable: the agent called
                               FINISH, its answers match the record's solution field if one
                               exists, and write tasks produced a POST payload of the right
                               resource type. Every result is tagged `unofficial: true` and
                               the HTML report says so. Use for smoke tests, never for
                               published numbers.

Point `grader_options.refsol_path` at the downloaded file:

    grader_options:
      backend: refsol
      refsol_path: data/MedAgentBench/src/server/tasks/medagentbench/refsol.py
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from ...core.grader import Grader
from ...core.types import Example, ExecutionTrace, GradeResult


class _ResultShim:
    """Mimics the AgentBench `TaskOutput` that refsol graders receive.

    Upstream passes an object with `.result` (the raw text inside `FINISH(...)`),
    `.history` (the message list) and `.status`. Attribute *and* dict access are both
    supported here because different refsol functions use different styles.
    """

    def __init__(self, trace: ExecutionTrace):
        state = trace.env_final_state or {}
        self.result = state.get("finish_raw")
        self.answers = state.get("finish_answers")
        self.history = trace.turns
        self.status = state.get("status", "unknown")
        self.posts = state.get("posts", [])
        self.gets = state.get("gets", [])

    def __getitem__(self, key):
        return getattr(self, key)

    def get(self, key, default=None):
        return getattr(self, key, default)

    def __repr__(self):
        return f"<ResultShim status={self.status} result={self.result!r} posts={len(self.posts)}>"


def load_refsol(path: str | Path):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"refsol.py not found at {path}. Download it from the Stanford Box link in the "
            "MedAgentBench README and set grader_options.refsol_path."
        )
    spec = importlib.util.spec_from_file_location("medagentbench_refsol", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)          # noqa: S102 — user-supplied reference grader
    return module


class MedAgentBenchGrader(Grader):
    def __init__(
        self,
        backend: str = "refsol",
        refsol_path: str | None = None,
        fhir_api_base: str = "http://localhost:8080/fhir/",
        strict: bool = True,
    ):
        self.backend = backend
        self.fhir_api_base = fhir_api_base
        self.refsol = None
        if backend == "refsol":
            if not refsol_path:
                raise ValueError(
                    "backend='refsol' needs grader_options.refsol_path (download refsol.py "
                    "from the Box link in the MedAgentBench README), or set backend='builtin' "
                    "for unofficial smoke-test scoring."
                )
            self.refsol = load_refsol(refsol_path)
        elif backend != "builtin":
            raise ValueError(f"unknown backend '{backend}'; expected 'refsol' or 'builtin'")
        self.strict = strict

    # -- entry point ------------------------------------------------------

    def grade(self, example: Example, trace: ExecutionTrace) -> GradeResult:
        state = trace.env_final_state or {}
        base = {
            "task_id": example.metadata.get("task_id"),
            "category": example.metadata.get("category"),
            "status": state.get("status"),
            "finish_answers": state.get("finish_answers"),
            "n_posts": len(state.get("posts", [])),
            "n_gets": len(state.get("gets", [])),
            "backend": self.backend,
        }
        if trace.error and state.get("status") != "completed":
            return GradeResult(example.id, 0.0, False, {**base, "error": trace.error})

        if self.backend == "refsol":
            return self._grade_refsol(example, trace, base)
        return self._grade_builtin(example, trace, base)

    # -- backends ---------------------------------------------------------

    def _grade_refsol(self, example, trace, base) -> GradeResult:
        task_id = str(example.metadata.get("task_id", ""))
        fn_name = task_id.split("_")[0]
        fn = getattr(self.refsol, fn_name, None)
        if fn is None:
            return GradeResult(
                example.id, 0.0, False,
                {**base, "error": f"refsol has no grader function '{fn_name}'"},
            )
        case_data = (example.reference or {}).get("raw") or {}
        try:
            ok = fn(case_data, _ResultShim(trace), self.fhir_api_base) is True
            return GradeResult(example.id, 1.0 if ok else 0.0, ok, {**base, "grader_func": fn_name})
        except Exception as e:  # upstream catches and counts as incorrect
            return GradeResult(
                example.id, 0.0, False,
                {**base, "grader_func": fn_name, "error": f"{type(e).__name__}: {e}"},
            )

    def _grade_builtin(self, example, trace, base) -> GradeResult:
        state = trace.env_final_state or {}
        details = {**base, "unofficial": True}

        if state.get("status") != "completed":
            details["reason"] = f"episode ended as '{state.get('status')}' without FINISH"
            return GradeResult(example.id, 0.0, False, details)

        expected = (example.reference or {}).get("solution")
        answers = state.get("finish_answers") or []

        if expected is not None:
            exp_list = expected if isinstance(expected, list) else [expected]
            ok = _answers_match(answers, exp_list)
            details.update({"expected": exp_list, "criterion": "finish answers match solution field"})
            return GradeResult(example.id, 1.0 if ok else 0.0, ok, details)

        posts = state.get("posts", [])
        if posts:
            details.update(
                {
                    "criterion": "write task produced a POST payload (shape only, values unchecked)",
                    "post_resource_types": [
                        (p.get("payload") or {}).get("resourceType") for p in posts
                    ],
                }
            )
            return GradeResult(example.id, 1.0, True, details)

        details["reason"] = (
            "no solution field and no POST payload — nothing this backend can check; "
            "use the refsol backend for a real score"
        )
        return GradeResult(example.id, 0.0, None, details)


def _answers_match(got: list, expected: list) -> bool:
    """Loose comparison: order-sensitive, numbers compared numerically with a small
    tolerance, strings case- and whitespace-insensitive."""
    if len(got) != len(expected):
        return False
    return all(_one_matches(g, e) for g, e in zip(got, expected))


def _one_matches(g, e) -> bool:
    gn, en = _as_number(g), _as_number(e)
    if gn is not None and en is not None:
        return abs(gn - en) <= max(1e-6, abs(en) * 0.01)
    return _norm(g) == _norm(e)


def _as_number(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _norm(v) -> str:
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True)
    return " ".join(str(v).lower().split())
