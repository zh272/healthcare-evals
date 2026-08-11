from __future__ import annotations

import random
from abc import ABC, abstractmethod
from collections import defaultdict
from pathlib import Path

from .types import Example


class DataLoader(ABC):
    """Fetches benchmark data into a cache dir and turns it into Examples."""

    @abstractmethod
    def download(self, cache_dir: Path) -> Path:
        """Ensure raw data exists locally; return the path to it. Idempotent."""

    @abstractmethod
    def load(
        self,
        cache_dir: Path,
        subset: str | list[str] | None = None,
        sample_size: int | None = None,
        seed: int = 0,
    ) -> list[Example]:
        ...


def stratified_sample(
    examples: list[Example],
    sample_size: int | None,
    strata_key: str,
    seed: int = 0,
) -> list[Example]:
    """Sample ~proportionally across `metadata[strata_key]`, keeping >=1 per stratum.

    Deterministic given `seed`. Returns the input unchanged if sample_size is None
    or >= len(examples).
    """
    if sample_size is None or sample_size >= len(examples):
        return examples

    rng = random.Random(seed)
    buckets: dict[str, list[Example]] = defaultdict(list)
    for ex in examples:
        buckets[str(ex.metadata.get(strata_key, "_none"))].append(ex)

    for b in buckets.values():
        rng.shuffle(b)

    total = len(examples)
    picked: list[Example] = []
    # Proportional allocation with a floor of 1 per stratum.
    quotas = {k: max(1, round(sample_size * len(v) / total)) for k, v in buckets.items()}
    for k, v in buckets.items():
        picked.extend(v[: quotas[k]])

    # Trim or top up to hit sample_size exactly.
    if len(picked) > sample_size:
        rng.shuffle(picked)
        picked = picked[:sample_size]
    elif len(picked) < sample_size:
        chosen = {e.id for e in picked}
        leftovers = [e for e in examples if e.id not in chosen]
        rng.shuffle(leftovers)
        picked.extend(leftovers[: sample_size - len(picked)])

    picked.sort(key=lambda e: e.id)
    return picked
