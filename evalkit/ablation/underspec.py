"""Identify MedCalc-Bench rows whose gold label depends on an unstated convention.

The reference implementation's own `Ground Truth Explanation` column narrates the
derivation, and on 242 of the 1,100 Verified rows that narration contains a step
like:

    "The patient note does not report a status on 'unilateral leg swelling',
     so we assume it is absent. The current total remains at 1."

That is a scoring convention -- undocumented finding counts as negative -- and it
appears nowhere in the prompt the model receives. The label is therefore not
derivable from the stated task. A model that treats an undocumented finding as
unknown rather than absent produces a different number and is scored wrong.

Detection is by pattern over the explanation text rather than by re-implementing
55 calculators: the dataset tells us which rows made the assumption, so we read
that off directly. The patterns are deliberately conservative -- they match the
explicit "not reported / not mentioned / we assume" phrasings the generator emits,
and will under-count rather than over-count.
"""

from __future__ import annotations

import re
from collections import Counter

from ..core.types import Example

# Phrasings the reference derivations use when they fill in a missing finding.
ASSUMPTION_PATTERNS = re.compile(
    r"does not report"
    r"|note does not"
    r"|not mentioned"
    r"|is not reported"
    r"|absent from the note"
    r"|we assume",
    re.I,
)


def assumption_count(example: Example) -> int:
    """How many unstated-convention steps this row's derivation relies on."""
    explanation = (example.reference or {}).get("explanation") or ""
    return len(ASSUMPTION_PATTERNS.findall(explanation))


def is_affected(example: Example) -> bool:
    return assumption_count(example) > 0


def affected(examples: list[Example]) -> list[Example]:
    return [e for e in examples if is_affected(e)]


def survey(examples: list[Example]) -> dict:
    """Population-level description of the defect. No model, no API calls."""
    hits = affected(examples)
    counts = [assumption_count(e) for e in hits]
    return {
        "n_total": len(examples),
        "n_affected": len(hits),
        "share_affected": (len(hits) / len(examples)) if examples else 0.0,
        "assumptions_per_affected_row": {
            "mean": (sum(counts) / len(counts)) if counts else 0.0,
            "max": max(counts) if counts else 0,
        },
        "by_output_type": dict(
            Counter(str(e.metadata.get("output_type")) for e in hits).most_common()
        ),
        "by_category": dict(
            Counter(str(e.metadata.get("category")) for e in hits).most_common()
        ),
        "by_calculator": dict(
            Counter(str(e.metadata.get("calculator_name")) for e in hits).most_common()
        ),
    }
