#!/usr/bin/env bash
# Download the MedCalc-Bench test split and print a schema/sanity report.
#   ./scripts/download_medcalcbench.sh [data_dir] [source]
# source: verified (default, 1,100 rows) | v1.2 | v1.0
set -euo pipefail

DATA_DIR="${1:-data}"
SOURCE="${2:-verified}"

mkdir -p "${DATA_DIR}"
python3 - "$DATA_DIR" "$SOURCE" <<'PY'
import collections, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())   # run from the repo root
from evalkit.benchmarks.medcalcbench.loader import MedCalcBenchLoader, SOURCES

data_dir, source = Path(sys.argv[1]), sys.argv[2]
loader = MedCalcBenchLoader(source=source)
print(f"[medcalc] source={source}  url={SOURCES[source]['url']}")
path = loader.download(data_dir)
print(f"[medcalc] file: {path}  ({path.stat().st_size/1e6:.1f} MB)")

examples = loader.load(data_dir)
print(f"[medcalc] {len(examples)} examples (expected {SOURCES[source]['expected_rows']})")
print("[medcalc] categories:      ", dict(collections.Counter(e.metadata['category'] for e in examples)))
print("[medcalc] Output Type col: ", dict(collections.Counter(e.metadata['output_type'] for e in examples)))
print("[medcalc] inferred types:  ", dict(collections.Counter(e.metadata['answer_type'] for e in examples)))
print(f"[medcalc] distinct calculators: {len({e.metadata['calculator_name'] for e in examples})}")

no_bounds = [e for e in examples
             if e.metadata['answer_type'] == 'numeric' and not e.reference['lower_limit']]
print(f"[medcalc] numeric rows without bounds (graded by exact match): {len(no_bounds)}")

blank = [e for e in examples if not e.input['patient_note'] or not e.reference['answer']]
print(f"[medcalc] rows with empty note or answer: {len(blank)}")

g = None
try:
    from evalkit.benchmarks.medcalcbench.grader import MedCalcBenchGrader
    g = MedCalcBenchGrader()
except Exception as e:
    print("[medcalc] (grader not loaded:", e, ")")
if g:
    flagged = [e for e in examples if g._audit_lookup(e.metadata['calculator_id'], e.metadata['calculator_name'])[0]]
    noted   = [e for e in examples if g._audit_lookup(e.metadata['calculator_id'], e.metadata['calculator_name'])[2]]
    print(f"[medcalc] audit: {len(flagged)} rows on ground-truth-affected calculators "
          f"(excluded from overall_excluding_flagged); {len(noted)} rows carry audit notes")

ex = examples[0]
print("\n[medcalc] first example:")
print("  id:        ", ex.id)
print("  calculator:", ex.metadata['calculator_name'], f"(id {ex.metadata['calculator_id']})")
print("  question:  ", ex.input['question'][:120])
print("  answer:    ", ex.reference['answer'], "bounds:", ex.reference['lower_limit'], "-", ex.reference['upper_limit'])
PY

cat <<'EOF'

Next:
  python -m evalkit.runner --config configs/medcalcbench.yaml --limit 20 --dry-run   # wiring check, no API calls
  python -m evalkit.runner --config configs/medcalcbench.smoke.yaml                  # 20 real examples
  python -m evalkit.runner --config configs/medcalcbench.yaml                        # full 1,100

If "inferred types" looks wrong for a calculator, fix `infer_answer_type` in
evalkit/benchmarks/medcalcbench/loader.py before running the full set.
EOF
