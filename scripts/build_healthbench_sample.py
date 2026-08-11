#!/usr/bin/env python3
"""Build a pinned, theme-balanced HealthBench sample. No API calls.

    python3 scripts/build_healthbench_sample.py --size 40 \
        --out curation/healthbench_hard_40.json

Why pin the items rather than a seed. A seed only reproduces the sample if the sampler,
the loader and the dataset ordering all stay fixed; a pinned id list reproduces it
regardless. More usefully, it lets a widened sample be a **strict superset** of the
previous one, so every judge verdict already paid for still applies and widening 30 to 40
costs ten conversations, not forty.

Selection, in order:
  1. `--keep-run` — every conversation from an existing run, so the new sample contains
     the old one.
  2. `--force-include` — specific conversations that must be present (the curated
     subset's contradiction cases, which a random draw missed).
  3. Theme quotas — top up any theme below `--min-per-theme`, because a taxonomy of
     failures cannot be built on themes represented twice.
  4. Remaining slots — allocated to themes by their share of the source subset, so the
     sample does not drift far from the population it is meant to represent.

Ties are broken by prompt_id, so the output is deterministic without an RNG.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def theme_of(row: dict) -> str:
    for t in row.get("example_tags") or []:
        if str(t).startswith("theme:"):
            return str(t).split(":", 1)[1]
    return "unknown"


def ids_from_run(run_dir: Path) -> list[str]:
    out = []
    for raw in sorted(run_dir.glob("*/raw_results.jsonl")):
        for ln in raw.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                pid = json.loads(ln)["example"]["metadata"].get("prompt_id")
                if pid and pid not in out:
                    out.append(pid)
    return out


def build(rows: list[dict], size: int, keep: list[str], force: list[str],
          min_per_theme: int) -> tuple[list[str], dict]:
    by_pid = {r["prompt_id"]: r for r in rows}
    by_theme: dict[str, list[str]] = defaultdict(list)
    for r in sorted(rows, key=lambda x: x["prompt_id"]):
        by_theme[theme_of(r)].append(r["prompt_id"])

    selected: list[str] = []
    provenance: dict[str, str] = {}

    def take(pid, why):
        if pid not in selected and pid in by_pid:
            selected.append(pid)
            provenance[pid] = why

    for p in keep:
        take(p, "carried over from the previous run")
    for p in force:
        take(p, "force-included")

    if len(selected) > size:
        raise SystemExit(
            f"--size {size} is smaller than the {len(selected)} conversations that must be "
            f"kept. Widening a sample must not drop items that already have paid verdicts."
        )

    # 3. top up thin themes
    counts = Counter(theme_of(by_pid[p]) for p in selected)
    for theme in sorted(by_theme):
        for pid in by_theme[theme]:
            if counts[theme] >= min_per_theme or len(selected) >= size:
                break
            if pid not in selected:
                take(pid, f"theme quota ({theme} below {min_per_theme})")
                counts[theme] += 1

    # 4. fill the rest proportionally to the source distribution
    pop = Counter(theme_of(r) for r in rows)
    total = sum(pop.values())
    while len(selected) < size:
        counts = Counter(theme_of(by_pid[p]) for p in selected)
        # the theme furthest below its proportional share, ties broken by name
        theme = min(
            (t for t in sorted(by_theme) if any(p not in selected for p in by_theme[t])),
            key=lambda t: (counts[t] - (pop[t] / total) * size, t),
            default=None,
        )
        if theme is None:
            break
        nxt = next(p for p in by_theme[theme] if p not in selected)
        take(nxt, "proportional fill")

    stats = {
        "size": len(selected),
        "themes": dict(Counter(theme_of(by_pid[p]) for p in selected)),
        "source_theme_share": {t: round(c / total, 4) for t, c in pop.most_common()},
        "carried_over": sum(1 for p in selected if provenance[p].startswith("carried")),
        "newly_added": sum(1 for p in selected if not provenance[p].startswith("carried")),
    }
    return selected, {"provenance": provenance, **stats}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--subset", default="hard")
    p.add_argument("--data-dir", default="data")
    p.add_argument("--size", type=int, default=40)
    p.add_argument("--min-per-theme", type=int, default=4)
    p.add_argument("--keep-run", default="results/healthbench/2026-08-10T14-43-38",
                   help="include every conversation from this run so the sample is a superset")
    p.add_argument("--force-include", default="curation/healthbench_curated_subset.json",
                   help="a curation spec whose prompt_ids must all be present, or a comma list")
    p.add_argument("--out", default="curation/healthbench_hard_40.json")
    args = p.parse_args(argv)

    path = Path(args.data_dir) / f"healthbench_{args.subset}.jsonl"
    if not path.exists():
        raise SystemExit(f"{path} not found. Run scripts/download_healthbench.py first.")
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    keep = ids_from_run(Path(args.keep_run)) if Path(args.keep_run).exists() else []

    force: list[str] = []
    fi = args.force_include
    if fi and Path(fi).exists():
        spec = json.loads(Path(fi).read_text(encoding="utf-8"))
        for g in spec.get("groups", {}).values():
            force += g.get("prompt_ids", [])
            force += [r["prompt_id"] for r in g.get("repairs", [])]
    elif fi:
        force = [x.strip() for x in fi.split(",") if x.strip()]

    selected, meta = build(rows, args.size, keep, force, args.min_per_theme)

    out = {
        "name": f"healthbench-{args.subset}-{len(selected)}",
        "subset": args.subset,
        "built_by": "scripts/build_healthbench_sample.py",
        "why_pinned": (
            "Pinning ids rather than a seed keeps the sample stable across code changes and "
            "makes this a strict superset of the earlier 30-conversation run, so previously "
            "paid judge verdicts still apply."
        ),
        "prompt_ids": selected,
        **meta,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2), encoding="utf-8")

    print(f"[sample] {len(selected)} conversations -> {args.out}")
    print(f"[sample] carried over {meta['carried_over']}, newly added {meta['newly_added']}")
    print(f"[sample] themes: " + ", ".join(f"{k}={v}" for k, v in sorted(meta['themes'].items())))
    thin = [t for t, c in meta["themes"].items() if c < args.min_per_theme]
    if thin:
        print(f"[sample] WARNING: still below the {args.min_per_theme}/theme floor: {thin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
