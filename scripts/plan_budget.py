#!/usr/bin/env python3
"""Plan a multi-model sweep against a fixed budget.

    python scripts/plan_budget.py --budget 200
    python scripts/plan_budget.py --budget 200 --judge claude-haiku-4-5

Uses measured token counts where the data is already downloaded (MedCalc-Bench) and
documented assumptions everywhere else. Every assumption is printed, so a number you
disagree with is a number you can change.

Output-token counts are the weakest input here: they are assumptions, not measurements,
and output is 5x the price of input on every model. After a smoke run, replace them with
what `summary.json → spend` actually reports.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.core.pricing import price_for  # noqa: E402

# ---------------------------------------------------------------- assumptions

ASSUMPTIONS = {
    "medcalc_prompt_tokens": 850,      # MEASURED on the real Verified split (mean)
    "medcalc_output_tokens": 450,      # assumed: step-by-step JSON answer
    "medcalc_examples": 1100,          # measured

    "healthbench_prompt_tokens": 600,  # assumed: conversation length
    "healthbench_output_tokens": 700,  # assumed: a full clinical answer
    "healthbench_rubrics_per_example": 10,   # assumed (published figure is ~10)
    "healthbench_judge_prefix": 1450,  # intro + conversation + response (cacheable)
    "healthbench_judge_suffix": 950,   # rubric item + instruction block (varies)
    "healthbench_judge_output": 120,   # assumed: explanation + boolean

    "medagent_tasks": 300,             # measured from the repo
    "medagent_steps": 5,               # assumed: upstream default max_round
    "medagent_funcs_tokens": 3200,     # measured: funcs_v1.json is ~12.5 KB
    "medagent_turn_tokens": 700,       # assumed: task text + growing GET responses
    "medagent_output_tokens": 150,     # assumed: one URL or small JSON payload
}


def medcalc_cost(model: str, n: int, a=ASSUMPTIONS) -> float:
    p = price_for(model)
    return p.cost({
        "input_tokens": a["medcalc_prompt_tokens"] * n,
        "output_tokens": a["medcalc_output_tokens"] * n,
    })


def healthbench_cost(model: str, judge: str, n: int, caching=True, a=ASSUMPTIONS) -> tuple[float, float]:
    """(model-under-test cost, judge cost) for n examples."""
    pm, pj = price_for(model), price_for(judge)
    model_cost = pm.cost({
        "input_tokens": a["healthbench_prompt_tokens"] * n,
        "output_tokens": a["healthbench_output_tokens"] * n,
    })
    items = a["healthbench_rubrics_per_example"]
    calls = n * items
    if caching:
        usage = {
            "cache_creation_input_tokens": a["healthbench_judge_prefix"] * n,
            "cache_read_input_tokens": a["healthbench_judge_prefix"] * (calls - n),
            "input_tokens": a["healthbench_judge_suffix"] * calls,
            "output_tokens": a["healthbench_judge_output"] * calls,
        }
    else:
        usage = {
            "input_tokens": (a["healthbench_judge_prefix"] + a["healthbench_judge_suffix"]) * calls,
            "output_tokens": a["healthbench_judge_output"] * calls,
        }
    return model_cost, pj.cost(usage)


def medagent_cost(model: str, n: int, a=ASSUMPTIONS) -> float:
    p = price_for(model)
    calls = n * a["medagent_steps"]
    return p.cost({
        "cache_creation_input_tokens": a["medagent_funcs_tokens"],       # written once
        "cache_read_input_tokens": a["medagent_funcs_tokens"] * (calls - 1),
        "input_tokens": a["medagent_turn_tokens"] * calls,
        "output_tokens": a["medagent_output_tokens"] * calls,
    })


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=float, default=200.0)
    ap.add_argument("--models", nargs="+",
                    default=["claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-5"])
    ap.add_argument("--judge", default="claude-haiku-4-5")
    ap.add_argument("--reserve", type=float, default=0.25,
                    help="fraction held back for retries and estimate error")
    args = ap.parse_args()

    usable = args.budget * (1 - args.reserve)
    print(f"budget ${args.budget:.0f}, holding back {args.reserve:.0%} for estimate error "
          f"and retries -> ${usable:.0f} to plan against")
    print(f"models: {', '.join(args.models)}   |   HealthBench judge: {args.judge}\n")

    # --- the two benchmarks that fit in full ---
    mc = {m: medcalc_cost(m, ASSUMPTIONS["medcalc_examples"]) for m in args.models}
    ma = {m: medagent_cost(m, ASSUMPTIONS["medagent_tasks"]) for m in args.models}

    print(f"MedCalc-Bench, full {ASSUMPTIONS['medcalc_examples']} examples:")
    for m, c in mc.items():
        print(f"   {m:<24} ${c:7.2f}")
    print(f"   {'subtotal':<24} ${sum(mc.values()):7.2f}\n")

    print(f"MedAgentBench, full {ASSUMPTIONS['medagent_tasks']} tasks:")
    for m, c in ma.items():
        print(f"   {m:<24} ${c:7.2f}")
    print(f"   {'subtotal':<24} ${sum(ma.values()):7.2f}\n")

    fixed = sum(mc.values()) + sum(ma.values())
    remaining = usable - fixed
    print(f"fixed subtotal ${fixed:.2f}   ->   ${remaining:.2f} left for HealthBench\n")

    # --- HealthBench: what does one example cost across the whole sweep? ---
    per_example = 0.0
    for m in args.models:
        mcost, jcost = healthbench_cost(m, args.judge, 1)
        per_example += mcost + jcost
    affordable = int(remaining / per_example) if per_example else 0

    print(f"HealthBench costs ${per_example:.4f} per example across all "
          f"{len(args.models)} models (each model's answers need their own judging):")
    for m in args.models:
        mcost, jcost = healthbench_cost(m, args.judge, 1)
        print(f"   {m:<24} model ${mcost:.4f} + judge ${jcost:.4f} = ${mcost + jcost:.4f}")
    print(f"\n   affordable sample: ~{affordable:,} examples")

    full = 5000 + 1000 + 3671
    print(f"   full base+hard+consensus is {full:,} examples "
          f"= ${per_example * full:,.0f} — {'affordable' if per_example * full <= remaining else 'NOT affordable'}")
    hardcons = 1000 + 3671
    print(f"   hard+consensus is {hardcons:,} examples "
          f"= ${per_example * hardcons:,.0f} — {'affordable' if per_example * hardcons <= remaining else 'NOT affordable'}")

    # --- what a judge swap costs ---
    print("\njudge model sensitivity (HealthBench, 1,000 examples, all models):")
    for j in ("claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-5"):
        total = sum(healthbench_cost(m, j, 1000)[1] for m in args.models)
        print(f"   judge={j:<24} ${total:8.2f}")

    print("\nassumptions used (measured items marked):")
    for k, v in ASSUMPTIONS.items():
        tag = " [MEASURED]" if k.startswith("medcalc_prompt") or k in (
            "medcalc_examples", "medagent_tasks", "medagent_funcs_tokens") else ""
        print(f"   {k:<38} {v}{tag}")
    print("\nOutput-token counts are assumptions and output costs 5x input — after a smoke")
    print("run, replace them with the real figures from summary.json -> spend.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
