"""Paired prompt-condition experiments for MedCalc-Bench: run, grade, aggregate, report.

One command produces every headline number in claude_run_eval_improvement.md.

Two experiments share the machinery. Both hold everything constant except one
block of prompt text, run the same pinned items under both conditions with the
same model at temperature 0, and grade with the unmodified MedCalcBenchGrader:

  convention  (default)  Does stating the dataset's unwritten scoring conventions
                         change the score? If it does, the gold labels were not
                         derivable from the stated task and the benchmark was
                         partly measuring convention-guessing.
  noteblind              Does the model beat its own guessing floor? A control
                         condition for the benchmark's missing chance baseline.

`baseline` is always the benchmark exactly as shipped, so its accuracy remains
comparable to published MedCalc-Bench numbers.

Responses are cached to `responses.jsonl` keyed on (condition, example_id, model).
Re-running is free and re-analysis after a scoring change costs nothing.
"""

from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from ..benchmarks.medcalcbench.grader import MedCalcBenchGrader
from ..benchmarks.medcalcbench.loader import MedCalcBenchLoader
from ..benchmarks.medcalcbench.prompts import build_prompt
from ..core.pricing import price_for
from ..core.types import ExecutionTrace, ModelResponse
from .client import MiniAnthropic
from .floor import loo_modal_floor
from .sample import draw_sample, read_sample, write_sample
from .stats import mcnemar_exact, note_informativeness, wilson_interval
from .underspec import affected, survey

EXPERIMENTS = {
    "noteblind": {"baseline": "json_cot", "treatment": "noteblind"},
    "convention": {"baseline": "json_cot", "treatment": "convention"},
}
DEFAULT_EXPERIMENT = "convention"
ERROR_ABORT_THRESHOLD = 0.1


# ---------------------------------------------------------------- responses


def _cache_key(condition: str, example_id: str, model: str) -> str:
    return f"{condition}|{example_id}|{model}"


def _load_cache(path: Path) -> dict:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            out[_cache_key(rec["condition"], rec["example_id"], rec["model"])] = rec
    return out


def _assert_run_is_gradeable(responses: dict, cache_path: Path) -> None:
    """Refuse to score a run whose calls mostly failed.

    A failed call yields no answer, the grader scores it 0, and the aggregate comes
    out as a clean-looking wall of zeros indistinguishable from a model that simply
    got everything wrong. That is the worst failure mode for an eval harness: silent,
    and it looks like a result. (This is not hypothetical -- it happened on the first
    live run, when every call failed TLS verification.)
    """
    failed = [rec for per_id in responses.values() for rec in per_id.values() if rec.get("error")]
    total = sum(len(p) for p in responses.values())
    if not failed or total == 0:
        return

    rate = len(failed) / total
    reasons = sorted({str(r["error"]).split(":")[0] for r in failed})
    msg = (
        f"{len(failed)}/{total} calls failed ({rate:.0%}). Distinct errors: {reasons}\n"
        f"First: {failed[0]['error']}\n"
    )
    if rate > ERROR_ABORT_THRESHOLD:
        raise RuntimeError(
            msg
            + "\nAborting rather than reporting a score built on failed calls.\n"
            "Failures are not cached, so fixing the cause and re-running the same "
            "command retries only the failed calls."
        )
    print(f"[ablation] WARNING: {msg}", flush=True)


def run_conditions(
    examples,
    conditions: dict,
    model: str,
    api_key: str,
    out_dir: Path,
    max_workers: int = 8,
    max_tokens: int = 2048,
) -> dict:
    """Answer every example under both conditions. Returns {condition: {id: record}}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = out_dir / "responses.jsonl"
    cache = _load_cache(cache_path)
    client = MiniAnthropic(api_key)

    jobs = [
        (cond, ex)
        for cond in conditions
        for ex in examples
        if _cache_key(cond, ex.id, model) not in cache
    ]
    if jobs:
        print(f"[ablation] {len(jobs)} calls to make ({len(cache)} cached)", flush=True)

    done = [0]

    def one(job):
        cond, ex = job
        system, messages = build_prompt(ex, style=conditions[cond])
        try:
            resp = client.complete(model, system, messages, max_tokens=max_tokens)
            rec = {
                "condition": cond,
                "example_id": ex.id,
                "model": model,
                "text": resp["text"],
                "usage": resp["usage"],
                "stop_reason": resp["stop_reason"],
                "error": None,
            }
        except Exception as e:  # noqa: BLE001 - one bad item must not kill the run
            rec = {
                "condition": cond,
                "example_id": ex.id,
                "model": model,
                "text": "",
                "usage": {},
                "stop_reason": None,
                "error": f"{type(e).__name__}: {e}",
            }
        done[0] += 1
        if done[0] % 10 == 0 or done[0] == len(jobs):
            print(f"[ablation]   {done[0]}/{len(jobs)}", flush=True)
        return rec

    if jobs:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            fresh = list(pool.map(one, jobs))
        # Failures are never cached -- matching the framework's response cache. A
        # cached error would make a transient blip permanent and silently poison
        # every subsequent run.
        with cache_path.open("a") as f:
            for rec in fresh:
                cache[_cache_key(rec["condition"], rec["example_id"], rec["model"])] = rec
                if not rec.get("error"):
                    f.write(json.dumps(rec) + "\n")

    responses = {
        cond: {ex.id: cache[_cache_key(cond, ex.id, model)] for ex in examples}
        for cond in conditions
    }
    _assert_run_is_gradeable(responses, cache_path)
    return responses


# ---------------------------------------------------------------- grading


def grade_conditions(examples, responses: dict, model: str) -> dict:
    grader = MedCalcBenchGrader()
    graded: dict = {c: {} for c in responses}
    for cond, per_id in responses.items():
        for ex in examples:
            rec = per_id[ex.id]
            trace = ExecutionTrace(
                example_id=ex.id,
                final_output=ModelResponse(text=rec["text"], usage=rec.get("usage") or {}),
                model_name=model,
                error=rec.get("error"),
            )
            graded[cond][ex.id] = grader.grade(ex, trace)
    return graded


def _stratum_stats(examples, graded, key: str) -> dict:
    groups: dict[str, list] = {}
    for ex in examples:
        groups.setdefault(str(ex.metadata.get(key) or "unknown"), []).append(ex)

    out = {}
    for name, members in sorted(groups.items()):
        n = len(members)
        b = sum(1 for e in members if graded["baseline"][e.id].passed)
        t = sum(1 for e in members if graded["treatment"][e.id].passed)
        out[name] = {
            "n": n,
            "acc_baseline": b / n,
            "acc_treatment": t / n,
            "delta": (t - b) / n,
        }
    return out


def aggregate(examples, graded, model: str, experiment: str, extras: dict) -> dict:
    n = len(examples)
    base_ok = {e.id for e in examples if graded["baseline"][e.id].passed}
    treat_ok = {e.id for e in examples if graded["treatment"][e.id].passed}

    acc_b, acc_t = len(base_ok) / n, len(treat_ok) / n
    mc = mcnemar_exact(
        both=len(base_ok & treat_ok),
        only_full=len(treat_ok - base_ok),   # treatment fixed it
        only_blind=len(base_ok - treat_ok),  # treatment broke it
        neither=n - len(base_ok | treat_ok),
    )
    mc["contingency"] = {
        "both_correct": mc["contingency"]["both_correct"],
        "treatment_only": mc["contingency"]["full_only"],
        "baseline_only": mc["contingency"]["blind_only"],
        "neither": mc["contingency"]["neither"],
    }

    headline = {
        "experiment": experiment,
        "acc_baseline": acc_b,
        "acc_baseline_ci95": wilson_interval(len(base_ok), n),
        "acc_treatment": acc_t,
        "acc_treatment_ci95": wilson_interval(len(treat_ok), n),
        "delta": acc_t - acc_b,
    }
    if experiment == "noteblind":
        # here the "treatment" is the floor, so the derived metric is different
        headline["note_informativeness"] = note_informativeness(acc_b, acc_t)
        headline["share_of_score_without_note"] = (acc_t / acc_b) if acc_b else None

    return {
        "model": model,
        "experiment": experiment,
        "conditions": EXPERIMENTS[experiment],
        "n_items": n,
        "headline": headline,
        "mcnemar": mc,
        "by_output_type": _stratum_stats(examples, graded, "output_type"),
        "by_category": _stratum_stats(examples, graded, "category"),
        "by_calculator": _stratum_stats(examples, graded, "calculator_name"),
        **extras,
    }


def _spend(responses, model: str) -> dict:
    price = price_for(model)
    tokens = {"input_tokens": 0, "output_tokens": 0}
    for per_id in responses.values():
        for rec in per_id.values():
            for k in tokens:
                tokens[k] += (rec.get("usage") or {}).get(k, 0) or 0
    return {
        "model": model,
        "tokens": tokens,
        "usd": round(price.cost(tokens), 4) if price else None,
    }


# ---------------------------------------------------------------- entrypoint


def main(argv=None) -> int:
    import argparse

    p = argparse.ArgumentParser(description="MedCalc-Bench paired prompt-condition experiments")
    p.add_argument("--experiment", choices=sorted(EXPERIMENTS), default=DEFAULT_EXPERIMENT)
    p.add_argument("--data-dir", default="data")
    p.add_argument("--data-file", default="medcalc_verified_test.csv")
    p.add_argument("--model", default="claude-haiku-4-5-20251001")
    p.add_argument("--n", type=int, default=30)
    p.add_argument("--out", default=None, help="default: results/ablation/<experiment>")
    p.add_argument("--sample-file", default=None)
    p.add_argument("--max-workers", type=int, default=8)
    p.add_argument(
        "--all-rows",
        action="store_true",
        help="convention experiment: sample the whole split instead of only affected rows",
    )
    p.add_argument("--survey-only", action="store_true", help="no API calls; describe the defect")
    args = p.parse_args(argv)

    out_dir = Path(args.out or f"results/ablation/{args.experiment}")
    out_dir.mkdir(parents=True, exist_ok=True)
    sample_path = Path(args.sample_file or (out_dir / "sample.json"))
    conditions = EXPERIMENTS[args.experiment]
    t0 = time.time()

    examples = MedCalcBenchLoader(data_file=args.data_file).load(Path(args.data_dir))
    print(f"[ablation] loaded {len(examples)} rows from {args.data_dir}/{args.data_file}")

    extras: dict = {}

    if args.experiment == "convention":
        sv = survey(examples)
        extras["underspecification_survey"] = sv
        (out_dir / "underspecification_survey.json").write_text(json.dumps(sv, indent=2) + "\n")
        print(
            f"[ablation]   {sv['n_affected']}/{sv['n_total']} rows "
            f"({sv['share_affected']:.1%}) have labels that depend on an unstated "
            f"scoring convention; mean {sv['assumptions_per_affected_row']['mean']:.1f} "
            f"per affected row"
        )
        pool = examples if args.all_rows else affected(examples)
    else:
        floor = loo_modal_floor(examples)
        extras["statistical_floor"] = {
            "n": floor["n"],
            "overall": floor["floor"],
            "by_output_type": floor["by_output_type"],
            "by_category": floor["by_category"],
        }
        (out_dir / "statistical_floor.json").write_text(
            json.dumps({k: v for k, v in floor.items() if k != "items"}, indent=2) + "\n"
        )
        print(f"[ablation]   statistical floor = {floor['floor']:.3f} over {floor['n']} rows")
        pool = examples

    if args.survey_only:
        return 0

    if sample_path.exists():
        sample = read_sample(examples, sample_path)
        print(f"[ablation] reusing pinned sample of {len(sample)} items from {sample_path}")
    else:
        sample = draw_sample(pool, n=min(args.n, len(pool)))
        write_sample(sample, sample_path)
        print(f"[ablation] drew and pinned {len(sample)} items -> {sample_path}")

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    responses = run_conditions(
        sample, conditions, args.model, api_key, out_dir, max_workers=args.max_workers
    )
    graded = grade_conditions(sample, responses, args.model)
    summary = aggregate(sample, graded, args.model, args.experiment, extras)
    summary["spend"] = _spend(responses, args.model)
    summary["generated_at"] = datetime.now(timezone.utc).isoformat()
    summary["runtime_seconds"] = round(time.time() - t0, 1)

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    with (out_dir / "per_item.jsonl").open("w") as f:
        for ex in sample:
            f.write(
                json.dumps(
                    {
                        "example_id": ex.id,
                        "calculator_name": ex.metadata.get("calculator_name"),
                        "category": ex.metadata.get("category"),
                        "output_type": ex.metadata.get("output_type"),
                        "ground_truth": (ex.reference or {}).get("answer"),
                        "baseline": {
                            "answer": graded["baseline"][ex.id].details.get("extracted_answer"),
                            "passed": graded["baseline"][ex.id].passed,
                        },
                        "treatment": {
                            "answer": graded["treatment"][ex.id].details.get("extracted_answer"),
                            "passed": graded["treatment"][ex.id].passed,
                        },
                    }
                )
                + "\n"
            )

    _print_report(summary)
    print(f"\n[ablation] wrote {out_dir}/summary.json, per_item.jsonl")
    return 0


def _print_report(s: dict) -> None:
    h = s["headline"]
    b_name, t_name = s["conditions"]["baseline"], s["conditions"]["treatment"]
    print("\n" + "=" * 72)
    print(f"  MedCalc-Bench '{s['experiment']}' experiment - {s['model']}  (n={s['n_items']})")
    print("=" * 72)
    print(f"  baseline  [{b_name:>10}]  {h['acc_baseline']:.3f}"
          f"   95% CI [{h['acc_baseline_ci95'][0]:.3f}, {h['acc_baseline_ci95'][1]:.3f}]")
    print(f"  treatment [{t_name:>10}]  {h['acc_treatment']:.3f}"
          f"   95% CI [{h['acc_treatment_ci95'][0]:.3f}, {h['acc_treatment_ci95'][1]:.3f}]")
    print(f"  delta                     {h['delta']:+.3f}")
    if "note_informativeness" in h:
        ni = h["note_informativeness"]
        print(f"  note-informativeness      {'n/a' if ni is None else f'{ni:.3f}'}")

    c = s["mcnemar"]["contingency"]
    print(f"\n  McNemar  both={c['both_correct']} treatment-only={c['treatment_only']} "
          f"baseline-only={c['baseline_only']} neither={c['neither']}  "
          f"p={s['mcnemar']['p_value']:.4g}")

    print("\n  by category:")
    for k, v in s["by_category"].items():
        print(f"    {k:<12} n={v['n']:<3} baseline={v['acc_baseline']:.2f}  "
              f"treatment={v['acc_treatment']:.2f}  delta={v['delta']:+.2f}")

    if s.get("spend", {}).get("usd") is not None:
        print(f"\n  spend: ${s['spend']['usd']:.4f}")


if __name__ == "__main__":
    sys.exit(main())
