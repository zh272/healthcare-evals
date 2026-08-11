"""MedAgentBench loader.

Source: github.com/stanfordmlgroup/MedAgentBench (NEJM AI 2025). `scripts/setup_medagentbench.sh`
clones it and starts the FHIR container.

Task records live in `data/medagentbench/test_data_v{1,2}.json`; the operation list in
`data/medagentbench/funcs_v1.json`. Task ids look like `task1_0`, `task2_13`, … — the
prefix before the underscore is the task **category** (10 of them) and is also the name of
the grading function in `refsol.py`.

The loader is schema-tolerant: it keeps every field of the raw record in
`Example.reference["raw"]`, because the reference grader is dispatched the original dict
and we must hand it back unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path

from ...core.dataloader import DataLoader, stratified_sample
from ...core.types import Example

REPO_URL = "https://github.com/stanfordmlgroup/MedAgentBench.git"
RAW_BASE = "https://raw.githubusercontent.com/stanfordmlgroup/MedAgentBench/main/data/medagentbench"

DATA_FILES = {"v1": "test_data_v1.json", "v2": "test_data_v2.json"}
FUNCS_FILE = "funcs_v1.json"

_INSTRUCTION_KEYS = ("instruction", "question", "task", "prompt")
_CONTEXT_KEYS = ("context", "background")
_SOLUTION_KEYS = ("sol", "solution", "answer", "gt", "ground_truth")


class MedAgentBenchLoader(DataLoader):
    def __init__(self, version: str = "v2", data_file: str | None = None, funcs_file: str | None = None):
        if version not in DATA_FILES:
            raise ValueError(f"unknown version '{version}'; expected one of {sorted(DATA_FILES)}")
        self.version = version
        self.data_file = data_file
        self.funcs_file = funcs_file

    # -- download ---------------------------------------------------------
    def _fetch(self, cache_dir: Path, filename: str, override: str | None) -> Path:
        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        if override:
            p = Path(override)
            if not p.is_absolute():
                p = cache_dir / override
            if not p.exists():
                raise FileNotFoundError(f"file not found: {p}")
            return p

        dest = cache_dir / f"medagentbench_{filename}"
        if dest.exists() and dest.stat().st_size > 0:
            return dest
        try:
            import requests

            r = requests.get(f"{RAW_BASE}/{filename}", timeout=120)
            r.raise_for_status()
            dest.write_bytes(r.content)
            return dest
        except Exception as e:
            raise RuntimeError(
                f"could not download {filename} from {RAW_BASE}: {e}. "
                f"Fallback: git clone {REPO_URL} and set loader_options.data_file / funcs_file."
            ) from e

    def download(self, cache_dir: Path) -> Path:
        return self._fetch(cache_dir, DATA_FILES[self.version], self.data_file)

    def load_funcs(self, cache_dir: Path) -> list[dict]:
        with open(self._fetch(Path(cache_dir), FUNCS_FILE, self.funcs_file), encoding="utf-8") as f:
            return json.load(f)

    # -- load -------------------------------------------------------------
    def load(self, cache_dir, subset=None, sample_size=None, seed=0) -> list[Example]:
        with open(self.download(Path(cache_dir)), encoding="utf-8") as f:
            rows = json.load(f)
        if isinstance(rows, dict):
            rows = rows.get("data") or rows.get("tasks") or list(rows.values())

        examples = []
        for i, row in enumerate(rows):
            raw_id = str(row.get("id") or f"task{i}")
            category = raw_id.split("_")[0]
            examples.append(
                Example(
                    id=f"medagent-{raw_id}",
                    input={
                        "instruction": _first(row, _INSTRUCTION_KEYS),
                        "context": _first(row, _CONTEXT_KEYS),
                    },
                    reference={
                        "solution": _first_any(row, _SOLUTION_KEYS),
                        "raw": row,          # handed back to refsol untouched
                    },
                    metadata={
                        "task_id": raw_id,
                        "category": category,
                        "version": self.version,
                        "has_solution": _first_any(row, _SOLUTION_KEYS) is not None,
                    },
                )
            )

        if subset:
            wanted = {subset} if isinstance(subset, str) else set(subset)
            examples = [e for e in examples if e.metadata["category"] in wanted]

        return stratified_sample(examples, sample_size, "category", seed=seed)


def _first(row: dict, keys) -> str:
    for k in keys:
        if row.get(k):
            return str(row[k])
    return ""


def _first_any(row: dict, keys):
    for k in keys:
        if k in row and row[k] is not None:
            return row[k]
    return None
