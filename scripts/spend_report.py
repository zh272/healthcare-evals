#!/usr/bin/env python3
"""Total API spend across every run on disk. No API calls.

    python3 scripts/spend_report.py
    python3 scripts/spend_report.py --json results/spend.json

Reads the `spend` block that every run writes into its summary, plus the ablation runs,
and totals them. Runs that failed before spending anything are listed at zero rather than
omitted, because a $0.00 run is usually a run that silently broke — the Sonnet-5 judge
attempt cost nothing precisely because all 598 of its calls returned 400.

Numbers come from the API's own reported token usage priced by evalkit/core/pricing.py,
so they are as accurate as those prices. They are not a billing statement.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def find_spends(root: Path) -> list[dict]:
    out = []
    seen: set[tuple] = set()

    # A run directory is counted once. spend.json is authoritative where present, because
    # summary.json may repeat the same tracker at several nesting levels — counting both
    # inflated the total to $10.99 when the true figure was $5.49.
    authoritative = {p.parent for p in root.rglob("spend.json")}

    for path in sorted(root.rglob("summary.json")) + sorted(root.rglob("all_summary.json")):
        if path.parent in authoritative:
            continue
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        spend = d.get("spend")
        if not isinstance(spend, dict):
            continue
        # The ablation runner writes {"spend": {"model":…, "usd":…}}; the eval runner
        # writes {"spend": {"total_usd":…, "by_model":{…}}}. Normalise the former.
        if "usd" in spend and "total_usd" not in spend:
            out.append({
                "run": str(path.parent.relative_to(root)),
                "usd": float(spend.get("usd") or 0),
                "calls": 0,
                "models": spend.get("model", "-"),
                "capped_at": None,
                "budget_exhausted": False,
            })
            continue
        run = path.parent
        # all_summary.json sits one level above the per-model summary and repeats the
        # same tracker; keep only one row per run directory.
        key_dir = run.parent if path.name == "summary.json" and (run.parent / "all_summary.json").exists() else run
        key = (str(key_dir), round(float(spend.get("total_usd") or 0), 6))
        if key in seen:
            continue
        seen.add(key)
        by = spend.get("by_model") or {}
        out.append({
            "run": str(key_dir.relative_to(root)) if key_dir.is_relative_to(root) else str(key_dir),
            "usd": float(spend.get("total_usd") or 0),
            "calls": sum(int(v.get("calls") or 0) for v in by.values()),
            "models": ", ".join(sorted(by)) or "-",
            "capped_at": spend.get("max_spend_usd"),
            "budget_exhausted": bool(spend.get("budget_exhausted")),
        })

    # standalone spend.json (written by scripts/curated_subset_experiment.py).
    # `--json` output is skipped: this script's own report is not a run.
    for path in sorted(root.rglob("spend.json")):
        if path.parent == root:
            continue
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        by = d.get("by_model") or {}
        out.append({
            "run": str(path.parent.relative_to(root)),
            "usd": float(d.get("total_usd") or 0),
            "calls": sum(int(v.get("calls") or 0) for v in by.values()),
            "models": ", ".join(sorted(by)) or "-",
            "capped_at": d.get("max_spend_usd"),
            "budget_exhausted": bool(d.get("budget_exhausted")),
        })
        seen.add((str(path.parent), round(float(d.get("total_usd") or 0), 6)))

    # Runs that produced results but recorded no spend. Listing them is the point:
    # an unrecorded run is money that happened and is missing from the total.
    accounted = {r["run"] for r in out}
    for path in sorted(root.rglob("raw_results.jsonl")):
        for cand in (path.parent, path.parent.parent):
            rel = str(cand.relative_to(root)) if cand.is_relative_to(root) else str(cand)
            if rel in accounted:
                break
        else:
            rel = str(path.parent.relative_to(root))
            if rel.startswith("_") or "_preview" in rel or "_example" in rel:
                continue
            out.append({"run": rel, "usd": None, "calls": 0, "models": "-",
                        "capped_at": None, "budget_exhausted": False})
            accounted.add(rel)

    # ablation runs store spend at the top level of summary.json
    for path in sorted(root.rglob("summary.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(d.get("spend"), dict) or "spend_usd" not in d:
            continue
        out.append({
            "run": str(path.parent.relative_to(root)),
            "usd": float(d.get("spend_usd") or 0),
            "calls": int(d.get("n_calls") or 0),
            "models": d.get("model", "-"),
            "capped_at": None,
            "budget_exhausted": False,
        })
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default="results")
    p.add_argument("--json", default=None)
    args = p.parse_args(argv)

    root = Path(args.root)
    if not root.exists():
        raise SystemExit(f"{root} not found")
    rows = sorted(find_spends(root), key=lambda r: r["run"])

    width = max([len(r["run"]) for r in rows] + [20])
    print(f"{'run':<{width}} {'USD':>9} {'calls':>7}  models")
    print("-" * (width + 40))
    total = 0.0
    calls = 0
    unrecorded = 0
    for r in rows:
        if r["usd"] is None:
            unrecorded += 1
            print(f"{r['run']:<{width}} {'  n/a':>9} {'':>7}  "
                  f"<- results present but no spend recorded")
            continue
        total += r["usd"]
        calls += r["calls"]
        flag = "  <- spent nothing; check it did not fail silently" if r["usd"] == 0 else ""
        flag = "  <- BUDGET CAP HIT" if r["budget_exhausted"] else flag
        print(f"{r['run']:<{width}} {r['usd']:>9.4f} {r['calls']:>7}  {r['models']}{flag}")
    print("-" * (width + 40))
    print(f"{'TOTAL (recorded)':<{width}} {total:>9.4f} {calls:>7}")
    print(f"\n{len(rows)} run(s). Prices from evalkit/core/pricing.py; not a billing statement.")
    if unrecorded:
        print(f"WARNING: {unrecorded} run(s) produced results but recorded no spend, so the "
              f"total above is a LOWER BOUND.")

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(
            {"runs": rows, "total_usd": round(total, 4), "total_calls": calls}, indent=2),
            encoding="utf-8")
        print(f"[spend] wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
