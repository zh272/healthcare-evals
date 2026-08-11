"""Note-blind ablation: a chance-floor control condition for MedCalc-Bench.

MedCalc-Bench reports raw accuracy as though a model that does no clinical work
scores zero. It does not. Many of the 55 calculators are ordinal scores over a
narrow range with a lopsided label distribution, so a constant answer -- chosen
without reading anything -- earns real credit.

This package supplies the control condition the benchmark is missing:

  floor.py   statistical floor. Leave-one-out modal-answer baseline over the full
             1,100-row split. Zero API calls.
  stats.py   Wilson intervals and McNemar's exact test for the paired design.
  runner.py  empirical floor. Runs the same items twice against one model, once
             with the patient note and once without, then reports how far the
             real score rises above the model's own floor.

Nothing here modifies how an item is graded: both conditions go through the
unmodified `MedCalcBenchGrader`. The change is to what gets reported.
"""

from .floor import calculator_floors, loo_modal_floor
from .stats import mcnemar_exact, note_informativeness, wilson_interval

__all__ = [
    "loo_modal_floor",
    "calculator_floors",
    "wilson_interval",
    "mcnemar_exact",
    "note_informativeness",
]
