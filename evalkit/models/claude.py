"""Claude model client (models under test + grader model)."""

from __future__ import annotations

import os
import threading

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from ..core.model import Model
from ..core.pricing import CostTracker, price_for
from ..core.types import ModelResponse

try:  # imported lazily-ish so tests that only touch graders don't need the SDK
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None


_RETRYABLE: tuple[type[BaseException], ...]
if anthropic is not None:
    _RETRYABLE = (
        anthropic.RateLimitError,
        anthropic.APIConnectionError,
        anthropic.APITimeoutError,
        anthropic.InternalServerError,
    )
else:  # pragma: no cover
    _RETRYABLE = (Exception,)


class ClaudeModel(Model):
    """Thin wrapper over the Anthropic Messages API.

    - exponential backoff on rate limits / transient errors
    - tool-use passthrough (returns `tool_calls` alongside text)
    - prompt-caching aware: callers pass structured content blocks carrying
      `cache_control`, and cache-write/cache-read tokens are accounted separately
    - per-call cost accounting against a shared `CostTracker`, which also enforces
      `max_spend_usd`
    """

    def __init__(
        self,
        name: str,
        api_key: str | None = None,
        api_key_env: str = "ANTHROPIC_API_KEY",
        max_tokens: int = 2048,
        temperature: float = 0.0,
        thinking_budget_tokens: int | None = None,
        max_retries: int = 6,
        timeout: float = 600.0,
        cost_tracker: CostTracker | None = None,
        pricing_overrides: dict | None = None,
        **extra,
    ):
        if anthropic is None:  # pragma: no cover
            raise ImportError("anthropic is not installed: pip install anthropic")
        key = api_key or os.environ.get(api_key_env)
        if not key:
            raise RuntimeError(f"no API key: set ${api_key_env}")
        self.name = name
        self.client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=0)
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.thinking_budget_tokens = thinking_budget_tokens
        self.max_retries = max_retries
        self.extra = extra
        self.cost_tracker = cost_tracker or CostTracker()
        self.price = price_for(name, pricing_overrides)
        self._usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "calls": 0,
        }
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls, cfg, cost_tracker=None, pricing_overrides=None) -> "ClaudeModel":
        return cls(
            name=cfg.name,
            api_key_env=cfg.api_key_env,
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
            thinking_budget_tokens=cfg.thinking_budget_tokens,
            cost_tracker=cost_tracker,
            pricing_overrides=pricing_overrides,
            **(cfg.extra or {}),
        )

    @property
    def total_usage(self) -> dict:
        with self._lock:
            return dict(self._usage)

    def generate(self, messages, system=None, tools=None, **kw) -> ModelResponse:
        # Budget guard: check before spending, not after.
        self.cost_tracker.check()

        max_tokens = kw.get("max_tokens", self.max_tokens)
        temperature = kw.get("temperature", self.temperature)

        params: dict = {
            "model": self.name,
            "max_tokens": max_tokens,
            "messages": messages,
            **self.extra,
        }
        if system:
            params["system"] = system
        if tools:
            params["tools"] = tools
        if self.thinking_budget_tokens:
            # Extended thinking requires temperature=1 and max_tokens > budget.
            params["thinking"] = {"type": "enabled", "budget_tokens": self.thinking_budget_tokens}
            params["temperature"] = 1.0
            params["max_tokens"] = max(max_tokens, self.thinking_budget_tokens + 1024)
        else:
            params["temperature"] = temperature

        msg = self._call_with_retry(params)

        text_parts, tool_calls, thinking = [], [], []
        for block in msg.content:
            btype = getattr(block, "type", None)
            if btype == "text":
                text_parts.append(block.text)
            elif btype == "tool_use":
                tool_calls.append({"id": block.id, "name": block.name, "input": block.input})
            elif btype == "thinking":
                thinking.append(getattr(block, "thinking", ""))

        usage = {
            "input_tokens": getattr(msg.usage, "input_tokens", 0) or 0,
            "output_tokens": getattr(msg.usage, "output_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(msg.usage, "cache_creation_input_tokens", 0) or 0,
            "cache_read_input_tokens": getattr(msg.usage, "cache_read_input_tokens", 0) or 0,
        }
        cost = self.cost_tracker.add(self.name, usage, self.price)
        with self._lock:
            for k in ("input_tokens", "output_tokens",
                      "cache_creation_input_tokens", "cache_read_input_tokens"):
                self._usage[k] += usage[k]
            self._usage["calls"] += 1

        return ModelResponse(
            text="\n".join(text_parts) if text_parts else None,
            tool_calls=tool_calls or None,
            raw=None,
            usage={
                **usage,
                "cost_usd": round(cost, 6),
                "thinking": "\n".join(thinking) if thinking else None,
            },
            stop_reason=msg.stop_reason,
        )

    # Newer models reject sampling parameters that older ones require. Rather than keep a
    # hardcoded list of which model accepts what — which goes stale silently and, when it
    # does, fails *every* call with a 400 — drop the offending parameter and retry once.
    # This surfaced for real: `claude-sonnet-5` returns
    #   400 invalid_request_error: `temperature` is deprecated for this model
    # and a whole 598-call judging run returned nothing but errors.
    _DEPRECATED_PARAM_HINTS = ("temperature", "top_p", "top_k")

    def _call_with_retry(self, params: dict):
        @retry(
            retry=retry_if_exception_type(_RETRYABLE),
            wait=wait_exponential_jitter(initial=2, max=60),
            stop=stop_after_attempt(self.max_retries),
            reraise=True,
        )
        def _do(p):
            return self.client.messages.create(**p)

        try:
            return _do(params)
        except Exception as e:  # noqa: BLE001 - narrowed immediately below
            dropped = self._param_rejected_by_model(e, params)
            if not dropped:
                raise
            return _do({k: v for k, v in params.items() if k != dropped})

    @classmethod
    def _param_rejected_by_model(cls, err: Exception, params: dict) -> str | None:
        """Which sampling parameter, if any, this model says it does not accept.

        Matches on the API's own message rather than on the model name, so a model
        released after this code was written is handled without a change here.
        """
        if anthropic is not None and not isinstance(err, anthropic.BadRequestError):
            return None
        msg = str(err).lower()
        if "deprecated" not in msg and "not supported" not in msg and "unsupported" not in msg:
            return None
        for name in cls._DEPRECATED_PARAM_HINTS:
            if f"`{name}`" in msg or f"'{name}'" in msg or f'"{name}"' in msg:
                return name if name in params else None
        return None


def build_model(cfg, cost_tracker=None, pricing_overrides=None) -> Model:
    """Factory hook — dispatches on `cfg.provider`.

    Kept in this module rather than moved somewhere tidier because `runner.py` and
    `scripts/curated_subset_experiment.py` both import it from here, and a judge-swap
    experiment is not the moment to break the import that runs it.

    `provider` defaults to "anthropic", so every existing config keeps working unchanged.
    Anything else is served by the OpenAI-compatible adapter.
    """
    if getattr(cfg, "provider", "anthropic") != "anthropic":
        from .openai_compat import OpenAICompatModel

        return OpenAICompatModel.from_config(
            cfg, cost_tracker=cost_tracker, pricing_overrides=pricing_overrides
        )
    return ClaudeModel.from_config(cfg, cost_tracker=cost_tracker, pricing_overrides=pricing_overrides)
