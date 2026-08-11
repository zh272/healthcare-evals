"""Statistical chance floor for MedCalc-Bench. No API calls, no model.

The question this answers: if you never read the patient note and simply answered
every item with the most common ground-truth value for that calculator, what would
MedCalc-Bench score you?

Two details make the number honest rather than rhetorical:

1. **Leave-one-out.** The modal answer for an item is computed from the *other*
   items of that calculator, never from the item being scored. A naive modal
   baseline peeks at its own label and inflates the floor.

2. **Graded by the real grader.** The guess is pushed through the unmodified
   `MedCalcBenchGrader`, so it is subject to the same +/-5% bounds and the same
   categorical normalization as a model answer. A floor computed by string equality
   would understate it: on equation-based calculators a guess can miss the modal
   value exactly and still land inside the acceptance band.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from ..benchmarks.medcalcbench.grader import MedCalcBenchGrader
from ..core.types import Example, ExecutionTrace, ModelResponse


def _as_trace(example_id: str, answer: str) -> ExecutionTrace:
    """Wrap a bare guess so the real grader can score it."""
    return ExecutionTrace(
        example_id=example_id,
        final_output=ModelResponse(text=f'{{"step_by_step_thinking": "", "answer": "{answer}"}}'),
        model_name="modal-baseline",
    )


def loo_modal_floor(
    examples: list[Example],
    grader: MedCalcBenchGrader | None = None,
    group_key: str = "calculator_name",
) -> dict:
    """Leave-one-out modal-answer floor over `examples`.

    Returns per-item outcomes plus overall and per-stratum rates. Grouping is by
    calculator, which is the strongest assumption a note-blind guesser can make:
    the question text names the calculator, so knowing "which calculator" is free
    information that carries no clinical work.
    """
    grader = grader or MedCalcBenchGrader()

    by_group: dict[str, list[Example]] = defaultdict(list)
    for ex in examples:
        by_group[str(ex.metadata.get(group_key, "unknown"))].append(ex)

    items = []
    for group, members in by_group.items():
        labels = [str((ex.reference or {}).get("answer", "")).strip() for ex in members]
        for i, ex in enumerate(members):
            rest = labels[:i] + labels[i + 1:]
            if not rest:
                continue
            guess = Counter(rest).most_common(1)[0][0]
            grade = grader.grade(ex, _as_trace(ex.id, guess))
            items.append(
                {
                    "example_id": ex.id,
                    "group": group,
                    "guess": guess,
                    "ground_truth": labels[i],
                    "correct": bool(grade.passed),
                    "answer_type": ex.metadata.get("answer_type"),
                    "output_type": ex.metadata.get("output_type"),
                    "category": ex.metadata.get("category"),
                }
            )

    return {
        "n": len(items),
        "floor": _rate(items),
        "by_output_type": _breakdown(items, "output_type"),
        "by_category": _breakdown(items, "category"),
        "by_calculator": _breakdown(items, "group"),
        "items": items,
    }


def calculator_floors(result: dict, top: int = 15) -> list[dict]:
    """The calculators most exposed to guessing, worst first."""
    rows = [
        {"calculator": name, **stats}
        for name, stats in result["by_calculator"].items()
    ]
    return sorted(rows, key=lambda r: -r["rate"])[:top]


def _rate(items: list[dict]) -> float:
    return (sum(1 for i in items if i["correct"]) / len(items)) if items else 0.0


def _breakdown(items: list[dict], key: str) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for i in items:
        groups[str(i.get(key) or "unknown")].append(i)
    return {
        k: {"n": len(v), "correct": sum(1 for i in v if i["correct"]), "rate": _rate(v)}
        for k, v in sorted(groups.items())
    }
