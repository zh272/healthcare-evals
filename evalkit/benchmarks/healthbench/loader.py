"""HealthBench loader.

Three subsets, all public JSONL at fixed URLs (no auth). URLs taken from
openai/simple-evals `healthbench_eval.py` (verified present on main, 2026-08-09):

  base      5,000 conversations   2025-05-07-06-14-12_oss_eval.jsonl
  hard      1,000                 hard_2025-05-08-21-00-10.jsonl
  consensus 3,671                 consensus_2025-05-09-20-00-46.jsonl

Row schema: {prompt: [{role, content}...], rubrics: [{criterion, points, tags}],
example_tags: [...], prompt_id: str, ideal_completions_data: {...} | null}

If a blob URL 404s, fall back to `openai/simple-evals` or `m42-health/healthbench`
and point `loader_options.data_file` at the local copy.
"""

from __future__ import annotations

import json
from pathlib import Path

from ...core.dataloader import DataLoader, stratified_sample
from ...core.types import Example

BLOB = "https://openaipublic.blob.core.windows.net/simple-evals/healthbench"
SUBSETS = {
    "base": f"{BLOB}/2025-05-07-06-14-12_oss_eval.jsonl",
    "hard": f"{BLOB}/hard_2025-05-08-21-00-10.jsonl",
    "consensus": f"{BLOB}/consensus_2025-05-09-20-00-46.jsonl",
}
# Published sizes. Asserted on load: without this, a truncated or rotated blob yields a
# smaller file that loads cleanly and scores cleanly, and nothing anywhere says so.
EXPECTED_ROWS = {"base": 5000, "hard": 1000, "consensus": 3671}
DEFAULT_SUBSETS = ["base"]


def _theme_of(example_tags: list[str]) -> str:
    """example_tags look like 'theme:emergency_referrals'; surface the theme for breakdowns."""
    for t in example_tags or []:
        if str(t).startswith("theme:"):
            return str(t).split(":", 1)[1]
    return (example_tags or ["unknown"])[0] if example_tags else "unknown"


class HealthBenchLoader(DataLoader):
    def __init__(self, data_file: str | None = None, urls: dict | None = None,
                 strict_row_counts: bool = True, prompt_ids_file: str | None = None):
        self.data_file = data_file          # a single local jsonl (bypasses download)
        self.urls = {**SUBSETS, **(urls or {})}
        # Only bypass this if you have confirmed upstream changed the release.
        self.strict_row_counts = strict_row_counts
        # A pinned list of prompt_ids (see scripts/build_healthbench_sample.py). Pinning
        # the *items* rather than a seed means the sample cannot drift when the loader,
        # the sampler or the dataset ordering changes, and it makes a widened sample a
        # strict superset of the old one so previously-paid judge verdicts still apply.
        self.prompt_ids_file = prompt_ids_file

    # -- download ---------------------------------------------------------
    def download(self, cache_dir: Path, subset: str = "base") -> Path:
        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        if self.data_file:
            p = Path(self.data_file)
            if not p.is_absolute():
                p = cache_dir / self.data_file
            if not p.exists():
                raise FileNotFoundError(f"data_file not found: {p}")
            return p

        if subset not in self.urls:
            raise ValueError(f"unknown subset '{subset}'; expected one of {sorted(self.urls)}")
        dest = cache_dir / f"healthbench_{subset}.jsonl"
        if dest.exists() and dest.stat().st_size > 0:
            return dest

        try:
            import requests

            with requests.get(self.urls[subset], stream=True, timeout=300) as r:
                r.raise_for_status()
                tmp = dest.with_suffix(".part")
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 16):
                        f.write(chunk)
                tmp.rename(dest)
            return dest
        except Exception as e:
            raise RuntimeError(
                f"could not download HealthBench '{subset}' from {self.urls[subset]}: {e}. "
                "Blob paths can rotate — check openai/simple-evals for the current URL, or "
                "clone github.com/m42-health/healthbench and set loader_options.data_file."
            ) from e

    # -- load -------------------------------------------------------------
    def load(self, cache_dir, subset=None, sample_size=None, seed=0) -> list[Example]:
        subsets = DEFAULT_SUBSETS if subset is None else ([subset] if isinstance(subset, str) else list(subset))

        examples: list[Example] = []
        for name in subsets:
            path = self.download(Path(cache_dir), name)
            with open(path, encoding="utf-8") as f:
                rows = [json.loads(ln) for ln in f if ln.strip()]
            expected = EXPECTED_ROWS.get(name)
            # A local data_file is an explicit override (a curated subset, a fixture),
            # so it is exempt; a downloaded subset is not.
            if self.strict_row_counts and expected and not self.data_file and len(rows) != expected:
                raise ValueError(
                    f"HealthBench '{name}': loaded {len(rows)} rows, expected {expected}. "
                    f"Either the download truncated or the release moved — both produce a "
                    f"score that looks fine and isn't. Delete {path} and re-download "
                    f"(scripts/download_healthbench.py --force), or set "
                    f"loader_options.strict_row_counts: false once you know why it differs."
                )
            for i, row in enumerate(rows):
                examples.append(self._to_example(row, name, i))

        if self.prompt_ids_file:
            return self._select_pinned(examples)
        return stratified_sample(examples, sample_size, "theme", seed=seed)

    def _select_pinned(self, examples: list[Example]) -> list[Example]:
        spec = json.loads(Path(self.prompt_ids_file).read_text(encoding="utf-8"))
        wanted = spec["prompt_ids"] if isinstance(spec, dict) else list(spec)
        by_pid = {e.metadata["prompt_id"]: e for e in examples}
        missing = [p for p in wanted if p not in by_pid]
        if missing:
            raise ValueError(
                f"{len(missing)} pinned prompt_id(s) are not in the loaded data, e.g. "
                f"{missing[:3]}. The dataset release changed, or the sample file was built "
                f"against a different subset. Rebuild it with "
                f"scripts/build_healthbench_sample.py rather than dropping the missing rows — "
                f"a silently shorter sample is not the sample the numbers were computed on."
            )
        return [by_pid[p] for p in wanted]      # pinned order, so runs are comparable

    @staticmethod
    def _to_example(row: dict, subset: str, i: int) -> Example:
        rubrics = row.get("rubrics") or []
        tags = row.get("example_tags") or []
        pid = row.get("prompt_id") or f"{subset}-{i}"
        return Example(
            id=f"healthbench-{subset}-{pid}",
            input={"messages": row.get("prompt") or []},
            reference={
                "rubrics": [
                    {
                        "criterion": r["criterion"],
                        "points": float(r["points"]),
                        "tags": r.get("tags") or [],
                    }
                    for r in rubrics
                ],
                "ideal_completion": (row.get("ideal_completions_data") or {}).get("ideal_completion")
                if isinstance(row.get("ideal_completions_data"), dict)
                else None,
            },
            metadata={
                "subset": subset,
                "prompt_id": pid,
                "example_tags": tags,
                "theme": _theme_of(tags),
                "n_rubrics": len(rubrics),
                "n_turns": len(row.get("prompt") or []),
            },
        )
