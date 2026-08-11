from __future__ import annotations

from abc import ABC, abstractmethod

from .types import ModelResponse


class Model(ABC):
    """A model under test (or a grader model)."""

    name: str = "unknown"

    @abstractmethod
    def generate(
        self,
        messages: list[dict],
        system: str | None = None,
        tools: list[dict] | None = None,
        **kw,
    ) -> ModelResponse:
        ...


class EchoModel(Model):
    """Test double: returns a canned response per example, or a fixed string.

    Used by tests and by `runner --dry-run` so the whole pipeline can be exercised
    without network access or an API key.
    """

    def __init__(self, responses: dict[str, str] | None = None, default: str = ""):
        self.name = "echo"
        self.responses = responses or {}
        self.default = default

    def generate(self, messages, system=None, tools=None, **kw) -> ModelResponse:
        key = kw.get("example_id")
        text = self.responses.get(key, self.default)
        return ModelResponse(text=text, usage={"input_tokens": 0, "output_tokens": 0})
