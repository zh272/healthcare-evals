from __future__ import annotations

from abc import ABC, abstractmethod

from .types import Example


class Environment(ABC):
    """Stateful sandbox for agentic benchmarks (Phase 3: FHIR server for MedAgentBench)."""

    @abstractmethod
    def reset(self, example: Example) -> None:
        """Restore a clean state before running `example`."""

    @abstractmethod
    def step(self, tool_name: str, tool_input: dict) -> dict:
        """Execute one tool call; return a JSON-serializable result."""

    @abstractmethod
    def get_state(self) -> dict:
        """Snapshot whatever the grader needs to compare against the expected end-state."""

    def close(self) -> None:  # optional lifecycle hook
        return None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
