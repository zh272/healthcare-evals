"""MedCalc-Bench loader.

Default source is **MedCalc-Bench Verified** (1,100-row test split, 55 calculators) —
the maintained successor with corrected labels, recommended by both the original authors
and the 2026 audit. It is ungated and downloadable as a plain CSV.

  verified : nsk7153/MedCalc-Bench-Verified  (1,100 rows)  <- default
  v1.2     : ncbi/MedCalc-Bench-v1.2         (1,100 rows)  reproducibility only
  v1.0     : ncbi/MedCalc-Bench-v1.0         (1,047 rows)  GATED on HF (manual approval);
                                                           the original NeurIPS split

Schema (verified across all three, confirmed against the HF dataset API 2026-08-09):
  Row Number, Calculator ID, Calculator Name, Category, Output Type, Note ID, Note Type,
  Patient Note, Question, Relevant Entities, Ground Truth Answer, Lower Limit,
  Upper Limit, Ground Truth Explanation

The loader stays tolerant about file format (csv / json / jsonl) and column naming so a
locally exported file or a future re-release still works.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from ...core.dataloader import DataLoader, stratified_sample
from ...core.types import Example

SOURCES = {
    "verified": {
        "url": "https://huggingface.co/datasets/nsk7153/MedCalc-Bench-Verified/resolve/main/test_data.csv",
        "repo": "https://github.com/nikhilk7153/MedCalc-Bench-Verified.git",
        "expected_rows": 1100,
        "gated": False,
    },
    "v1.2": {
        "url": "https://huggingface.co/datasets/ncbi/MedCalc-Bench-v1.2/resolve/main/test_data_11_18_final.csv",
        "repo": "https://github.com/ncbi-nlp/MedCalc-Bench.git",
        "expected_rows": 1100,
        "gated": False,
    },
    "v1.0": {
        "url": "https://huggingface.co/datasets/ncbi/MedCalc-Bench-v1.0/resolve/main/test_data.csv",
        "repo": "https://github.com/ncbi-nlp/MedCalc-Bench.git",
        "expected_rows": 1047,
        "gated": True,   # HF requires manual approval; use the GitHub repo instead
    },
}
DEFAULT_SOURCE = "verified"

# Candidate relative paths for the test split inside a cloned repo, in priority order.
_TEST_CANDIDATES = [
    "dataset/test_data.csv",
    "dataset/test_data.json",
    "dataset/test_data.jsonl",
    "test_data.csv",
    "test_data.json",
]

# Column-name aliases -> canonical key.
_ALIASES = {
    "row number": "row_number",
    "calculator id": "calculator_id",
    "calculator name": "calculator_name",
    "category": "category",
    "note id": "note_id",
    "note type": "note_type",
    "patient note": "patient_note",
    "question": "question",
    "ground truth answer": "ground_truth_answer",
    "ground truth explanation": "ground_truth_explanation",
    "lower limit": "lower_limit",
    "upper limit": "upper_limit",
    "relevant entities": "relevant_entities",
    "output type": "output_type",
}

_DATE_RE = re.compile(r"^\s*\d{1,2}/\d{1,2}/\d{4}\s*$")
_WEEKS_DAYS_RE = re.compile(r"weeks?.{0,6}\d+\s*days?|\(\s*'?\d+\s*weeks?'?\s*,\s*'?\d+\s*days?'?\s*\)", re.I)
_NUM_RE = re.compile(r"^[\s$]*-?[\d,]*\.?\d+\s*%?\s*$")


def _canon(key: str) -> str:
    k = key.strip().lower().replace("_", " ")
    return _ALIASES.get(k, key.strip().lower().replace(" ", "_"))


def infer_answer_type(ground_truth: str, output_type: str | None = None) -> str:
    """Classify the expected answer format.

    Returns one of: date | weeks_days | numeric | categorical.

    Unambiguous ground-truth *shapes* win over the `Output Type` column: the dataset
    labels gestational age as a string type even though the answer is a
    ("X weeks", "Y days") tuple, and grading that as a string would fail every model
    that formats it differently. Only when the shape is ambiguous do we defer to
    `Output Type` (which correctly separates integer/decimal from categorical).
    """
    gt = (ground_truth or "").strip()
    if _WEEKS_DAYS_RE.search(gt):
        return "weeks_days"
    if _DATE_RE.match(gt):
        return "date"

    if output_type:
        ot = output_type.strip().lower()
        if "date" in ot:
            return "date"
        if "week" in ot:
            return "weeks_days"
        if any(k in ot for k in ("integer", "decimal", "float", "number", "numeric")):
            return "numeric"
        if any(k in ot for k in ("categorical", "string", "text", "rule")):
            return "categorical"

    if _NUM_RE.match(gt):
        return "numeric"
    return "categorical"


class MedCalcBenchLoader(DataLoader):
    def __init__(
        self,
        source: str = DEFAULT_SOURCE,
        data_file: str | None = None,
        repo_dir: str | None = None,
        strict_row_count: bool = False,
    ):
        if source not in SOURCES:
            raise ValueError(f"unknown source '{source}'; pick one of {sorted(SOURCES)}")
        self.source = source
        self.data_file = data_file
        self.repo_dir = repo_dir or f"MedCalc-Bench-{source}"
        self.strict_row_count = strict_row_count

    # -- download ---------------------------------------------------------
    def download(self, cache_dir: Path) -> Path:
        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)

        if self.data_file:
            p = Path(self.data_file)
            if not p.is_absolute():
                p = cache_dir / self.data_file
            if not p.exists():
                raise FileNotFoundError(f"data_file not found: {p}")
            return p

        spec = SOURCES[self.source]
        dest = cache_dir / f"medcalc_{self.source}_test.csv"
        if dest.exists() and dest.stat().st_size > 0:
            return dest

        try:
            import requests

            with requests.get(spec["url"], stream=True, timeout=120) as r:
                r.raise_for_status()
                tmp = dest.with_suffix(".part")
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 16):
                        f.write(chunk)
                tmp.rename(dest)
            return dest
        except Exception as e:
            hint = ""
            if spec.get("gated"):
                hint = (
                    " This source is gated on HuggingFace (manual approval required) — "
                    "use source='verified', or clone the GitHub repo instead."
                )
            raise RuntimeError(
                f"could not download MedCalc-Bench '{self.source}' from {spec['url']}: {e}.{hint} "
                f"Fallback: git clone {spec['repo']} and point `loader_options.data_file` at the "
                f"test split."
            ) from e

    def _find_in_repo(self, repo: Path) -> Path:
        for rel in _TEST_CANDIDATES:
            p = repo / rel
            if p.exists():
                return p
        hits = sorted((repo / "dataset").glob("*test*")) or sorted(repo.glob("*test*.csv"))
        if hits:
            return hits[0]
        raise FileNotFoundError(
            f"could not locate a test split under {repo}; set `loader_options.data_file`."
        )

    # -- load -------------------------------------------------------------
    def load(self, cache_dir, subset=None, sample_size=None, seed=0) -> list[Example]:
        path = self.download(Path(cache_dir))
        rows = _read_rows(path)

        expected = SOURCES[self.source]["expected_rows"]
        if not self.data_file and len(rows) != expected:
            msg = (
                f"MedCalc-Bench '{self.source}': expected {expected} rows, got {len(rows)} "
                f"({path}). The release may have changed."
            )
            if self.strict_row_count:
                raise ValueError(msg)
            print(f"[medcalc] WARNING: {msg}")

        examples: list[Example] = []
        for i, row in enumerate(rows):
            r = {_canon(k): v for k, v in row.items()}
            gt = _s(r.get("ground_truth_answer"))
            atype = infer_answer_type(gt, _s(r.get("output_type")) or None)
            ex_id = _s(r.get("row_number")) or _s(r.get("note_id")) or str(i + 1)
            examples.append(
                Example(
                    id=f"medcalc-{ex_id}",
                    input={
                        "patient_note": _s(r.get("patient_note")),
                        "question": _s(r.get("question")),
                        "relevant_entities": _s(r.get("relevant_entities")),
                    },
                    reference={
                        "answer": gt,
                        "lower_limit": _s(r.get("lower_limit")),
                        "upper_limit": _s(r.get("upper_limit")),
                        "explanation": _s(r.get("ground_truth_explanation")),
                    },
                    metadata={
                        "calculator_id": _s(r.get("calculator_id")),
                        "calculator_name": _s(r.get("calculator_name")),
                        "category": _s(r.get("category")) or "unknown",
                        "note_type": _s(r.get("note_type")),
                        "output_type": _s(r.get("output_type")),
                        "answer_type": atype,
                        "source": self.source,
                    },
                )
            )

        if subset:
            wanted = {subset} if isinstance(subset, str) else set(subset)
            examples = [e for e in examples if e.metadata["category"] in wanted]

        return stratified_sample(examples, sample_size, "calculator_name", seed=seed)


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _read_rows(path: Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    if suffix == ".jsonl":
        with open(path, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        for key in ("data", "instances", "rows"):
            if key in data:
                return data[key]
        return [data]
    return data
