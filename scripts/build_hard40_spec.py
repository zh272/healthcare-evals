#!/usr/bin/env python3
"""Generate the 40-conversation experiment spec, split discovery vs holdout.

    python3 scripts/build_hard40_spec.py            # writes curation/healthbench_hard_40_spec.json
    python3 scripts/build_hard40_spec.py --check    # verify only, write nothing

No API calls.

WHY A SPLIT SPEC AND NOT JUST "THE 40"
--------------------------------------
Two separate problems are fixed by the same file.

**1. The 18 are not a sample of HealthBench.** `curation/healthbench_curated_subset.json`
was built purposively for a different experiment: 8 of its 18 conversations were chosen
*because* they carry a rubric defect, against a population rate of 10.1% — roughly 4x
enrichment. Relative before/after comparisons on it are exactly paired and fine, but no
absolute magnitude from it may be quoted as a property of HealthBench. The pinned 40 are
theme-stratified, so they can be.

**2. Discovery and validation must not be the same conversations.** Failure modes are being
read off the 18 (`scripts/model_vs_physician_report.py`). If a grader change is then derived
from those observations and validated on the same 18, the result is fitted to the data that
suggested it — the trap `symmetric` fell into, where the fix was justified and evaluated on
the same property. Group names carry the split so any downstream analysis can honour it:

    discovery:<theme>   the 18 already analysed — where hypotheses come from
    holdout:<theme>     the 22 never looked at  — where they are tested

The 18 are a strict subset of the 40, so this costs 22 conversations of new judging and
nothing is thrown away.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PINNED = REPO / "curation/healthbench_hard_40.json"
CURATED = REPO / "curation/healthbench_curated_subset.json"
HARD = REPO / "data/healthbench_hard.jsonl"
OUT = REPO / "curation/healthbench_hard_40_spec.json"


def curated_ids(spec: dict) -> set[str]:
    """The 18. Two groups list ids directly; two carry them inside `repairs`."""
    ids: set[str] = set()
    for g in spec["groups"].values():
        ids |= set(g.get("prompt_ids", []))
        ids |= {r["prompt_id"] for r in g.get("repairs", [])}
    return ids


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    pinned = json.loads(PINNED.read_text(encoding="utf-8"))["prompt_ids"]
    disc = curated_ids(json.loads(CURATED.read_text(encoding="utf-8")))

    hard = {}
    for line in HARD.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            hard[d["prompt_id"]] = d

    missing = [p for p in pinned if p not in hard]
    if missing:
        raise SystemExit(f"{len(missing)} pinned ids absent from {HARD}: {missing[:3]}")

    stray = disc - set(pinned)
    if stray:
        raise SystemExit(
            f"{len(stray)} curated conversations are NOT in the pinned 40, so the two "
            f"samples are not nested and 'holdout' would not be held out: {sorted(stray)}"
        )

    groups: dict[str, list[str]] = defaultdict(list)
    items = Counter()
    for pid in pinned:
        row = hard[pid]
        theme = next((t.split(":", 1)[1] for t in (row.get("example_tags") or [])
                      if str(t).startswith("theme:")), "unknown")
        split = "discovery" if pid in disc else "holdout"
        groups[f"{split}:{theme}"].append(pid)
        items[split] += len(row["rubrics"])

    spec = {
        "name": "healthbench-hard-40-split",
        "source": "curation/healthbench_hard_40.json",
        "built_by": "scripts/build_hard40_spec.py",
        "purpose": (
            "Theme-stratified 40-conversation spec, split into the 18 conversations whose "
            "failures have already been analysed ('discovery') and the 22 that have not "
            "('holdout'). Any grader change suggested by the discovery set must be "
            "validated on the holdout set, or the result is fitted to the data that "
            "suggested it."
        ),
        "caveat": (
            "The discovery 18 are ~4x enriched for rubric defects because they were "
            "selected for a different experiment. Absolute magnitudes must be quoted from "
            "the holdout set or from the full 40, never from the discovery 18 alone."
        ),
        "groups": {g: {"why": f"{g.split(':')[0]} split, theme {g.split(':')[1]}",
                       "prompt_ids": sorted(ids)}
                   for g, ids in sorted(groups.items())},
    }

    n_disc = sum(len(v["prompt_ids"]) for k, v in spec["groups"].items()
                 if k.startswith("discovery"))
    n_hold = sum(len(v["prompt_ids"]) for k, v in spec["groups"].items()
                 if k.startswith("holdout"))

    print(f"pinned conversations : {len(pinned)}")
    print(f"  discovery (the 18) : {n_disc}   rubric items {items['discovery']}")
    print(f"  holdout   (new)    : {n_hold}   rubric items {items['holdout']}")
    print(f"  total rubric items : {sum(items.values())}")
    print("\nby group:")
    for g, v in spec["groups"].items():
        print(f"  {g:34s} {len(v['prompt_ids']):2d}")

    themes_d = {g.split(":")[1] for g in spec["groups"] if g.startswith("discovery")}
    themes_h = {g.split(":")[1] for g in spec["groups"] if g.startswith("holdout")}
    only_h = sorted(themes_h - themes_d)
    if only_h:
        print(f"\nthemes present ONLY in holdout (invisible to the current taxonomy): {only_h}")

    if args.check:
        print("\n--check: nothing written.")
        return 0
    OUT.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
