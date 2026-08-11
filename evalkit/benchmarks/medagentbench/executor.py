"""MedAgentBench executors.

`MedAgentTextExecutor` reproduces the official loop from
`src/server/tasks/medagentbench/__init__.py`: the model replies with literal
`GET url?...`, `POST url\\n{json}`, or `FINISH([...])`; anything else ends the episode as
an invalid action. Prompt wording, the `&_format=json` suffix, the follow-up injections
and the max-round cap all mirror upstream so scores stay comparable.

`interaction_mode: tools` instead uses the framework's `AgentLoopExecutor` with the
schemas in tools.py — cleaner, but a different protocol from the published one.
"""

from __future__ import annotations

import json

from ...core.caching import blocks_to_text, cached_blocks
from ...core.executor import Executor
from ...core.pricing import BudgetExceeded
from ...core.types import ExecutionTrace, ModelResponse

# Verbatim from upstream (`MedAgentBench_prompt`).
MEDAGENTBENCH_PROMPT = """You are an expert in using FHIR functions to assist medical professionals. You are given a question and a set of possible functions. Based on the question, you will need to make one or more function/tool calls to achieve the purpose.

1. If you decide to invoke a GET function, you MUST put it in the format of
GET url?param_name1=param_value1&param_name2=param_value2...

2. If you decide to invoke a POST function, you MUST put it in the format of
POST url
[your payload data in JSON format]

3. If you have got answers for all the questions and finished all the requested tasks, you MUST call to finish the conversation in the format of (make sure the list is JSON loadable.)
FINISH([answer1, answer2, ...])

Your response must be in the format of one of the three cases, and you can call only one function each time. You SHOULD NOT include any other text in the response.

Here is a list of functions in JSON format that you can invoke. Note that you should use {api_base} as the api_base.
{functions}

Context: {context}
Question: {question}"""

GET_OK = (
    "Here is the response from the GET request:\n{data}. Please call FINISH if you have "
    "got answers for all the questions and finished all the requested tasks"
)
GET_ERR = "Error in sending the GET request: {error}"
POST_OK = (
    "POST request accepted and executed successfully. Please call FINISH if you have got "
    "answers for all the questions and finished all the requested tasks"
)
POST_BAD = "Invalid POST request"


def build_prompt_text(example, api_base: str, funcs: list[dict]) -> str:
    return MEDAGENTBENCH_PROMPT.format(
        api_base=api_base,
        functions=json.dumps(funcs),
        context=example.input.get("context", ""),
        question=example.input.get("instruction", ""),
    )


def split_prompt_text(example, api_base: str, funcs: list[dict]) -> tuple[str, str]:
    """Split the opening prompt after the function list.

    The function list is ~12 KB of JSON — 3-4k tokens — and is byte-identical for
    every step of every one of the 300 tasks. Caching it turns the single largest
    repeated cost in this benchmark into a 0.1x read. The split point is the
    "\\n\\nContext: " that follows the functions, so prefix + suffix reproduces
    `build_prompt_text` exactly.
    """
    full = build_prompt_text(example, api_base, funcs)
    marker = "\n\nContext: "
    idx = full.find(marker)
    if idx == -1:
        return full, ""
    return full[:idx], full[idx:]


class MedAgentTextExecutor(Executor):
    def __init__(self, funcs: list[dict], api_base: str, max_steps: int = 8,
                 max_tokens: int = 2048, temperature: float = 0.0,
                 prompt_caching: bool = True):
        self.funcs = funcs
        self.api_base = api_base
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.prompt_caching = prompt_caching

    def run(self, example, model, env=None) -> ExecutionTrace:
        if env is None:
            raise ValueError("MedAgentTextExecutor requires an FhirEnvironment")
        env.reset(example)

        if self.prompt_caching:
            prefix, suffix = split_prompt_text(example, self.api_base, self.funcs)
            opening = cached_blocks(prefix, suffix, getattr(model, "name", ""))
        else:
            opening = build_prompt_text(example, self.api_base, self.funcs)

        messages = [{"role": "user", "content": opening}]
        turns: list[dict] = [{"role": "user", "content": blocks_to_text(opening)}]
        status = "max_steps_reached"
        finish_raw: str | None = None
        last: ModelResponse | None = None
        error = None

        for step in range(self.max_steps):
            try:
                last = model.generate(
                    messages,
                    system=None,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature,
                    example_id=f"{example.id}#step{step}",
                )
            except BudgetExceeded:      # stop the run, don't record a failed task
                raise
            except Exception as e:  # noqa: BLE001
                error = f"{type(e).__name__}: {e}"
                status = "model_error"
                last = ModelResponse(error=error)
                break
            if last.error:
                error, status = last.error, "model_error"
                break

            r = (last.text or "").strip().replace("```tool_code", "").replace("```", "").strip()
            messages.append({"role": "assistant", "content": last.text or ""})
            turns.append({"role": "assistant", "content": last.text})

            if r.startswith("GET"):
                url = r[3:].strip() + "&_format=json"        # upstream appends unconditionally
                res = env.get(url)
                follow = GET_OK.format(data=res["data"]) if "data" in res else GET_ERR.format(
                    error=res.get("error", "unknown error")
                )
                turns.append({"role": "tool_result", "name": "GET", "input": {"url": url}, "output": res})

            elif r.startswith("POST"):
                lines = r.split("\n")
                url = lines[0][4:].strip()
                try:
                    payload = json.loads("\n".join(lines[1:]))
                except Exception:
                    follow = POST_BAD
                    turns.append({"role": "tool_result", "name": "POST", "input": {"url": url},
                                  "output": {"error": "invalid JSON payload"}})
                else:
                    res = env.post(url, payload)
                    follow = POST_OK
                    turns.append({"role": "tool_result", "name": "POST",
                                  "input": {"url": url, "payload": payload}, "output": res})

            elif r.startswith("FINISH("):
                finish_raw = r[len("FINISH("):-1]
                status = "completed"
                break

            else:
                status = "invalid_action"
                error = "model emitted something other than GET / POST / FINISH"
                break

            messages.append({"role": "user", "content": follow})
            turns.append({"role": "user", "content": follow})

        state = env.get_state()
        state["finish_raw"] = finish_raw
        state["finish_answers"] = parse_finish(finish_raw)
        state["status"] = status
        return ExecutionTrace(
            example_id=example.id,
            turns=turns,
            final_output=last or ModelResponse(error="no response"),
            env_final_state=state,
            model_name=getattr(model, "name", None),
            error=error,
        )


def parse_finish(raw: str | None) -> list | None:
    """FINISH([...]) contents -> a Python list. Tolerates single quotes and bare words,
    which models produce often enough to matter."""
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return []
    for candidate in (s, f"[{s}]" if not s.startswith("[") else s):
        try:
            v = json.loads(candidate)
            return v if isinstance(v, list) else [v]
        except Exception:
            pass
    try:
        import ast

        v = ast.literal_eval(s)
        return list(v) if isinstance(v, (list, tuple)) else [v]
    except Exception:
        return [p.strip().strip("'\"") for p in s.strip("[]").split(",") if p.strip()]
