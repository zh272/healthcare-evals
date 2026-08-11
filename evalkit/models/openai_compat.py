"""OpenAI-compatible chat-completions client — used for Gemini and GPT judges.

Why this exists. The headline finding so far is that swapping the judge moves a
HealthBench score further than swapping the model under test does (kappa 0.660, mean
score 0.183 -> 0.079). Both judges tested were Claude, so that experiment controls for
*self*-preference but not for *family* preference. A third judge from a different family
settles it. Google serves an OpenAI-compatible `/chat/completions` endpoint, and so does
OpenAI, so one adapter buys both:

  * Gemini  — a genuinely different training family, and free-tier eligible.
  * GPT     — what the published HealthBench numbers used, so it buys comparability.

Deliberately written against `requests` rather than the `openai` SDK: `requests` is
already a dependency, the wire format is three fields, and a stubbed transport makes the
whole thing testable offline.

Two things here are not incidental:

1. **Thinking tokens are billed as output.** Gemini charges thinking tokens at the output
   rate, and they also consume the free tier's requests-per-day headroom indirectly by
   inflating latency and retry pressure. A judge call that should emit ~270 tokens can
   emit thousands with reasoning left at its default. `reasoning_effort` defaults to
   "none" here, and `reasoning_tokens` is recorded on every response so the assumption is
   checkable after the fact rather than assumed. Note that Gemini 3.x and 2.5 Pro cannot
   disable thinking at all; when the API says so we downgrade to "minimal" and carry on,
   rather than failing the run.

2. **A safety-filter refusal is not a judgement.** Gemini applies content filters, and
   HealthBench Hard is full of emergency and self-harm scenarios that can trip them. A
   filtered response comes back with a finish_reason of `content_filter` and empty
   content. Returning that as empty text would let it parse as "no criteria_met", which
   `HealthBenchGrader` correctly maps to `criteria_met=None` — but only by accident. We
   set `ModelResponse.error` explicitly so the miss is attributable, countable, and
   visible to the call-health guard instead of silently becoming a missing measurement.
"""

from __future__ import annotations

import os
import threading
import time

import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from ..core.model import Model
from ..core.pricing import CostTracker, price_for
from ..core.types import ModelResponse


class TransientAPIError(RuntimeError):
    """Retryable: 429, 5xx, or a connection/timeout failure."""


class ContentFiltered(RuntimeError):
    """The provider refused to answer. Never retried, never scored as False."""


# finish_reason values that mean "the provider declined", not "the model answered".
_REFUSAL_FINISH_REASONS = {"content_filter", "safety", "blocklist", "prohibited_content", "recitation"}

# Substrings in a 400 that mean this model will not accept the reasoning knob we sent.
# Gemini 3.x / 2.5 Pro cannot disable thinking; the fallback ladder is applied in order.
_REASONING_FALLBACKS = ["none", "minimal", "low"]


class OpenAICompatModel(Model):
    """Chat-completions client for any provider speaking the OpenAI dialect."""

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str | None = None,
        api_key_env: str = "GEMINI_API_KEY",
        max_tokens: int = 2048,
        temperature: float = 0.0,
        reasoning_effort: str | None = "none",
        max_retries: int = 6,
        retry_wait_initial: float = 2.0,   # set to 0 in tests so backoff isn't waited out
        timeout: float = 600.0,
        cost_tracker: CostTracker | None = None,
        pricing_overrides: dict | None = None,
        session: object | None = None,
        **extra,
    ):
        key = api_key or os.environ.get(api_key_env)
        if not key:
            raise RuntimeError(f"no API key: set ${api_key_env}")
        self.name = name
        self.base_url = (base_url or "").rstrip("/") + "/"
        self.api_key = key
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.reasoning_effort = reasoning_effort
        self.max_retries = max_retries
        self.retry_wait_initial = retry_wait_initial
        self.timeout = timeout
        self.extra = extra
        self.session = session or requests.Session()
        self.cost_tracker = cost_tracker or CostTracker()
        self.price = price_for(name, pricing_overrides)
        self._usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "calls": 0,
            "refusals": 0,
            # Rate-limit accounting. Without this a free-tier run is indistinguishable
            # from a slow model: both look like "48s per example" and nothing says why.
            # That distinction decides whether widening the sample needs a paid key or
            # just more patience, so it has to be measured, not guessed.
            "rate_limited": 0,
            "retries": 0,
            "seconds_waiting_on_backoff": 0.0,
        }
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls, cfg, cost_tracker=None, pricing_overrides=None) -> "OpenAICompatModel":
        from ..core.config import PROVIDER_DEFAULTS

        base_url = cfg.base_url or PROVIDER_DEFAULTS[cfg.provider]["base_url"]
        return cls(
            name=cfg.name,
            base_url=base_url,
            api_key_env=cfg.api_key_env,
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
            reasoning_effort=cfg.reasoning_effort,
            cost_tracker=cost_tracker,
            pricing_overrides=pricing_overrides,
            **(cfg.extra or {}),
        )

    @property
    def total_usage(self) -> dict:
        with self._lock:
            return dict(self._usage)

    # ---------------------------------------------------------------- generate

    def generate(self, messages, system=None, tools=None, **kw) -> ModelResponse:
        self.cost_tracker.check()

        payload: dict = {
            "model": self.name,
            "messages": self._to_openai_messages(messages, system),
            "max_tokens": kw.get("max_tokens", self.max_tokens),
            "temperature": kw.get("temperature", self.temperature),
            **self.extra,
        }
        if tools:
            payload["tools"] = tools
        effort = kw.get("reasoning_effort", self.reasoning_effort)
        if effort:
            payload["reasoning_effort"] = effort

        try:
            data = self._post_with_reasoning_fallback(payload)
        except ContentFiltered as e:
            with self._lock:
                self._usage["refusals"] += 1
                self._usage["calls"] += 1
            return ModelResponse(text=None, usage={"refusal": True}, error=f"content_filtered: {e}")

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        finish = choice.get("finish_reason")
        text = message.get("content")
        if isinstance(text, list):  # some servers return content parts
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))

        tool_calls = [
            {
                "id": tc.get("id"),
                "name": (tc.get("function") or {}).get("name"),
                "input": (tc.get("function") or {}).get("arguments"),
            }
            for tc in (message.get("tool_calls") or [])
        ]

        usage_raw = data.get("usage") or {}
        details = usage_raw.get("completion_tokens_details") or {}
        prompt_details = usage_raw.get("prompt_tokens_details") or {}
        cached = prompt_details.get("cached_tokens") or 0
        usage = {
            # Cached prompt tokens bill at the cache-read rate, so they must not also be
            # counted as fresh input or the run over-reports its own spend.
            "input_tokens": max(0, (usage_raw.get("prompt_tokens") or 0) - cached),
            "output_tokens": usage_raw.get("completion_tokens") or 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": cached,
        }
        reasoning_tokens = details.get("reasoning_tokens") or 0

        cost = self.cost_tracker.add(self.name, usage, self.price)
        with self._lock:
            for k in ("input_tokens", "output_tokens",
                      "cache_creation_input_tokens", "cache_read_input_tokens"):
                self._usage[k] += usage[k]
            self._usage["reasoning_tokens"] += reasoning_tokens
            self._usage["calls"] += 1

        # An empty completion with a refusal-ish stop reason is a refusal even when the
        # server returned 200. Surface it rather than letting "" flow on as an answer.
        error = None
        if not text and not tool_calls:
            if finish in _REFUSAL_FINISH_REASONS:
                error = f"content_filtered: finish_reason={finish}"
                with self._lock:
                    self._usage["refusals"] += 1
            else:
                error = f"empty completion (finish_reason={finish})"

        return ModelResponse(
            text=text or None,
            tool_calls=tool_calls or None,
            raw=None,
            usage={
                **usage,
                "reasoning_tokens": reasoning_tokens,
                "cost_usd": round(cost, 6),
            },
            stop_reason=finish,
            error=error,
        )

    # ------------------------------------------------------------------ wire

    @staticmethod
    def _to_openai_messages(messages: list[dict], system: str | None) -> list[dict]:
        """Anthropic-style messages -> OpenAI-style, with system as the first message.

        Content blocks carrying `cache_control` (used for Anthropic prompt caching) are
        flattened to plain text: this endpoint has no equivalent, and on HealthBench Hard
        caching never engaged anyway — conversations average ~157 tokens, below the
        minimum cacheable prefix.
        """
        out: list[dict] = []
        if system:
            out.append({"role": "system", "content": system})
        for m in messages or []:
            content = m.get("content")
            if isinstance(content, list):
                content = "".join(
                    b.get("text", "") for b in content
                    if isinstance(b, dict) and b.get("type", "text") == "text"
                )
            out.append({"role": m.get("role", "user"), "content": content})
        return out

    def _post_with_reasoning_fallback(self, payload: dict) -> dict:
        """POST, walking the reasoning ladder if this model refuses to think less.

        Gemini 3.x and 2.5 Pro reject `reasoning_effort="none"` outright. Rather than
        keeping a model list that goes stale silently — the exact failure mode that cost a
        whole 598-call run when `claude-sonnet-5` started rejecting `temperature` — match
        on the API's own complaint and step up one rung.
        """
        effort = payload.get("reasoning_effort")
        if not effort or effort not in _REASONING_FALLBACKS:
            return self._post(payload)

        ladder = _REASONING_FALLBACKS[_REASONING_FALLBACKS.index(effort):]
        last: Exception | None = None
        for rung in ladder:
            try:
                return self._post({**payload, "reasoning_effort": rung})
            except ValueError as e:
                if not self._reasoning_rejected(e):
                    raise
                last = e
        # Every rung refused: send it with no reasoning field and let the model default.
        if last is not None:
            return self._post({k: v for k, v in payload.items() if k != "reasoning_effort"})
        raise AssertionError("unreachable")

    @staticmethod
    def _reasoning_rejected(err: Exception) -> bool:
        msg = str(err).lower()
        if "reasoning_effort" not in msg and "thinking" not in msg:
            return False
        return any(w in msg for w in ("not supported", "unsupported", "cannot be", "invalid", "disable"))

    def _post(self, payload: dict) -> dict:
        attempts = [0]
        started = time.monotonic()

        @retry(
            retry=retry_if_exception_type(TransientAPIError),
            wait=wait_exponential_jitter(initial=self.retry_wait_initial, max=60),
            stop=stop_after_attempt(self.max_retries),
            reraise=True,
        )
        def _do() -> dict:
            attempts[0] += 1
            try:
                r = self.session.post(
                    self.base_url + "chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=self.timeout,
                )
            except requests.RequestException as e:
                with self._lock:
                    self._usage["retries"] += 1
                raise TransientAPIError(f"{type(e).__name__}: {e}") from e

            status = getattr(r, "status_code", 200)
            if status == 429 or status >= 500:
                with self._lock:
                    self._usage["retries"] += 1
                    if status == 429:
                        self._usage["rate_limited"] += 1
                raise TransientAPIError(f"HTTP {status}: {_body(r)[:400]}")
            if status >= 400:
                body = _body(r)
                # Some servers report a filtered prompt as a 400 rather than a finish
                # reason. Distinguish it from a malformed request: one is data, the
                # other is a bug, and conflating them hides both.
                if any(w in body.lower() for w in ("safety", "blocked", "prohibited_content")):
                    raise ContentFiltered(body[:400])
                raise ValueError(f"HTTP {status}: {body[:400]}")
            return r.json()

        try:
            return _do()
        finally:
            # Only count the wall time of calls that actually had to retry. Summed over a
            # run this separates "the judge is slow" from "the free tier is throttling
            # us", which is the difference between needing patience and needing a paid key.
            if attempts[0] > 1:
                with self._lock:
                    self._usage["seconds_waiting_on_backoff"] += time.monotonic() - started


def _body(resp) -> str:
    try:
        return resp.text or ""
    except Exception:  # noqa: BLE001 - diagnostics only
        return ""
