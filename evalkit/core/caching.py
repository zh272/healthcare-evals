"""Helpers for building prompt-cached message content.

Prompt caching charges 1.25x for the write and 0.1x for every read, so a block that
gets reused even twice is already cheaper. Two places in this framework re-send large
identical prefixes:

  * **HealthBench judge** — the grader template plus the full conversation is resent
    once per rubric item (often 10+ times per example).
  * **MedAgentBench** — the FHIR function list (~12 KB of JSON) is resent on every
    step of every task, all 300 of them.

`cached_blocks` splits a prompt into a cacheable prefix and a variable suffix. The
concatenation of the two blocks is byte-identical to the original single string, so
this changes cost, never the prompt the model sees.
"""

from __future__ import annotations

from .pricing import estimate_tokens, min_cacheable_tokens


def cached_blocks(prefix: str, suffix: str, model_name: str = "", ttl: str = "5m") -> list[dict]:
    """[prefix (cache breakpoint), suffix] — or a single block if the prefix is too
    short to be cacheable, in which case the breakpoint would be ignored anyway."""
    if estimate_tokens(prefix) < min_cacheable_tokens(model_name):
        return [{"type": "text", "text": prefix + suffix}]
    cache_control = {"type": "ephemeral"}
    if ttl and ttl != "5m":
        cache_control["ttl"] = ttl
    return [
        {"type": "text", "text": prefix, "cache_control": cache_control},
        {"type": "text", "text": suffix},
    ]


def blocks_to_text(content) -> str:
    """Flatten content blocks back to a plain string (used by the offline stub model
    and by anything that just wants to read the prompt)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "") if isinstance(b, dict) and b.get("type") == "text" else ""
            for b in content
        )
    return str(content)
