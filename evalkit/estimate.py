"""Pre-flight cost estimate: how much will this run cost, before it runs.

Deliberately approximate. It builds the real prompts for a sample of examples,
estimates their token counts at ~4 chars/token, assumes a per-benchmark output length
and call multiplier, and prices the result. Treat the number as an order of magnitude
with roughly +/-30% slop — enough to answer "$2 or $200", not a billing forecast.

Sources of error, all documented rather than hidden:
  * character-based token counting (newer tokenizers run ~30% higher)
  * assumed output lengths
  * for HealthBench, the rubric-item count per example is real, but judge output
    length is assumed
  * cache hit rates are modelled optimistically (first call writes, rest read)
"""

from __future__ import annotations

from .core import registry
from .core.pricing import estimate_tokens, price_for

# Assumed output tokens per call, by benchmark. CoT answers and judge explanations
# are short; the agent loop emits a URL or a small JSON payload per step.
ASSUMED_OUTPUT_TOKENS = {
    "medcalcbench": 400,
    "healthbench": 700,
    "medagentbench": 150,
    "_default": 400,
}
JUDGE_OUTPUT_TOKENS = 120
SAMPLE_FOR_ESTIMATE = 25


def estimate_run(cfg, examples, plugin=None) -> dict:
    plugin = plugin or registry.get(cfg.benchmark)
    sample = examples[:SAMPLE_FOR_ESTIMATE]
    n = len(examples)
    if not sample:
        return {"error": "no examples"}

    model_cfg = cfg.models_under_test[0]
    executor = plugin.executor_factory(cfg, model_cfg)

    # --- model-under-test prompt size, measured on a sample ---
    prompt_tokens = []
    for ex in sample:
        try:
            builder = getattr(executor, "prompt_builder", None)
            if builder is not None:
                system, messages = builder(ex)
                text = (system or "") + "".join(
                    m["content"] if isinstance(m.get("content"), str) else str(m.get("content"))
                    for m in messages
                )
            else:  # agentic executors build their prompt internally
                from .benchmarks.medagentbench.executor import build_prompt_text

                text = build_prompt_text(ex, getattr(executor, "api_base", ""), getattr(executor, "funcs", []))
            prompt_tokens.append(estimate_tokens(text))
        except Exception:
            continue
    if not prompt_tokens:
        return {"error": "could not build prompts for estimation"}
    avg_prompt = sum(prompt_tokens) / len(prompt_tokens)

    out_per_call = ASSUMED_OUTPUT_TOKENS.get(cfg.benchmark, ASSUMED_OUTPUT_TOKENS["_default"])
    steps = cfg.max_agent_steps if plugin.env_factory else 1
    # agent loops rarely run to the cap; assume 60% of it, and context grows each step
    effective_steps = max(1, round(steps * 0.6)) if steps > 1 else 1
    growth = 1.5 if effective_steps > 1 else 1.0

    lines = []
    total = 0.0
    for mc in cfg.models_under_test:
        price = price_for(mc.name, cfg.pricing)
        calls = n * effective_steps
        in_tok = avg_prompt * growth * calls
        out_tok = out_per_call * calls
        cost = price.cost({"input_tokens": in_tok, "output_tokens": out_tok})
        lines.append(
            {
                "role": "model under test",
                "model": mc.name,
                "calls": calls,
                "input_tokens": int(in_tok),
                "output_tokens": int(out_tok),
                "cost_usd": round(cost, 2),
            }
        )
        total += cost

    # --- judge cost (HealthBench) ---
    if cfg.grader.type == "llm_judge" and cfg.grader.model is not None:
        rubric_counts = [len((ex.reference or {}).get("rubrics") or []) for ex in sample]
        avg_rubrics = (sum(rubric_counts) / len(rubric_counts)) if rubric_counts else 10
        judge_price = price_for(cfg.grader.model.name, cfg.pricing)
        judge_calls = n * avg_rubrics

        # Judge prompt = template (~1.1k) + conversation + response.
        judge_prompt = 1100 + avg_prompt + out_per_call
        if cfg.prompt_caching:
            # first item per example writes the prefix, the rest read it at 0.1x
            prefix = avg_prompt + out_per_call + 200
            suffix = judge_prompt - prefix
            usage = {
                "cache_creation_input_tokens": prefix * n,
                "cache_read_input_tokens": prefix * (judge_calls - n),
                "input_tokens": suffix * judge_calls,
                "output_tokens": JUDGE_OUTPUT_TOKENS * judge_calls,
            }
        else:
            usage = {
                "input_tokens": judge_prompt * judge_calls,
                "output_tokens": JUDGE_OUTPUT_TOKENS * judge_calls,
            }
        cost = judge_price.cost(usage)
        lines.append(
            {
                "role": "judge",
                "model": cfg.grader.model.name,
                "calls": int(judge_calls),
                "input_tokens": int(
                    usage.get("input_tokens", 0)
                    + usage.get("cache_creation_input_tokens", 0)
                    + usage.get("cache_read_input_tokens", 0)
                ),
                "output_tokens": int(usage["output_tokens"]),
                "cost_usd": round(cost, 2),
                "avg_rubric_items": round(avg_rubrics, 1),
                "prompt_caching": cfg.prompt_caching,
            }
        )
        total += cost

    return {
        "benchmark": cfg.benchmark,
        "examples": n,
        "avg_prompt_tokens": int(avg_prompt),
        "lines": lines,
        "total_usd": round(total, 2),
        "total_usd_with_batch_api": round(total * 0.5, 2),
        "caveat": "±30%: character-based token counts and assumed output lengths",
    }


def format_estimate(est: dict) -> str:
    if est.get("error"):
        return f"[estimate] {est['error']}"
    out = [
        f"[estimate] {est['benchmark']}: {est['examples']} examples, "
        f"~{est['avg_prompt_tokens']} prompt tokens each",
    ]
    for ln in est["lines"]:
        extra = ""
        if ln.get("avg_rubric_items"):
            extra = f" (~{ln['avg_rubric_items']} rubric items/example, caching={ln['prompt_caching']})"
        out.append(
            f"           {ln['role']:<17} {ln['model']:<28} {ln['calls']:>7,} calls  "
            f"{ln['input_tokens']:>12,} in  {ln['output_tokens']:>9,} out  ${ln['cost_usd']:>8,.2f}{extra}"
        )
    out.append(f"[estimate] projected total: ${est['total_usd']:,.2f}   ({est['caveat']})")
    out.append(f"[estimate] with the Batch API (50% off): ${est['total_usd_with_batch_api']:,.2f}")
    # Every price in this repo is a paid-tier price, because a price table describes a
    # model and a tier describes an account. A free-tier Gemini key will run this for
    # $0.00 and report $0.00 spend — which is indistinguishable, in the output, from the
    # missing-spend-file bug that has already cost this project one unrecoverable run.
    # Say so here rather than leaving it to be re-derived every time.
    if any(str(ln.get("model", "")).startswith("gemini") for ln in est["lines"]):
        out.append(
            "[estimate] NOTE: Gemini figures use PAID-tier prices. On a free-tier key the "
            "actual spend is $0.00 and the binding limit is requests-per-day, not dollars "
            "— check the call count above against your AI Studio quota, not the total."
        )
    return "\n".join(out)
