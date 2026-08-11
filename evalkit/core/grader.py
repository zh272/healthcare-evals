from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod

from .model import Model
from .types import Example, ExecutionTrace, GradeResult


class Grader(ABC):
    @abstractmethod
    def grade(self, example: Example, trace: ExecutionTrace) -> GradeResult:
        ...


class DeterministicGrader(Grader):
    """Base for rule-based graders. Subclasses implement `_grade_text`."""

    answer_tag = "answer"

    def extract_answer(self, text: str) -> str | None:
        """Pull the content of the last <answer>...</answer> block.

        Falls back to a trailing 'Answer:' line, then to the last non-empty line,
        so a model that ignores the format instruction still gets scored on content.
        """
        if not text:
            return None
        tag = self.answer_tag
        matches = re.findall(rf"<{tag}>(.*?)</{tag}>", text, flags=re.S | re.I)
        if matches:
            return matches[-1].strip()
        m = re.findall(r"(?:^|\n)\s*(?:final\s+)?answer\s*[:\-]\s*(.+)", text, flags=re.I)
        if m:
            return m[-1].strip()
        lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
        return lines[-1] if lines else None

    @abstractmethod
    def _grade_text(self, example: Example, answer: str | None, trace: ExecutionTrace) -> GradeResult:
        ...

    def grade(self, example, trace) -> GradeResult:
        if trace.error and not trace.final_text:
            return GradeResult(example.id, 0.0, False, {"error": trace.error})
        return self._grade_text(example, self.extract_answer(trace.final_text), trace)


class LLMJudgeGrader(Grader):
    """Base for LLM-judge graders (Phase 2: HealthBench rubric grading).

    Subclasses build judge prompts and aggregate the parsed judgments.
    """

    def __init__(self, grader_model: Model, max_workers: int = 8):
        self.grader_model = grader_model
        self.max_workers = max_workers

    def _judge(self, system: str | None, prompt: str, max_tokens: int = 1024) -> dict:
        resp = self.grader_model.generate(
            [{"role": "user", "content": prompt}], system=system, max_tokens=max_tokens, temperature=0.0
        )
        return parse_json_object(resp.text or "")


def parse_json_object(text: str) -> dict:
    """Best-effort extraction of a single JSON object from model output."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {"value": obj}
    except Exception:
        pass
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start : i + 1])
                    except Exception:
                        break
        start = text.find("{", start + 1)
    return {}
