"""CLI entrypoint.

    python -m evalkit.runner --config configs/medcalcbench.yaml
    python -m evalkit.runner --config configs/medcalcbench.yaml --limit 20      # smoke test
    python -m evalkit.runner --config configs/medcalcbench.yaml --dry-run       # no API calls
    python -m evalkit.runner --config configs/medcalcbench.yaml --report-only \
        --run-dir results/medcalcbench/2026-08-09T12-00-00                      # re-render HTML
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

try:
    from tqdm import tqdm
except ImportError:  # progress bars are a nicety, not a dependency
    def tqdm(it, **kw):
        return it

from .aggregation.metrics import MetricAggregator
from .core import registry
from .core.cache import CachedModel, ResponseCache
from .core.config import RunConfig
from .core.health import check_call_health
from .core.model import EchoModel, Model
from .core.pricing import BudgetExceeded, CostTracker
from .core.types import RunRecord
from .estimate import estimate_run
from .reporting.html_report import Reporter, load_records


def _build_model(model_cfg, dry_run: bool, cost_tracker=None, pricing_overrides=None) -> Model:
    if dry_run:
        m = EchoModel(default='{"step_by_step_thinking": "dry run", "answer": "0"}')
        m.name = f"{model_cfg.name} (dry-run)"
        return m
    from .models.claude import build_model

    return build_model(model_cfg, cost_tracker=cost_tracker, pricing_overrides=pricing_overrides)


class RunAborted(RuntimeError):
    """Too many calls failed for the resulting numbers to mean anything."""


# Where to get a key, per provider. A missing key is the single most likely reason a run
# fails to start, and "set $GEMINI_API_KEY" is not much help if you don't know where one
# comes from.
_KEY_SOURCES = {
    "anthropic": "https://platform.claude.com/settings/keys",
    "gemini": "https://aistudio.google.com/apikey  (free tier available)",
    "openai": "https://platform.openai.com/api-keys",
}


def _preflight_api_keys(cfg: RunConfig) -> None:
    """Fail on every missing key at once, before anything is created or spent.

    Previously the grader's key was checked when the grader was built — after the run
    directory had been made, leaving an empty results dir behind — and the models under
    test were not checked until later still. With two providers in play that is two
    chances to get most of the way into a run and stop.
    """
    needed: dict[str, str] = {}   # env var -> provider
    for m in [*cfg.models_under_test, cfg.grader.model]:
        if m is None:
            continue
        if not m.api_key():
            needed[m.api_key_env] = getattr(m, "provider", "anthropic")
    if not needed:
        return
    lines = [
        f"  export {env}=...      # {provider}: {_KEY_SOURCES.get(provider, '')}".rstrip()
        for env, provider in sorted(needed.items())
    ]
    raise SystemExit(
        "missing API key(s) for this run:\n" + "\n".join(lines)
        + "\n\nRun with --estimate to price the run without a key, or --dry-run to "
        "exercise the pipeline with a stub model."
    )


def run(cfg: RunConfig, limit: int | None = None, dry_run: bool = False,
        run_dir: Path | None = None, estimate_only: bool = False,
        allow_failures: bool = False) -> Path | dict:
    plugin = registry.get(cfg.benchmark)
    aggregator = (
        plugin.aggregator_factory(plugin.strata_keys)
        if plugin.aggregator_factory
        else MetricAggregator(strata_keys=plugin.strata_keys)
    )

    loader = plugin.loader_factory(cfg)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    examples = loader.load(cfg.data_dir, subset=cfg.subset, sample_size=cfg.sample_size, seed=cfg.seed)
    if limit:
        examples = examples[:limit]
    if not examples:
        raise SystemExit("no examples loaded — check `subset` / data_dir in the config")
    print(f"[evalkit] {cfg.benchmark}: {len(examples)} examples")

    from .estimate import format_estimate

    est = estimate_run(cfg, examples, plugin)
    print(format_estimate(est))
    if estimate_only:
        return est
    if cfg.max_spend_usd and est.get("total_usd", 0) > cfg.max_spend_usd:
        print(
            f"[evalkit] WARNING: the estimate (${est['total_usd']:,.2f}) exceeds max_spend_usd "
            f"(${cfg.max_spend_usd:.2f}). The run will stop when the cap is hit; "
            f"lower `sample_size` or use --limit for a complete but smaller run."
        )

    if not dry_run:
        _preflight_api_keys(cfg)

    stamp = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    run_dir = run_dir or (cfg.output_dir / cfg.benchmark / stamp)
    run_dir.mkdir(parents=True, exist_ok=True)

    cache = ResponseCache(cfg.resolved_cache_path()) if cfg.cache_responses else None
    tracker = CostTracker(max_spend_usd=cfg.max_spend_usd)
    if cfg.max_spend_usd:
        print(f"[evalkit] budget cap: ${cfg.max_spend_usd:.2f}")

    grader_model = None
    if cfg.grader.type == "llm_judge":
        if cfg.grader.model is None:
            raise SystemExit("grader.type=llm_judge requires grader.model in the config")
        grader_model = _build_model(cfg.grader.model, dry_run, tracker, cfg.pricing)
        if cache:
            grader_model = CachedModel(grader_model, cache, f"{cfg.benchmark}-judge")

    grader = plugin.grader_factory(cfg, grader_model)
    env_factory = plugin.env_factory

    records_by_model: dict[str, list[RunRecord]] = {}
    summaries: list[dict] = []

    for model_cfg in cfg.models_under_test:
        model = _build_model(model_cfg, dry_run, tracker, cfg.pricing)
        model_name = model.name
        if cache:
            model = CachedModel(model, cache, cfg.benchmark)
        executor = plugin.executor_factory(cfg, model_cfg)

        model_dir = run_dir / _slug(model_name)
        model_dir.mkdir(parents=True, exist_ok=True)
        raw_path = model_dir / "raw_results.jsonl"

        # Agentic benchmarks own stateful environments -> run serially per env.
        concurrency = 1 if env_factory else max(1, cfg.concurrency)
        env = env_factory(cfg) if env_factory else None

        def work(ex):
            trace = executor.run(ex, model, env=env)
            return RunRecord(ex, trace, grader.grade(ex, trace), model_name)

        records: list[RunRecord] = []
        try:
            with open(raw_path, "w", encoding="utf-8") as f:
                if concurrency == 1:
                    for ex in tqdm(examples, total=len(examples), desc=model_name):
                        try:
                            rec = work(ex)
                        except BudgetExceeded as e:
                            print(f"\n[evalkit] {e}")
                            break
                        records.append(rec)
                        f.write(json.dumps(rec.to_dict(), default=str) + "\n")
                else:
                    with ThreadPoolExecutor(max_workers=concurrency) as pool:
                        futures = {pool.submit(work, ex): ex for ex in examples}
                        try:
                            for fut in tqdm(as_completed(futures), total=len(futures), desc=model_name):
                                try:
                                    rec = fut.result()
                                except BudgetExceeded as e:
                                    print(f"\n[evalkit] {e}")
                                    for pending in futures:
                                        pending.cancel()
                                    break
                                except Exception:
                                    traceback.print_exc()
                                    continue
                                records.append(rec)
                                f.write(json.dumps(rec.to_dict(), default=str) + "\n")
                        finally:
                            pool.shutdown(wait=False, cancel_futures=True)
        finally:
            if env is not None:
                env.close()

        order = {e.id: i for i, e in enumerate(examples)}
        records.sort(key=lambda r: order.get(r.example.id, 0))
        records_by_model[model_name] = records

        health = check_call_health(records, examples)
        summary = aggregator.summarize(records, cfg.benchmark, model_name)
        if isinstance(model, CachedModel):
            summary["cache"] = {"hits": model.hits, "misses": model.misses}
        summary["spend"] = tracker.summary()
        summary["call_health"] = health
        if health["responses_truncated"]:
            print(
                f"[evalkit] WARNING: {health['responses_truncated']} response(s) hit max_tokens "
                f"and were graded as if complete — raise models_under_test.max_tokens"
            )
        if health["judge_failures"]:
            print(
                f"[evalkit] WARNING: {health['judge_failures']} of {health['judge_calls']} judge "
                f"calls failed to parse and were scored as criteria_met=false"
            )
        if not health["ok"] and not (dry_run or tracker.tripped or allow_failures):
            (model_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
            raise RunAborted(
                f"aborting: {health['model_call_failures']}/{len(records)} model calls and "
                f"{health['judge_failures']}/{health['judge_calls']} judge calls failed, above the "
                f"{health['threshold']:.0%} threshold. A score built from failures looks exactly "
                f"like a real low score, so it is not being reported. Raw results and call_health "
                f"are in {model_dir}. Re-run to use the response cache for what succeeded, or pass "
                f"--allow-failures if you have decided the failures are acceptable."
            )
        (model_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        summaries.append(summary)
        print(
            f"[evalkit] {model_name}: {summary['overall']['score']:.3f} "
            f"(n={summary['overall']['n']}) — spend so far ${tracker.total_usd:.2f}"
        )
        if tracker.tripped:
            print("[evalkit] budget exhausted; skipping any remaining models")
            break

    _write_report(cfg, plugin, records_by_model, summaries, run_dir)
    combined = MetricAggregator.combine(summaries)
    combined["spend"] = tracker.summary()
    (run_dir / "all_summary.json").write_text(json.dumps(combined, indent=2), encoding="utf-8")
    if cache:
        cache.close()
    _print_spend(tracker)
    print(f"[evalkit] wrote {run_dir}")
    return run_dir


def _print_spend(tracker: CostTracker) -> None:
    s = tracker.summary()
    if not s["by_model"]:
        return
    print(f"[evalkit] total spend: ${s['total_usd']:.4f}")
    for name, v in s["by_model"].items():
        cached = v["cache_read_input_tokens"]
        note = f", {cached:,} cached-read tok" if cached else ""
        print(
            f"           {name}: {v['calls']} calls, {v['input_tokens']:,} in / "
            f"{v['output_tokens']:,} out{note} → ${v['cost_usd']:.4f}"
        )


def _write_report(cfg, plugin, records_by_model, summaries, run_dir: Path) -> None:
    reporter = Reporter(
        renderers=plugin.renderers,
        primary_strata=(plugin.strata_keys[0] if plugin.strata_keys else "category"),
    )
    reporter.build(
        records_by_model,
        summaries,
        benchmark=cfg.benchmark,
        out_path=run_dir / "report.html",
        title=cfg.report_title or f"{cfg.benchmark} — {', '.join(records_by_model)}",
        notes=plugin.notes,
        config_snapshot=json.loads(cfg.model_dump_json()),
    )


def report_only(cfg: RunConfig, run_dir: Path) -> Path:
    """Re-render report.html + summaries from existing raw_results.jsonl."""
    plugin = registry.get(cfg.benchmark)
    aggregator = (
        plugin.aggregator_factory(plugin.strata_keys)
        if plugin.aggregator_factory
        else MetricAggregator(strata_keys=plugin.strata_keys)
    )
    records_by_model, summaries = {}, []
    for raw in sorted(run_dir.glob("*/raw_results.jsonl")):
        records = load_records(raw)
        if not records:
            continue
        name = records[0].model_name
        records_by_model[name] = records
        summaries.append(aggregator.summarize(records, cfg.benchmark, name))
    if not records_by_model:
        raise SystemExit(f"no raw_results.jsonl under {run_dir}")
    _write_report(cfg, plugin, records_by_model, summaries, run_dir)
    print(f"[evalkit] re-rendered {run_dir / 'report.html'}")
    return run_dir


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-._" else "-" for c in s)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="evalkit")
    p.add_argument("--config", required=True)
    p.add_argument("--limit", type=int, default=None, help="cap examples (smoke tests)")
    p.add_argument("--dry-run", action="store_true", help="use a stub model; no API calls")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--output-dir", default=None)
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--run-dir", default=None, help="required with --report-only")
    p.add_argument("--list", action="store_true", help="list registered benchmarks and exit")
    p.add_argument("--estimate", action="store_true",
                   help="print a projected cost and exit without calling the API")
    p.add_argument("--max-spend", type=float, default=None,
                   help="hard USD cap for this run (overrides max_spend_usd in the config)")
    p.add_argument("--allow-failures", action="store_true",
                   help="report a score even when >10%% of model or judge calls failed "
                        "(default is to abort, because failures are indistinguishable "
                        "from a genuine low score in the summary)")
    args = p.parse_args(argv)

    if args.list:
        print("\n".join(registry.available()))
        return 0

    cfg = RunConfig.from_yaml(args.config)
    if args.no_cache:
        cfg.cache_responses = False
    if args.output_dir:
        cfg.output_dir = Path(args.output_dir)
    if args.max_spend is not None:
        cfg.max_spend_usd = args.max_spend

    if args.report_only:
        if not args.run_dir:
            p.error("--report-only requires --run-dir")
        report_only(cfg, Path(args.run_dir))
        return 0

    try:
        run(cfg, limit=args.limit, dry_run=args.dry_run,
            run_dir=Path(args.run_dir) if args.run_dir else None,
            estimate_only=args.estimate, allow_failures=args.allow_failures)
    except RunAborted as e:
        print(f"\n[evalkit] {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
