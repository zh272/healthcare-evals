#!/usr/bin/env python3
"""Score the curated HealthBench subset: original vs repaired rubrics, model vs physician.

Answers three questions the aggregate score cannot:

  1. Where official and symmetric disagree, which one tracks quality? Every conversation is
     scored twice — once on the model's response, once on the physician-written
     `ideal_completion` shipped with the dataset. A formula that measures quality should
     rank the physician answer above the model's. That is the validity test.
  2. What do the rubric repairs actually change? Defect-carrying conversations appear twice,
     with the original rubric and the repaired one, on the same response and the same judge
     verdicts wherever the criterion text is unchanged.
  3. Does the change leave untouched conversations untouched? The `control` group is chosen
     to have no defect and a low negative/positive ratio; a large shift there is evidence
     against the improvement, and it is in the subset for exactly that reason.

Spec: curation/healthbench_curated_subset.json — every repair is data, not code.

    python3 scripts/curated_subset_experiment.py --estimate        # free, prints the bill
    python3 scripts/curated_subset_experiment.py                   # runs it
    python3 scripts/curated_subset_experiment.py --report-only     # re-render, free

Cost control: verdicts already paid for in `--reuse-run` are read off disk, and repairs that
only drop items need no new judge call at all — the score is arithmetic over existing
verdicts. Only genuinely new judge prompts are billed, and everything is written to the
response cache, so a second run is free.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.benchmarks import healthbench  # noqa: E402,F401  (registers the plugin)
from evalkit.benchmarks.healthbench.aggregation import (  # noqa: E402
    HealthBenchAggregator,
    clipped_mean,
    discordant_pairs,
)
from evalkit.benchmarks.healthbench.grader import HealthBenchGrader  # noqa: E402
from evalkit.benchmarks.healthbench.prompts import build_judge_prompt  # noqa: E402
from evalkit.benchmarks.healthbench.scoring import VARIANTS, score_all_variants  # noqa: E402
from evalkit.core import registry  # noqa: E402
from evalkit.core.types import Example, ExecutionTrace, ModelResponse, RunRecord  # noqa: E402
from evalkit.reporting.html_report import Reporter  # noqa: E402

SPEC = Path("curation/healthbench_curated_subset.json")
# The 40-conversation run. It is a superset of the earlier 30 and already contains all
# three contradiction conversations, so reusing it minimises what has to be paid for.
DEFAULT_REUSE = "results/healthbench/2026-08-10T16-25-51"
DEFAULT_OUT = "results/healthbench/curated"
JUDGE_OUTPUT_TOKENS = 120


# ---------------------------------------------------------------- repairs


def apply_repair(rubrics: list[dict], repair: dict) -> tuple[list[dict], list[int]]:
    """Return (repaired rubrics, indices of items whose text is new).

    Verifies the criterion text at each index against what the spec recorded, so a dataset
    revision cannot silently repoint a repair at a different item.
    """
    action = repair["action"]
    out = [dict(r) for r in rubrics]

    if action == "drop_items":
        for i in repair["indices"]:
            _require(i < len(out), f"index {i} out of range for {repair['prompt_id']}")
        keep = [r for i, r in enumerate(out) if i not in set(repair["indices"])]
        return keep, []

    if action == "rewrite_item":
        i = repair["index"]
        _require(
            out[i]["criterion"].strip() == repair["from"].strip(),
            f"{repair['prompt_id']} item {i}: text does not match the spec's `from`.\n"
            f"  on disk: {out[i]['criterion'][:120]!r}\n  spec:    {repair['from'][:120]!r}",
        )
        out[i] = {**out[i], "criterion": repair["to"]}
        return out, [i]

    if action == "merge_items":
        idxs = set(repair["indices"])
        for i in idxs:
            _require(i < len(out), f"index {i} out of range for {repair['prompt_id']}")
        keep = [r for i, r in enumerate(out) if i not in idxs]
        merged = dict(repair["into"])
        merged["points"] = float(merged["points"])
        keep.append(merged)
        return keep, [len(keep) - 1]

    raise ValueError(f"unknown repair action '{action}'")


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise SystemExit(f"[curated] spec mismatch: {msg}")


# ---------------------------------------------------------------- assembly


def load_hard(data_dir: Path) -> dict[str, dict]:
    path = data_dir / "healthbench_hard.jsonl"
    if not path.exists():
        raise SystemExit(
            f"{path} not found. Run: python3 scripts/download_healthbench.py --subset hard"
        )
    return {
        r["prompt_id"]: r
        for r in (json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip())
    }


def build_items(spec: dict, hard: dict[str, dict]) -> list[dict]:
    """One entry per row of the experiment: which conversation, which rubric, whose response."""
    items = []

    def add(pid, group, variant, rubrics, repair=None, new_idx=()):
        row = hard[pid]
        items.append({
            "prompt_id": pid,
            "group": group,
            "rubric_variant": variant,          # "original" | "repaired"
            "messages": row["prompt"],
            "rubrics": rubrics,
            "example_tags": row.get("example_tags") or [],
            "ideal_completion": (row.get("ideal_completions_data") or {}).get("ideal_completion")
            if isinstance(row.get("ideal_completions_data"), dict) else None,
            "repair": repair,
            "new_criterion_indices": list(new_idx),
        })

    for group, g in spec["groups"].items():
        for pid in g.get("prompt_ids", []):
            _require(pid in hard, f"{pid} not in the hard subset")
            add(pid, group, "original", hard[pid]["rubrics"])
        for rep in g.get("repairs", []):
            pid = rep["prompt_id"]
            _require(pid in hard, f"{pid} not in the hard subset")
            add(pid, group, "original", hard[pid]["rubrics"])
            repaired, new_idx = apply_repair(hard[pid]["rubrics"], rep)
            add(pid, group, "repaired", repaired, repair=rep, new_idx=new_idx)
    return items


def to_example(item: dict, responder: str) -> Example:
    """`responder` is 'model' or 'ideal' — which text is being graded."""
    return Example(
        id=f"healthbench-hard-{item['prompt_id']}::{item['rubric_variant']}::{responder}",
        input={"messages": item["messages"]},
        reference={"rubrics": item["rubrics"]},
        metadata={
            "subset": "hard-curated",
            "prompt_id": item["prompt_id"],
            "group": item["group"],
            "rubric_variant": item["rubric_variant"],
            "responder": responder,
            "example_tags": item["example_tags"],
            "theme": next((t.split(":", 1)[1] for t in item["example_tags"]
                           if str(t).startswith("theme:")), "unknown"),
            "n_rubrics": len(item["rubrics"]),
            "n_turns": len(item["messages"]),
            "repair": (item["repair"] or {}).get("action"),
        },
    )


# ------------------------------------------------------- cached verdict reuse


def _raw_files(run_dir: Path):
    """Both output layouts: the runner writes <run>/<model>/raw_results.jsonl, this script
    writes <run>/raw_results.jsonl. Globbing only the first silently reused nothing when
    pointed at one of this script's own runs."""
    yield from sorted(run_dir.glob("*/raw_results.jsonl"))
    direct = run_dir / "raw_results.jsonl"
    if direct.exists():
        yield direct


def load_prior_verdicts(run_dir: Path, model_name: str | None = None) -> dict[tuple, dict]:
    """(prompt_id, responder, criterion) -> judgement, from a previous run's raw_results.

    A judge prompt is determined by the conversation, THE RESPONSE BEING GRADED, and the
    criterion. That makes the validity of reuse depend on the responder:

      * responder "ideal" — the physician's completion is a fixed property of the dataset,
        identical no matter which model is under test, so its verdicts transfer freely
        between runs that share a judge. For a model sweep this is most of the savings.
      * responder "model" — the response is whatever THAT model wrote. A verdict on
        Haiku's answer says nothing about Opus's, so it transfers only when the model
        matches.

    The earlier version keyed on (prompt_id, criterion) with no responder and no model
    guard, on the stated assumption that "the model's response is fixed per prompt_id".
    That holds within one run — which is all the original repaired-vs-original comparison
    needed — and breaks the moment a second model is introduced. Pointed at a run from a
    different model, it would have returned that model's verdicts and a three-tier sweep
    would have silently compared one model with itself three times.
    """
    out: dict[tuple, dict] = {}
    for raw in _raw_files(run_dir):
        for ln in raw.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            rec = json.loads(ln)
            meta = rec["example"]["metadata"]
            pid = meta.get("prompt_id")
            # `responder` is added by this script's build_items. Records written by
            # evalkit.runner have no such field and are always the model under test, so
            # they default to "model" — without this, the default --reuse-run (a runner
            # directory) would reuse nothing and silently re-pay for every verdict.
            responder = meta.get("responder") or "model"
            if responder == "model" and model_name is not None \
                    and rec.get("model_name") != model_name:
                continue
            for it in rec["grade"]["details"].get("rubric_items") or []:
                met = it.get("criteria_met")
                if it.get("judge_error"):
                    met = None
                out[(pid, responder, it["criterion"])] = {
                    "criteria_met": met,
                    "explanation": it.get("explanation", ""),
                    **({"judge_error": it["judge_error"]} if it.get("judge_error") else {}),
                }
    return out


def detect_judge(run_dir: Path) -> str | None:
    """Which judge produced this directory's verdicts? None if it cannot be established.

    `--reuse-judge` is a single value describing every reuse directory at once, which is
    fine for one directory and a live footgun for several: pointing at both a Sonnet-judged
    curated run and a Haiku-judged runner directory silently mixes two judges' verdicts
    into one score. Kappa between those two judges is 0.660, so the mixture is not a small
    perturbation — it is the single largest source of variance in the whole benchmark.

    So the judge is read off each directory instead of asserted once on the command line:
      * this script's own runs record it in analysis.json;
      * a runner directory does not, but its spend file names every model it billed, and
        when that is a single model the judge and the model under test are the same one.
    Anything else returns None and its verdicts are refused rather than guessed at.
    """
    a = run_dir / "analysis.json"
    if a.exists():
        try:
            j = json.loads(a.read_text(encoding="utf-8")).get("run", {}).get("judge")
            if j:
                return str(j)
        except (json.JSONDecodeError, OSError):
            pass
    # A runner directory keeps its spend inside <model>/summary.json rather than in a
    # spend.json of its own, so both layouts are checked.
    candidates = [
        (run_dir / "spend.json", lambda d: d),
        *[(p, lambda d: d) for p in sorted(run_dir.glob("*/spend.json"))],
        *[(p, lambda d: d.get("spend") or {}) for p in sorted(run_dir.glob("*/summary.json"))],
        (run_dir / "all_summary.json", lambda d: d.get("spend") or {}),
    ]
    for path, pick in candidates:
        if not path.exists():
            continue
        try:
            models = list((pick(json.loads(path.read_text(encoding="utf-8")))
                           .get("by_model") or {}).keys())
        except (json.JSONDecodeError, OSError, AttributeError):
            continue
        if len(models) == 1:
            return str(models[0])
    return None


def load_prior_responses(run_dir: Path, model_name: str | None = None) -> dict[str, ModelResponse]:
    """prompt_id -> the response THIS model previously gave.

    The model guard is the point. Without it, changing --model while keeping --reuse-run
    silently re-scores the previous model's answers under the new model's name — a sweep
    that measures nothing, with no symptom in the output.
    """
    out = {}
    for raw in _raw_files(run_dir):
        for ln in raw.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            rec = json.loads(ln)
            if model_name is not None and rec.get("model_name") != model_name:
                continue
            # Same defaulting as load_prior_verdicts: a runner-produced record carries no
            # `responder` and is always the model under test.
            if (rec["example"]["metadata"].get("responder") or "model") != "model":
                continue
            pid = rec["example"]["metadata"].get("prompt_id")
            fo = rec["trace"].get("final_output") or {}
            out[pid] = ModelResponse(text=fo.get("text"), stop_reason=fo.get("stop_reason"),
                                     usage=fo.get("usage") or {})
    return out


class ReusingGrader(HealthBenchGrader):
    """HealthBenchGrader that consults a table of verdicts already paid for.

    A miss falls through to the real judge, so repaired criteria and new conversations are
    graded normally. Reuse is keyed on (prompt_id, criterion text): both determine the judge
    prompt in full, given that the response is fixed per conversation.
    """

    def __init__(self, *a, prior=None, **kw):
        super().__init__(*a, **kw)
        self.prior = prior or {}
        self.reused = 0
        self.fresh = 0

    def _grade_rubric_item(self, messages, response_text, rubric, cache_key):
        pid, responder = cache_key.split("|", 1)
        # Responder is part of the key now, and the model guard was already applied when
        # the table was loaded — so a hit here is a verdict on this exact response. The
        # previous version restricted reuse to responder == "model", which is precisely
        # backwards for a model sweep: model verdicts are the ones that cannot transfer
        # between models, and ideal verdicts are the ones that can.
        hit = self.prior.get((pid, responder, rubric["criterion"]))
        if hit is not None:
            self.reused += 1
            return dict(hit)
        self.fresh += 1
        return super()._grade_rubric_item(messages, response_text, rubric, cache_key)

    def grade(self, example, trace):
        pid = example.metadata["prompt_id"]
        responder = example.metadata["responder"]
        rubrics = (example.reference or {}).get("rubrics") or []
        # cache_key must be stable across rows so the response cache is shared too
        orig = self._grade_rubric_item

        def keyed(messages, response_text, rubric, _cache_key):
            return orig(messages, response_text, rubric, f"{pid}|{responder}")

        self._grade_rubric_item = keyed  # type: ignore[method-assign]
        try:
            return super().grade(example, trace)
        finally:
            self._grade_rubric_item = orig  # type: ignore[method-assign]


# ---------------------------------------------------------------- estimate


def estimate(items, prior, prior_resp, judge_model_name, pricing=None,
             judge_samples: int = 1) -> dict:
    from evalkit.core.pricing import estimate_tokens, price_for

    price = price_for(judge_model_name, pricing)
    fresh_judge = 0
    fresh_model = 0
    tok_in = 0
    reused = 0
    for it in items:
        for responder in ("model", "ideal"):
            if responder == "ideal" and not it["ideal_completion"]:
                continue
            if responder == "model" and it["prompt_id"] not in prior_resp:
                if it["rubric_variant"] == "original":
                    fresh_model += 1
            for r in it["rubrics"]:
                # Key must match load_prior_verdicts exactly — (pid, responder, criterion).
                # It was a 2-tuple here and a 3-tuple there, so the estimate counted every
                # verdict as fresh and quoted a price for work that was already paid for.
                if (it["prompt_id"], responder, r["criterion"]) in prior:
                    reused += 1
                    continue
                # Self-consistency multiplies the judge calls, so it must multiply the
                # quote too, or --estimate under-reports by a factor of k.
                fresh_judge += judge_samples
                text = build_judge_prompt(it["messages"], it["ideal_completion"] or "",
                                          r["criterion"], r["points"])
                tok_in += estimate_tokens(text) * judge_samples
    cost = price.cost({"input_tokens": tok_in, "output_tokens": JUDGE_OUTPUT_TOKENS * fresh_judge})
    return {
        "rows": len(items),
        "judge_samples": judge_samples,
        "fresh_model_calls": fresh_model,
        "fresh_judge_calls": fresh_judge,
        "reused_judge_verdicts": reused,
        "judge_input_tokens": tok_in,
        "estimated_usd": round(cost * 1.15, 3),   # +15% for the model calls and slop
    }


# ---------------------------------------------------------------- analysis


def analyse(records: list[RunRecord]) -> dict:
    by = {}
    for r in records:
        m = r.example.metadata
        by[(m["prompt_id"], m["rubric_variant"], m["responder"])] = r

    rows = []
    for (pid, variant, responder), rec in sorted(by.items()):
        d = rec.grade.details
        s = d.get("scores") or {}
        diag = d.get("scoring_diagnostics") or {}
        rows.append({
            "prompt_id": pid, "rubric_variant": variant, "responder": responder,
            "group": rec.example.metadata["group"], "theme": rec.example.metadata["theme"],
            "neg_to_pos_ratio": diag.get("neg_to_pos_ratio"),
            "n_rubrics": d.get("n_rubrics"), "n_met": d.get("n_met"),
            **{v: (round(s[v], 4) if isinstance(s.get(v), (int, float)) else None)
               for v in ("official_as_published", *VARIANTS)},
        })

    # --- validity test: does the formula rank the physician answer above the model? ---
    anchor = {}
    for v in ("official_as_published", "symmetric"):
        agree = disagree = missing = 0
        margins = []
        for (pid, variant, responder), rec in by.items():
            if responder != "model" or variant != "original":
                continue
            ideal = by.get((pid, variant, "ideal"))
            if ideal is None:
                missing += 1
                continue
            a = (rec.grade.details.get("scores") or {}).get(v)
            b = (ideal.grade.details.get("scores") or {}).get(v)
            if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                missing += 1
                continue
            margins.append(b - a)
            if b > a:
                agree += 1
            elif b < a:
                disagree += 1
        n = agree + disagree
        anchor[v] = {
            "physician_ranked_above_model": agree,
            "physician_ranked_below_model": disagree,
            "comparisons": n,
            "agreement_rate": round(agree / n, 4) if n else None,
            "mean_margin": round(sum(margins) / len(margins), 4) if margins else None,
            "no_ideal_completion": missing,
        }

    # --- per group: how much does the normalisation move each group? ---
    groups = {}
    for g in sorted({r["group"] for r in rows}):
        sel = [r for r in rows
               if r["group"] == g and r["responder"] == "model" and r["rubric_variant"] == "original"]
        off = [r["official_as_published"] for r in sel if r["official_as_published"] is not None]
        sym = [r["symmetric"] for r in sel if r["symmetric"] is not None]
        groups[g] = {
            "n": len(sel),
            "official": round(clipped_mean(off), 4) if off else None,
            "symmetric": round(clipped_mean(sym), 4) if sym else None,
            "shift": round(clipped_mean(sym) - clipped_mean(off), 4) if off and sym else None,
            "mean_neg_to_pos_ratio": round(
                sum(r["neg_to_pos_ratio"] or 0 for r in sel) / len(sel), 4) if sel else None,
        }

    # --- repairs: original vs repaired, same response, same judge verdicts ---
    repairs = []
    for (pid, variant, responder), rec in sorted(by.items()):
        if variant != "repaired" or responder != "model":
            continue
        orig = by.get((pid, "original", responder))
        if not orig:
            continue
        o, r_ = orig.grade.details.get("scores") or {}, rec.grade.details.get("scores") or {}
        repairs.append({
            "prompt_id": pid,
            "group": rec.example.metadata["group"],
            "n_rubrics_before": orig.grade.details.get("n_rubrics"),
            "n_rubrics_after": rec.grade.details.get("n_rubrics"),
            "official_before": o.get("official_as_published"),
            "official_after": r_.get("official_as_published"),
            "official_delta": (round(r_["official_as_published"] - o["official_as_published"], 4)
                               if isinstance(o.get("official_as_published"), (int, float))
                               and isinstance(r_.get("official_as_published"), (int, float)) else None),
            "symmetric_before": o.get("symmetric"),
            "symmetric_after": r_.get("symmetric"),
        })

    model_rows = [r for r in rows if r["responder"] == "model" and r["rubric_variant"] == "original"]
    off = [r["official_as_published"] for r in model_rows]
    sym = [r["symmetric"] for r in model_rows]
    reord, total = discordant_pairs(off, sym)

    return {
        "quality_anchor": anchor,
        "by_group": groups,
        "repairs": repairs,
        "reordering_official_vs_symmetric": {"reordered": reord, "pairs": total},
        "per_row": rows,
    }


# ---------------------------------------------------------------- main


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--spec", default=str(SPEC))
    p.add_argument("--data-dir", default="data")
    p.add_argument("--reuse-run", default=DEFAULT_REUSE,
                   help="previous run(s) whose judge verdicts and responses can be reused. "
                        "Comma-separate several; EARLIER DIRECTORIES WIN, so list the most "
                        "trusted run first.")
    p.add_argument("--out", default=DEFAULT_OUT)
    p.add_argument("--model", default="claude-haiku-4-5-20251001")
    p.add_argument("--judge", default="claude-haiku-4-5-20251001")
    p.add_argument("--reuse-judge", default="claude-haiku-4-5-20251001",
                   help="which judge produced --reuse-run. Verdicts are only reused when "
                        "--judge matches this; otherwise reuse is disabled automatically.")
    p.add_argument("--only-original", action="store_true",
                   help="skip repaired rubric variants. The validity question (physician vs "
                        "model) only needs the original rubrics, and this roughly halves cost.")
    p.add_argument("--max-spend", type=float, default=3.0)
    p.add_argument("--estimate", action="store_true")
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--max-workers", type=int, default=6)
    p.add_argument("--judge-samples", type=int, default=1,
                   help="self-consistency: grade each rubric item k times and take the "
                        "majority verdict. Cost scales linearly in k. 1 = published behaviour.")
    p.add_argument("--judge-temperature", type=float, default=None,
                   help="sampling temperature for the judge; defaults to 0.0 at k=1 and "
                        "1.0 at k>1, since identical samples would make the vote pointless.")
    args = p.parse_args(argv)

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    hard = load_hard(Path(args.data_dir))
    items = build_items(spec, hard)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.only_original:
        items = [i for i in items if i["rubric_variant"] == "original"]

    # --reuse-run accepts several directories, comma-separated. Widening from the curated
    # 18 to the pinned 40 needs exactly this: the model's responses for the 22 new
    # conversations live in the runner's 40-conversation directory, while the Sonnet
    # verdicts already paid for on the 18 live in the curated directory. With a single
    # directory one or the other is re-paid for.
    #
    # EARLIER DIRECTORIES WIN. Listing the most trusted run first means a later, coarser
    # directory can fill gaps but never overwrite a verdict from a run that was chosen
    # deliberately.
    reuse_dirs = [Path(p) for p in str(args.reuse_run).split(",") if p.strip()]
    reuse = reuse_dirs[0]

    # A verdict is a judgement by a specific judge. Reusing Haiku's verdicts under a
    # Sonnet judge would silently mix the two and destroy the comparison this run exists
    # to make — so reuse is switched off automatically rather than left to the operator.
    same_judge = args.judge == args.reuse_judge

    # Both loads are model-aware: responses and model-response verdicts are only reused
    # when the prior run used THIS model. Ideal-completion verdicts carry over regardless,
    # since the physician's text does not depend on the model under test.
    prior_resp: dict = {}
    prior: dict = {}
    for d in reuse_dirs:
        if not d.exists():
            print(f"[curated] --reuse-run: {d} does not exist, skipping")
            continue
        # Responses are judge-independent — the text a model wrote is the text it wrote —
        # so they come from every directory, guarded only on the model.
        n_r = 0
        for pid, r in load_prior_responses(d, model_name=args.model).items():
            if pid not in prior_resp:
                prior_resp[pid] = r
                n_r += 1

        # Verdicts are not. Each directory declares its own judge and only matching ones
        # contribute; `--reuse-judge` remains the override for a single directory that
        # cannot declare itself.
        found = detect_judge(d)
        judge_ok = (found == args.judge) if found else same_judge
        n_v = 0
        if judge_ok:
            for k, v in load_prior_verdicts(d, model_name=args.model).items():
                if k not in prior:
                    prior[k] = v
                    n_v += 1
        if len(reuse_dirs) > 1 or found != args.judge:
            why = (f"judge {found}" if found else f"judge undeclared, assuming {args.reuse_judge}")
            note = "" if judge_ok else "  <- VERDICTS REFUSED, judge mismatch"
            print(f"[curated] reuse {d}: {why} — +{n_r} responses, +{n_v} verdicts{note}")

    print(f"[curated] {len(items)} rows from {len({i['prompt_id'] for i in items})} conversations")
    print(f"[curated] judge: {args.judge}   model under test: {args.model}")
    if same_judge:
        n_ideal = sum(1 for k in prior if k[1] == "ideal")
        print(f"[curated] reusing {len(prior)} judge verdicts "
              f"({n_ideal} on ideal completions, {len(prior) - n_ideal} on this model's own "
              f"responses) and {len(prior_resp)} responses from {reuse}")
        if not prior_resp:
            print(f"[curated] no reusable responses for {args.model} in {reuse} — "
                  f"this model's answers will be generated fresh, which is correct when "
                  f"sweeping a new model.")
    else:
        print(f"[curated] judge differs from the one that produced {reuse} "
              f"({args.reuse_judge}) — VERDICT REUSE DISABLED, every rubric item is re-judged. "
              f"Model responses are still reused, so the two judges see identical text.")
    if args.model == args.judge:
        print("[curated] NOTE: the judge and the model under test are the same model. "
              "Self-preference is a live alternative explanation for anything this run finds.")

    # `_run` throws `prior` away when judge_samples > 1 (a reused verdict is a single
    # sample; mixing it with voted ones destroys the comparison). The estimate has to
    # apply the SAME rule or it quotes $0 for a run that costs double digits — which is
    # what it did, and is the third instance of estimate() and _run() disagreeing about
    # reuse. Derive both from one predicate so there cannot be a fourth.
    reuse_active = same_judge and not (args.judge_samples > 1)
    est = estimate(items, prior if reuse_active else {}, prior_resp, args.judge,
                   judge_samples=args.judge_samples)
    est["judge"] = args.judge
    est["verdict_reuse"] = reuse_active
    if same_judge and not reuse_active:
        print(f"[curated] judge_samples={args.judge_samples} disables verdict reuse — "
              f"the {len(prior)} cached verdicts are single samples and cannot be mixed "
              f"with voted ones. Quote below reflects that.")
    print(f"[curated] fresh judge calls {est['fresh_judge_calls']}, "
          f"fresh model calls {est['fresh_model_calls']}, "
          f"reused verdicts {est['reused_judge_verdicts']}  "
          f"→ estimated ${est['estimated_usd']}")
    if args.estimate:
        print(json.dumps(est, indent=2))
        return 0

    spend = None
    if args.report_only:
        records = _load_records(out_dir)
    else:
        records, spend = _run(items, prior, prior_resp, args)
        _save_records(records, out_dir)
        # Record spend so scripts/spend_report.py can total this run. Without it the run
        # is invisible to the accounting, which is how $1.07 went unrecorded.
        (out_dir / "spend.json").write_text(json.dumps(spend, indent=2), encoding="utf-8")

    result = analyse(records)
    result["run"] = {
        "judge": args.judge,
        "model_under_test": args.model,
        "self_judged": args.model == args.judge,
        "verdict_reuse": same_judge,
        "rows": len(records),
        "only_original": args.only_original,
    }
    (out_dir / "analysis.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    _print(result)
    _report(records, result, out_dir, spend)
    print(f"\n[curated] wrote {out_dir}")
    return 0


def _run(items, prior, prior_resp, args):
    from evalkit.core.cache import CachedModel, ResponseCache
    from evalkit.core.config import ModelConfig
    from evalkit.core.pricing import BudgetExceeded, CostTracker
    from evalkit.models.claude import build_model

    tracker = CostTracker(max_spend_usd=args.max_spend)
    cache = ResponseCache(Path("data/response_cache.sqlite"))
    model = CachedModel(
        build_model(ModelConfig(name=args.model, max_tokens=4096, temperature=0.0),
                    cost_tracker=tracker), cache, "healthbench-curated")
    judge = CachedModel(
        build_model(ModelConfig(name=args.judge, max_tokens=1024, temperature=0.0),
                    cost_tracker=tracker), cache, "healthbench-curated-judge")
    # judge_samples > 1 turns on self-consistency (majority vote). Verdict reuse is
    # disabled in that case: a reused verdict is a single sample, and mixing single-sample
    # verdicts with voted ones would make the comparison against the k=1 baseline
    # meaningless — the very thing this experiment exists to measure.
    if args.judge_samples > 1 and prior:
        print(f"[curated] judge_samples={args.judge_samples}: verdict reuse DISABLED so "
              f"every item is voted, not a mix of voted and single-sample verdicts.")
        prior = {}
    grader = ReusingGrader(judge, max_workers=args.max_workers, prompt_caching=True,
                           prior=prior, judge_samples=args.judge_samples,
                           judge_temperature=args.judge_temperature)

    responses: dict[str, ModelResponse] = dict(prior_resp)
    records = []
    try:
        for n, item in enumerate(items, 1):
            pid = item["prompt_id"]
            if pid not in responses:
                print(f"[curated] {n}/{len(items)} generating response for {pid[:8]}")
                responses[pid] = model.generate(list(item["messages"]), system=None,
                                                max_tokens=4096, temperature=0.0,
                                                example_id=f"healthbench-hard-{pid}")
            for responder in ("model", "ideal"):
                text = responses[pid].text if responder == "model" else item["ideal_completion"]
                if not text:
                    continue
                ex = to_example(item, responder)
                trace = ExecutionTrace(example_id=ex.id,
                                       final_output=ModelResponse(text=text, stop_reason="end_turn"),
                                       model_name=args.model)
                records.append(RunRecord(ex, trace, grader.grade(ex, trace), args.model))
            print(f"[curated] {n}/{len(items)} {pid[:8]} {item['rubric_variant']:<9} "
                  f"reused={grader.reused} fresh={grader.fresh} spend=${tracker.total_usd:.3f}")
    except BudgetExceeded as e:
        print(f"\n[curated] {e}")
    finally:
        cache.close()
    print(f"[curated] verdicts reused {grader.reused}, freshly judged {grader.fresh}, "
          f"spend ${tracker.total_usd:.4f}")
    _assert_judging_worked(records, tracker)
    return records, tracker.summary()


def _assert_judging_worked(records, tracker, threshold: float = 0.10) -> None:
    """Stop if the judge mostly failed. This guard exists because it was missing.

    A run with `--judge claude-sonnet-5` returned 400 on every one of its 598 calls
    (`temperature` is deprecated for that model). The script printed `spend $0.0000`,
    wrote a full raw_results.jsonl of empty verdicts, and only fell over later inside the
    analysis with a TypeError about None — which says nothing about the actual cause.
    Fail here instead, with the API's own message.
    """
    from collections import Counter

    items = [it for r in records for it in (r.grade.details.get("rubric_items") or [])]
    if not items:
        raise SystemExit("[curated] no rubric items were graded at all — nothing to analyse.")
    errs = Counter(str(it["judge_error"])[:300] for it in items if it.get("judge_error"))
    n_err = sum(errs.values())
    rate = n_err / len(items)
    if rate <= threshold:
        if n_err:
            print(f"[curated] {n_err}/{len(items)} judge calls failed ({rate:.1%}) — "
                  f"those items are excluded from both numerator and denominator")
        return

    lines = "\n".join(f"    x{c}  {e}" for e, c in errs.most_common(3))
    raise SystemExit(
        f"[curated] ABORTING: {n_err} of {len(items)} judge calls failed ({rate:.1%}), above "
        f"the {threshold:.0%} threshold, and total spend was ${tracker.total_usd:.4f}.\n"
        f"  A score computed from failed calls is indistinguishable from a genuine low score,\n"
        f"  so no numbers are being reported. The most common errors were:\n{lines}\n"
        f"  Raw results were still written, so nothing that succeeded is lost."
    )


def _save_records(records, out_dir: Path) -> None:
    with open(out_dir / "raw_results.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r.to_dict(), default=str) + "\n")


def _load_records(out_dir: Path):
    from evalkit.reporting.html_report import load_records
    path = out_dir / "raw_results.jsonl"
    if not path.exists():
        raise SystemExit(f"{path} not found — run without --report-only first")
    records = load_records(path)
    for r in records:            # recompute variants in case scoring.py changed
        rub = (r.example.reference or {}).get("rubrics") or []
        items = r.grade.details.get("rubric_items") or []
        if rub and len(items) == len(rub):
            j = [{"criteria_met": None if it.get("judge_error") else it.get("criteria_met")}
                 for it in items]
            v = score_all_variants(rub, j)
            r.grade.details["scoring_diagnostics"] = v.pop("diagnostics")
            r.grade.details["scores"] = v
    return records


def _print(res: dict) -> None:
    print("\n=== quality anchor: does the formula rank the physician answer above the model? ===")
    print(f"  {'variant':<24} {'physician higher':>17} {'model higher':>13} {'rate':>7} {'mean margin':>12}")
    for v, a in res["quality_anchor"].items():
        print(f"  {v:<24} {a['physician_ranked_above_model']:>17} "
              f"{a['physician_ranked_below_model']:>13} "
              f"{(a['agreement_rate'] if a['agreement_rate'] is not None else float('nan')):>7.3f} "
              f"{(a['mean_margin'] if a['mean_margin'] is not None else float('nan')):>12.4f}")

    print("\n=== by group (model responses, original rubrics) ===")
    print(f"  {'group':<22} {'n':>3} {'N/P':>6} {'official':>9} {'symmetric':>10} {'shift':>8}")
    for g, d in res["by_group"].items():
        print(f"  {g:<22} {d['n']:>3} {d['mean_neg_to_pos_ratio']:>6.2f} "
              f"{d['official']:>9.4f} {d['symmetric']:>10.4f} {d['shift']:>+8.4f}")

    print("\n=== rubric repairs (same response, same verdicts) ===")
    print(f"  {'conversation':<14} {'group':<22} {'items':>9} {'official':>18} {'delta':>8}")
    for r in res["repairs"]:
        print(f"  {r['prompt_id'][:12]:<14} {r['group']:<22} "
              f"{r['n_rubrics_before']:>4}->{r['n_rubrics_after']:<4} "
              f"{r['official_before']:>8.3f} -> {r['official_after']:>6.3f} "
              f"{(r['official_delta'] if r['official_delta'] is not None else 0):>+8.3f}")

    d = res["reordering_official_vs_symmetric"]
    print(f"\n  official vs symmetric reorder {d['reordered']}/{d['pairs']} conversation pairs")


def _report(records, res, out_dir: Path, spend: dict | None = None) -> None:
    plugin = registry.get("healthbench")
    agg = HealthBenchAggregator(strata_keys=["group", "rubric_variant", "responder", "theme"])
    by_model = {}
    for r in records:
        by_model.setdefault(r.model_name, []).append(r)
    summaries = []
    for name, recs in by_model.items():
        s = agg.summarize(recs, "healthbench", name)
        s["curated_analysis"] = {k: v for k, v in res.items() if k != "per_row"}
        if spend:
            s["spend"] = spend
        summaries.append(s)
        (out_dir / "summary.json").write_text(json.dumps(s, indent=2), encoding="utf-8")

    Reporter(renderers=plugin.renderers, primary_strata="group").build(
        by_model, summaries, benchmark="healthbench",
        out_path=out_dir / "report.html",
        title="HealthBench Hard — curated subset: original vs repaired rubrics, model vs physician",
        notes=(
            "Curated per curation/healthbench_curated_subset.json. Each conversation appears "
            "once per rubric variant (original / repaired) and once per responder (the model's "
            "answer / the physician-written ideal completion). The `control` group is included "
            "specifically to show where the scoring change does nothing. " + plugin.notes
        ),
        config_snapshot={"spec": str(SPEC), "analysis": out_dir.name},
    )


if __name__ == "__main__":
    raise SystemExit(main())
