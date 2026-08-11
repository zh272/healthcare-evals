"""Fixed, pinned sample for the paired note-blind run.

Both conditions must grade the *identical* items or the pairing is void and
McNemar's test does not apply. So the sample is drawn once from a fixed seed,
written to disk as an explicit ID list, and thereafter read from that list --
never re-drawn. If the upstream CSV is ever re-released with different row
ordering, the pinned IDs still select the same items or fail loudly.

Stratification is proportional by `output_type` (decimal / integer / date), which
is the axis the chance floor varies along: rule-based integer scores have a far
higher floor than continuous equation outputs. Proportional rather than
floor-weighted on purpose -- oversampling the guessable calculators would inflate
the very effect being measured.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path

from ..core.types import Example

DEFAULT_SEED = 20260810


def draw_sample(examples: list[Example], n: int = 30, seed: int = DEFAULT_SEED) -> list[Example]:
    """Proportional stratified draw by output_type, deterministic given `seed`."""
    strata: dict[str, list[Example]] = defaultdict(list)
    for ex in examples:
        strata[str(ex.metadata.get("output_type") or "unknown").lower()].append(ex)

    total = len(examples)
    rng = random.Random(seed)
    picked: list[Example] = []

    # Largest-remainder allocation so the strata sum to exactly n.
    quotas = {k: len(v) * n / total for k, v in strata.items()}
    base = {k: int(q) for k, q in quotas.items()}
    for k in sorted(quotas, key=lambda k: -(quotas[k] - base[k]))[: n - sum(base.values())]:
        base[k] += 1

    for key in sorted(strata):
        pool = sorted(strata[key], key=lambda e: e.id)
        take = min(base.get(key, 0), len(pool))
        picked.extend(rng.sample(pool, take))

    return sorted(picked, key=lambda e: e.id)


def write_sample(examples: list[Example], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "seed": DEFAULT_SEED,
        "n": len(examples),
        "stratified_by": "output_type",
        "ids": [e.id for e in examples],
        "manifest": [
            {
                "id": e.id,
                "calculator_name": e.metadata.get("calculator_name"),
                "category": e.metadata.get("category"),
                "output_type": e.metadata.get("output_type"),
                "answer_type": e.metadata.get("answer_type"),
                "ground_truth": (e.reference or {}).get("answer"),
            }
            for e in examples
        ],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n")
    return path


def read_sample(examples: list[Example], path: Path) -> list[Example]:
    """Select the pinned IDs out of a freshly loaded split. Fails loudly on drift."""
    payload = json.loads(Path(path).read_text())
    by_id = {e.id: e for e in examples}
    missing = [i for i in payload["ids"] if i not in by_id]
    if missing:
        raise ValueError(
            f"{len(missing)} pinned sample IDs are absent from the loaded split "
            f"(first few: {missing[:5]}). The dataset release has changed; "
            f"re-pin the sample and re-run both conditions -- do not mix."
        )
    return [by_id[i] for i in payload["ids"]]
