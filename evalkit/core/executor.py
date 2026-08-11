from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Protocol

from .environment import Environment
from .model import Model
from .pricing import BudgetExceeded
from .types import Example, ExecutionTrace, ModelResponse


class PromptBuilder(Protocol):
    """Maps an Example to (system_prompt, messages) for a single-turn rollout."""

    def __call__(self, example: Example) -> tuple[str | None, list[dict]]:
        ...


class Executor(ABC):
    @abstractmethod
    def run(self, example: Example, model: Model, env: Environment | None = None) -> ExecutionTrace:
        ...


class SingleTurnExecutor(Executor):
    """One prompt in, one completion out. Used by MedCalc-Bench and HealthBench."""

    def __init__(self, prompt_builder: PromptBuilder, max_tokens: int = 2048, temperature: float = 0.0):
        self.prompt_builder = prompt_builder
        self.max_tokens = max_tokens
        self.temperature = temperature

    def run(self, example, model, env=None) -> ExecutionTrace:
        system, messages = self.prompt_builder(example)
        try:
            resp = model.generate(
                messages,
                system=system,
                max_tokens=self.max_tokens,
                temperature=self.temperature,
                example_id=example.id,
            )
        except BudgetExceeded:      # must stop the run, not be recorded as a failure
            raise
        except Exception as e:  # never let one example kill the run
            return ExecutionTrace(
                example_id=example.id,
                turns=[{"role": "system", "content": system}, *messages],
                final_output=ModelResponse(error=f"{type(e).__name__}: {e}"),
                model_name=getattr(model, "name", None),
                error=f"{type(e).__name__}: {e}",
            )

        turns = [{"role": "system", "content": system}] if system else []
        turns += list(messages)
        turns.append({"role": "assistant", "content": resp.text})
        return ExecutionTrace(
            example_id=example.id,
            turns=turns,
            final_output=resp,
            model_name=getattr(model, "name", None),
            error=resp.error,
        )


class AgentLoopExecutor(Executor):
    """Multi-turn tool-use loop against an Environment (Phase 3: MedAgentBench).

    Loops: model -> tool_calls -> env.step() -> tool results -> model, until the model
    stops requesting tools or `max_steps` is hit. The full transcript is recorded in
    `ExecutionTrace.turns` for the HTML report drill-down.
    """

    def __init__(
        self,
        prompt_builder: PromptBuilder,
        tools: list[dict],
        max_steps: int = 15,
        max_tokens: int = 2048,
        temperature: float = 0.0,
        is_done: Callable[[ModelResponse], bool] | None = None,
    ):
        self.prompt_builder = prompt_builder
        self.tools = tools
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.is_done = is_done or (lambda r: not r.tool_calls)

    def run(self, example, model, env=None) -> ExecutionTrace:
        if env is None:
            raise ValueError("AgentLoopExecutor requires an Environment")
        env.reset(example)

        system, messages = self.prompt_builder(example)
        messages = list(messages)
        turns: list[dict] = ([{"role": "system", "content": system}] if system else []) + list(messages)
        last: ModelResponse | None = None
        error = None

        for step in range(self.max_steps):
            try:
                resp = model.generate(
                    messages,
                    system=system,
                    tools=self.tools,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature,
                    example_id=f"{example.id}#step{step}",
                )
            except BudgetExceeded:
                raise
            except Exception as e:
                error = f"{type(e).__name__}: {e}"
                last = ModelResponse(error=error)
                break

            last = resp
            turns.append({"role": "assistant", "content": resp.text, "tool_calls": resp.tool_calls})

            if self.is_done(resp):
                break

            assistant_blocks: list[dict] = []
            if resp.text:
                assistant_blocks.append({"type": "text", "text": resp.text})
            for tc in resp.tool_calls or []:
                assistant_blocks.append(
                    {"type": "tool_use", "id": tc["id"], "name": tc["name"], "input": tc["input"]}
                )
            messages.append({"role": "assistant", "content": assistant_blocks})

            results = []
            for tc in resp.tool_calls or []:
                try:
                    out = env.step(tc["name"], tc["input"])
                    is_err = False
                except Exception as e:
                    out = {"error": f"{type(e).__name__}: {e}"}
                    is_err = True
                turns.append({"role": "tool_result", "name": tc["name"], "input": tc["input"], "output": out})
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tc["id"],
                        "content": _stringify(out),
                        "is_error": is_err,
                    }
                )
            messages.append({"role": "user", "content": results})
        else:
            error = f"max_steps ({self.max_steps}) reached"

        return ExecutionTrace(
            example_id=example.id,
            turns=turns,
            final_output=last or ModelResponse(error="no response"),
            env_final_state=env.get_state(),
            model_name=getattr(model, "name", None),
            error=error,
        )


def _stringify(obj) -> str:
    import json

    if isinstance(obj, str):
        return obj
    try:
        return json.dumps(obj, default=str)[:20000]
    except Exception:
        return str(obj)[:20000]
