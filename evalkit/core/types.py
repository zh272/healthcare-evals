"""Core dataclasses shared by every benchmark plugin.

Deliberately dependency-free (stdlib only) so graders and aggregation logic can be
unit-tested without installing the anthropic SDK or pydantic.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any


def _asdict(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: _asdict(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _asdict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_asdict(v) for v in obj]
    return obj


@dataclass
class Example:
    """One eval item."""

    id: str
    input: dict = field(default_factory=dict)          # benchmark-specific raw fields
    reference: dict | None = None                      # ground truth
    metadata: dict = field(default_factory=dict)       # category/subset/etc, drives breakdowns

    def to_dict(self) -> dict:
        return _asdict(self)


@dataclass
class ModelResponse:
    text: str | None = None
    tool_calls: list[dict] | None = None
    raw: Any = None
    usage: dict = field(default_factory=dict)
    stop_reason: str | None = None
    error: str | None = None

    def to_dict(self) -> dict:
        # `raw` is provider SDK objects; drop it from serialization.
        return {
            "text": self.text,
            "tool_calls": self.tool_calls,
            "usage": self.usage,
            "stop_reason": self.stop_reason,
            "error": self.error,
        }


@dataclass
class ExecutionTrace:
    example_id: str
    turns: list[dict] = field(default_factory=list)     # full transcript incl. tool calls/results
    final_output: ModelResponse | None = None
    env_final_state: dict | None = None
    model_name: str | None = None
    error: str | None = None

    @property
    def final_text(self) -> str:
        return (self.final_output.text or "") if self.final_output else ""

    def to_dict(self) -> dict:
        return {
            "example_id": self.example_id,
            "turns": self.turns,
            "final_output": self.final_output.to_dict() if self.final_output else None,
            "env_final_state": self.env_final_state,
            "model_name": self.model_name,
            "error": self.error,
        }


@dataclass
class GradeResult:
    example_id: str
    score: float                       # normalized 0-1 across all benchmarks
    passed: bool | None = None
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return _asdict(self)


@dataclass
class RunRecord:
    """One row of raw_results.jsonl: example + trace + grade, per model."""

    example: Example
    trace: ExecutionTrace
    grade: GradeResult
    model_name: str

    def to_dict(self) -> dict:
        return {
            "example": self.example.to_dict(),
            "trace": self.trace.to_dict(),
            "grade": self.grade.to_dict(),
            "model_name": self.model_name,
        }

    @staticmethod
    def from_dict(d: dict) -> "RunRecord":
        ex = Example(**d["example"])
        t = d["trace"]
        fo = t.get("final_output")
        trace = ExecutionTrace(
            example_id=t["example_id"],
            turns=t.get("turns", []),
            final_output=ModelResponse(**fo) if fo else None,
            env_final_state=t.get("env_final_state"),
            model_name=t.get("model_name"),
            error=t.get("error"),
        )
        grade = GradeResult(**d["grade"])
        return RunRecord(example=ex, trace=trace, grade=grade, model_name=d["model_name"])
