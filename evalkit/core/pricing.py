"""Token pricing, cost accounting, and the budget guard.

Prices are USD per million tokens, taken from
https://platform.claude.com/docs/en/about-claude/pricing (checked 2026-08-10).
Override any of them in a run config under `pricing:` if they've moved:

    pricing:
      claude-sonnet-5: {input: 2.0, cache_write: 2.5, cache_read: 0.2, output: 10.0}

Notes worth knowing before you spend:
  * Cache writes cost 1.25x base input, cache reads 0.1x. Caching pays for itself
    after a single reuse.
  * The Batch API is 50% off both input and output. Evals are the ideal batch
    workload; `batch_discount: true` models that saving in estimates.
  * Claude Sonnet 5 is on introductory pricing ($2/$10) through 2026-08-31, which
    currently makes it cheaper than Sonnet 4.5 ($3/$15).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float          # $/MTok, uncached input
    cache_write: float    # $/MTok, 5-minute cache write (1.25x input)
    cache_read: float     # $/MTok, cache hit (0.1x input)
    output: float         # $/MTok

    def cost(self, usage: dict, batch_discount: bool = False) -> float:
        m = 0.5 if batch_discount else 1.0
        u = usage or {}
        total = (
            (u.get("input_tokens") or 0) * self.input
            + (u.get("cache_creation_input_tokens") or 0) * self.cache_write
            + (u.get("cache_read_input_tokens") or 0) * self.cache_read
            + (u.get("output_tokens") or 0) * self.output
        )
        return total * m / 1_000_000


# Longest matching prefix wins, so "claude-sonnet-4-5-20250929" resolves to sonnet-4-5.
PRICES: dict[str, Price] = {
    "claude-fable-5":    Price(10.0, 12.50, 1.00, 50.0),
    "claude-opus-5":     Price(5.0, 6.25, 0.50, 25.0),
    "claude-opus-4-8":   Price(5.0, 6.25, 0.50, 25.0),
    "claude-opus-4-7":   Price(5.0, 6.25, 0.50, 25.0),
    "claude-opus-4-6":   Price(5.0, 6.25, 0.50, 25.0),
    "claude-opus-4-5":   Price(5.0, 6.25, 0.50, 25.0),
    "claude-opus-4-1":   Price(15.0, 18.75, 1.50, 75.0),
    "claude-opus-4":     Price(15.0, 18.75, 1.50, 75.0),
    # Sonnet 5 introductory pricing through 2026-08-31; $3/$15 from 2026-09-01.
    "claude-sonnet-5":   Price(2.0, 2.50, 0.20, 10.0),
    "claude-sonnet-4-6": Price(3.0, 3.75, 0.30, 15.0),
    "claude-sonnet-4-5": Price(3.0, 3.75, 0.30, 15.0),
    "claude-sonnet-4":   Price(3.0, 3.75, 0.30, 15.0),
    "claude-haiku-4-5":  Price(1.0, 1.25, 0.10, 5.0),
    "claude-haiku-3-5":  Price(0.80, 1.00, 0.08, 4.0),

    # --- Gemini, from https://ai.google.dev/gemini-api/docs/pricing (checked 2026-08-10).
    # Paid-tier prices. Several of these are ALSO free of charge on the free tier, where
    # the binding constraint is requests-per-day, not dollars — so a run can show $0.00
    # spend and still be rate-limited to a multi-day crawl. `spend_report.py` treating
    # $0.00 as suspicious is correct for Claude and wrong for a free-tier Gemini run;
    # read the call count, not the dollar figure.
    #
    # Output prices INCLUDE thinking tokens. With reasoning left at a model's default,
    # a judge call's output can be 10x the ~270 tokens these estimates assume, so the
    # adapter pins `reasoning_effort` and records `reasoning_tokens` to prove it stuck.
    #
    # Gemini has no 1.25x cache-write multiplier (it bills cache storage per hour
    # instead), so cache_write is set equal to input. This is not load-bearing on
    # HealthBench Hard, where prompts are far below any minimum cacheable prefix.
    "gemini-3.6-flash":       Price(1.50, 1.50, 0.15, 7.50),
    "gemini-3.5-flash-lite":  Price(0.30, 0.30, 0.03, 2.50),
    "gemini-3.5-flash":       Price(1.50, 1.50, 0.15, 9.00),
    "gemini-3.1-flash-lite":  Price(0.25, 0.25, 0.025, 1.50),
    "gemini-3.1-pro":         Price(2.00, 2.00, 0.20, 12.00),
    "gemini-3-flash":         Price(0.50, 0.50, 0.05, 3.00),
}

FALLBACK = PRICES["claude-sonnet-4-5"]

# An unknown Gemini model must not fall back to a Claude price — that would over-report
# spend by an order of magnitude and, worse, make a budget guard fire early on a run that
# is actually free. Longest-prefix matching handles known names; this catches the rest.
FAMILY_FALLBACKS: dict[str, Price] = {
    "gemini": PRICES["gemini-3.5-flash"],
    "gpt": Price(2.00, 2.50, 0.20, 8.00),
}

# Minimum cacheable prefix. Below this the API ignores cache_control, so we don't
# bother setting a breakpoint (a wasted breakpoint costs nothing, but a wasted
# 1.25x write on a near-threshold block does).
MIN_CACHEABLE_TOKENS = {"haiku": 2048}
DEFAULT_MIN_CACHEABLE_TOKENS = 1024


def price_for(model_name: str, overrides: dict | None = None) -> Price:
    name = (model_name or "").lower().split(" (")[0]
    if overrides:
        for key, vals in overrides.items():
            if key.lower() in name:
                base = PRICES.get(key.lower(), FALLBACK)
                return Price(
                    input=float(vals.get("input", base.input)),
                    cache_write=float(vals.get("cache_write", base.cache_write)),
                    cache_read=float(vals.get("cache_read", base.cache_read)),
                    output=float(vals.get("output", base.output)),
                )
    best = None
    for key, price in PRICES.items():
        if name.startswith(key) and (best is None or len(key) > len(best[0])):
            best = (key, price)
    if best:
        return best[1]
    for family, price in FAMILY_FALLBACKS.items():
        if name.startswith(family):
            return price
    return FALLBACK


def min_cacheable_tokens(model_name: str) -> int:
    name = (model_name or "").lower()
    for hint, n in MIN_CACHEABLE_TOKENS.items():
        if hint in name:
            return n
    return DEFAULT_MIN_CACHEABLE_TOKENS


def estimate_tokens(text: str) -> int:
    """Rough token count for pre-flight estimates only (~4 chars/token).

    Deliberately not exact — this is for "will this cost $2 or $200", not billing.
    Newer models (4.7+) use a tokenizer that produces ~30% more tokens for the same
    text, so estimates for those skew low; the +25% headroom below covers some of it.
    """
    return max(1, int(len(text or "") / 4))


def estimate_messages_tokens(messages: list[dict], system: str | None = None,
                             tools: list[dict] | None = None) -> int:
    import json

    total = estimate_tokens(system or "")
    for m in messages or []:
        c = m.get("content")
        total += estimate_tokens(c if isinstance(c, str) else json.dumps(c, default=str))
    if tools:
        total += estimate_tokens(json.dumps(tools, default=str))
    return total


class BudgetExceeded(RuntimeError):
    """Raised when cumulative spend crosses `max_spend_usd`. The runner catches this,
    stops issuing calls, and still writes out whatever completed."""


class CostTracker:
    """Shared spend counter. One instance per run, shared by every model wrapper so
    the model under test and the grader model draw down the same budget."""

    def __init__(self, max_spend_usd: float | None = None):
        self.max_spend_usd = max_spend_usd
        self.total_usd = 0.0
        self.by_model: dict[str, dict] = {}
        self._tripped = False

    def add(self, model_name: str, usage: dict, price: Price, batch_discount: bool = False) -> float:
        cost = price.cost(usage, batch_discount)
        entry = self.by_model.setdefault(
            model_name,
            {"calls": 0, "input_tokens": 0, "output_tokens": 0,
             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "cost_usd": 0.0},
        )
        entry["calls"] += 1
        for k in ("input_tokens", "output_tokens",
                  "cache_creation_input_tokens", "cache_read_input_tokens"):
            entry[k] += (usage or {}).get(k) or 0
        entry["cost_usd"] += cost
        self.total_usd += cost
        return cost

    def check(self) -> None:
        if self.max_spend_usd is not None and self.total_usd >= self.max_spend_usd:
            if not self._tripped:
                self._tripped = True
            raise BudgetExceeded(
                f"spend ${self.total_usd:.2f} reached the max_spend_usd limit of "
                f"${self.max_spend_usd:.2f}; stopping. Partial results are still written, "
                f"and cached responses mean a resumed run won't re-pay for them."
            )

    @property
    def tripped(self) -> bool:
        return self._tripped

    def summary(self) -> dict:
        return {
            "total_usd": round(self.total_usd, 4),
            "max_spend_usd": self.max_spend_usd,
            "budget_exhausted": self._tripped,
            "by_model": {
                k: {**v, "cost_usd": round(v["cost_usd"], 4)} for k, v in self.by_model.items()
            },
        }
