"""MedCalc-Bench deterministic grader.

Grading rules, mirroring the repo's `evaluate.py` semantics:

  numeric      -> correct if the parsed value falls inside [lower_limit, upper_limit]
                  shipped with the row (the dataset's own +/-5% band for decimal answers).
                  If the row has no usable bounds (integer-valued calculators), fall back
                  to exact match after rounding.
  date         -> parse and compare calendar dates (MM/DD/YYYY in the dataset).
  weeks_days   -> parse ("X weeks", "Y days") and compare both components.
  categorical  -> normalized case/punctuation-insensitive string equality.

Ground-truth caveats: Krohn-Grimberghe (arXiv 2603.02222) audited all 55 calculator
implementations and found 20+ errors. `data/calculator_flags.json` encodes them in two
tiers, matched on calculator name:

  ground_truth_affected  -> the paper attributes wrong *labels* to these (CCI, APACHE-II).
                            Marked `flagged: true`; the aggregator emits
                            `overall_excluding_flagged` without them.
  implementation_errors  -> a bug in the calculator, not confirmed to corrupt the shipped
                            labels. Recorded as `audit_note` only; excluded from nothing.

The same audit also notes the Verified split (1,100 rows) is the maintained successor
with corrected labels -- prefer it over the original 1,047-row test split.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from ...core.grader import DeterministicGrader
from ...core.types import Example, ExecutionTrace, GradeResult

_FLAGS_PATH = Path(__file__).parent / "data" / "calculator_flags.json"

_NUM_IN_TEXT = re.compile(r"-?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?")
_DATE_FORMATS = ["%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%d/%m/%Y", "%B %d, %Y", "%b %d, %Y"]
_WEEKS_DAYS = re.compile(r"(-?\d+)\s*weeks?.{0,12}?(-?\d+)\s*days?", re.I | re.S)


def load_flags(path: Path = _FLAGS_PATH) -> dict:
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {"flagged_calculator_ids": [], "source": None, "notes": ""}


# ---------- parsing helpers (pure functions, unit-tested) ----------


def parse_number(text: str | None) -> float | None:
    """Pull the numeric value out of a model answer like '12.5 mg/dL' or '1,200'."""
    if text is None:
        return None
    t = str(text).strip().replace("−", "-")
    t = re.sub(r"^[^\d\-+.]*", "", t)          # strip leading currency/units
    m = _NUM_IN_TEXT.search(t)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def parse_date(text: str | None) -> date | None:
    if not text:
        return None
    t = str(text).strip().strip("'\"").strip()
    m = re.search(r"\d{1,4}[/-]\d{1,2}[/-]\d{2,4}", t)
    candidate = m.group(0) if m else t
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def parse_weeks_days(text: str | None) -> tuple[int, int] | None:
    if not text:
        return None
    m = _WEEKS_DAYS.search(str(text))
    if m:
        return int(m.group(1)), int(m.group(2))
    nums = [int(n) for n in re.findall(r"-?\d+", str(text))]
    if len(nums) == 2:
        return nums[0], nums[1]
    return None


def normalize_categorical(text: str | None) -> str:
    if text is None:
        return ""
    t = str(text).strip().lower()
    t = re.sub(r"^(the\s+)?(answer|final answer)\s*(is)?\s*[:\-]?\s*", "", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return t.strip()


def extract_medcalc_answer(text: str) -> str | None:
    """Handle both prompt styles: JSON {"answer": ...} and <answer>...</answer>."""
    if not text:
        return None
    from ...core.grader import parse_json_object

    obj = parse_json_object(text)
    if isinstance(obj, dict) and obj.get("answer") is not None:
        return str(obj["answer"]).strip()
    m = re.findall(r"<answer>(.*?)</answer>", text, flags=re.S | re.I)
    if m:
        return m[-1].strip()
    m = re.findall(r'"answer"\s*:\s*"([^"]*)"', text)
    if m:
        return m[-1].strip()
    m = re.findall(r"(?:^|\n)\s*(?:final\s+)?answer\s*[:\-]\s*(.+)", text, flags=re.I)
    if m:
        return m[-1].strip()
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else None


# ---------- grader ----------


class MedCalcBenchGrader(DeterministicGrader):
    def __init__(self, flags: dict | None = None, numeric_rel_tolerance: float | None = None):
        """`numeric_rel_tolerance` is only used when a row ships no usable bounds and
        the ground truth is non-integer; None means require exact match."""
        self.flags = flags if flags is not None else load_flags()
        self.flagged_ids = {str(x) for x in self.flags.get("flagged_calculator_ids", [])}
        self.gt_affected = self.flags.get("ground_truth_affected", []) or []
        self.impl_errors = self.flags.get("implementation_errors", []) or []
        self.numeric_rel_tolerance = numeric_rel_tolerance

    def _audit_lookup(self, calc_id: str, calc_name: str) -> tuple[bool, str | None, dict | None]:
        """Returns (flagged, flag_reason, audit_note) for one calculator."""
        name = (calc_name or "").lower()
        if str(calc_id) in self.flagged_ids:
            return True, "calculator id pinned in calculator_flags.json", None
        for entry in self.gt_affected:
            if entry.get("match", "\0").lower() in name:
                return True, entry.get("issue"), None
        for entry in self.impl_errors:
            if entry.get("match", "\0").lower() in name:
                return False, None, {"category": entry.get("category"), "issue": entry.get("issue")}
        return False, None, None

    def extract_answer(self, text: str) -> str | None:
        return extract_medcalc_answer(text)

    def _grade_text(self, example: Example, answer: str | None, trace: ExecutionTrace) -> GradeResult:
        ref = example.reference or {}
        gt = ref.get("answer", "")
        atype = example.metadata.get("answer_type", "categorical")
        calc_id = example.metadata.get("calculator_id")
        calc_name = example.metadata.get("calculator_name")
        flagged, flag_reason, audit_note = self._audit_lookup(calc_id, calc_name)
        details: dict = {
            "answer_type": atype,
            "extracted_answer": answer,
            "ground_truth": gt,
            "calculator_id": calc_id,
            "calculator_name": calc_name,
            "flagged": flagged,
        }
        if flag_reason:
            details["flag_reason"] = flag_reason
        if audit_note:
            details["audit_note"] = audit_note

        if answer is None:
            details["reason"] = "no answer could be extracted from the model output"
            return GradeResult(example.id, 0.0, False, details)

        if atype == "date":
            ok, extra = self._grade_date(answer, gt)
        elif atype == "weeks_days":
            ok, extra = self._grade_weeks_days(answer, gt)
        elif atype == "numeric":
            ok, extra = self._grade_numeric(answer, gt, ref)
        else:
            ok, extra = self._grade_categorical(answer, gt)

        details.update(extra)
        return GradeResult(example.id, 1.0 if ok else 0.0, ok, details)

    # -- per-type ---------------------------------------------------------

    def _grade_date(self, answer, gt):
        a, g = parse_date(answer), parse_date(gt)
        if a is None:
            return False, {"reason": "could not parse a date from the model answer"}
        if g is None:
            return False, {"reason": "could not parse the ground-truth date", "data_issue": True}
        return a == g, {"parsed_answer": a.isoformat(), "parsed_ground_truth": g.isoformat()}

    def _grade_weeks_days(self, answer, gt):
        a, g = parse_weeks_days(answer), parse_weeks_days(gt)
        if a is None:
            return False, {"reason": "could not parse weeks/days from the model answer"}
        if g is None:
            return False, {"reason": "could not parse weeks/days ground truth", "data_issue": True}
        return a == g, {"parsed_answer": list(a), "parsed_ground_truth": list(g)}

    def _grade_numeric(self, answer, gt, ref):
        a = parse_number(answer)
        g = parse_number(gt)
        if a is None:
            return False, {"reason": "could not parse a number from the model answer"}
        if g is None:
            return False, {"reason": "could not parse the numeric ground truth", "data_issue": True}

        lo, hi = parse_number(ref.get("lower_limit")), parse_number(ref.get("upper_limit"))
        if lo is not None and hi is not None and lo <= hi:
            ok = lo <= a <= hi
            return ok, {
                "parsed_answer": a,
                "parsed_ground_truth": g,
                "bounds": [lo, hi],
                "criterion": "within dataset bounds",
            }

        # No usable bounds: integer-style exact match (optionally a relative tolerance).
        if self.numeric_rel_tolerance is not None and g != 0:
            ok = abs(a - g) / abs(g) <= self.numeric_rel_tolerance
            criterion = f"relative tolerance {self.numeric_rel_tolerance}"
        else:
            ok = _round_eq(a, g)
            criterion = "exact match (no bounds in data)"
        return ok, {
            "parsed_answer": a,
            "parsed_ground_truth": g,
            "bounds": None,
            "criterion": criterion,
        }

    def _grade_categorical(self, answer, gt):
        a, g = normalize_categorical(answer), normalize_categorical(gt)
        ok = a == g or (bool(g) and (a.endswith(" " + g) or a == g))
        return ok, {"normalized_answer": a, "normalized_ground_truth": g, "criterion": "exact match"}


def _round_eq(a: float, g: float, places: int = 6) -> bool:
    if float(g).is_integer():
        return round(a) == round(g)
    return round(a, places) == round(g, places)
