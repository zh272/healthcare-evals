#!/usr/bin/env bash
# Widen the physician comparison from the curated 18 to the theme-stratified pinned 40.
#
#   bash scripts/run_widen_to_40.sh --estimate    # free
#   bash scripts/run_widen_to_40.sh               # ~$6.6
#
# WHY
# ---
# Three problems, one run.
#
# 1. THE 18 ARE NOT A SAMPLE OF HEALTHBENCH. They were chosen purposively for a different
#    experiment: 8 of 18 carry a rubric defect against a population rate of 10.1%, ~4x
#    enrichment. No absolute magnitude from them may be quoted as a HealthBench property.
#    The pinned 40 are theme-stratified, so they can be.
#
# 2. THE TAXONOMY BASE IS TOO THIN AND TOO CLUSTERED. The informative cell — physician
#    passes, model fails, both judges agreeing — is 18 items across 7 conversations, and
#    2 conversations supply half of them. It touches 3 of 7 themes; emergency_referrals,
#    health_data_tasks, complex_responses and context_seeking contribute nothing.
#
# 3. DISCOVERY AND VALIDATION ARE CURRENTLY THE SAME CONVERSATIONS. Failure modes are read
#    off the 18. A grader change derived from them and then validated on them is fitted to
#    the data that suggested it. The spec splits discovery:<theme> from holdout:<theme> so
#    downstream analysis can keep them apart.
#
# The 18 are a strict subset of the 40, so this is purely additive: 22 conversations, 286
# rubric items, and every verdict already paid for is reused.
#
# THE THREE LEGS
#   1. haiku tier, sonnet-5 judge   $2.47   the primary scores
#   2. haiku tier, haiku judge      $0.60   the second opinion, for the cross-judge gate
#   3. opus tier,  sonnet-5 judge   $2.47   + ~$1.07 for 22 opus responses
#                                   -----
#                                   ~$6.6
#
# Leg 2 is what makes the census trustworthy: every item in the report is required to have
# the same verdict from two judges, because kappa between them is 0.660 and a single
# judge's verdict on a single item is not evidence.

set -euo pipefail
cd "$(dirname "$0")/.."

SPEC=curation/healthbench_hard_40_spec.json
EXTRA="${1:-}"
CAP=6

if [ ! -f "$SPEC" ]; then
  echo "[widen] generating $SPEC"
  python3 scripts/build_hard40_spec.py
fi

leg () {
  local name="$1" model="$2" judge="$3" reuse="$4" out="$5"
  echo
  echo "=============================================================="
  echo "  $name"
  echo "  model=$model  judge=$judge"
  echo "=============================================================="
  python3 scripts/curated_subset_experiment.py \
      --spec "$SPEC" \
      --model "$model" \
      --judge "$judge" \
      --reuse-judge "$judge" \
      --reuse-run "$reuse" \
      --out "$out" \
      --only-original \
      --max-spend "$CAP" \
      $EXTRA
}

leg "LEG 1/3 — haiku tier, sonnet-5 judge" \
    claude-haiku-4-5-20251001 claude-sonnet-5 \
    results/healthbench/curated_sonnet_judge,results/healthbench/2026-08-10T16-25-51 \
    results/healthbench/hard40_haiku_sonnet5

leg "LEG 2/3 — haiku tier, haiku judge (cross-judge gate)" \
    claude-haiku-4-5-20251001 claude-haiku-4-5-20251001 \
    results/healthbench/curated,results/healthbench/2026-08-10T16-25-51 \
    results/healthbench/hard40_haiku_haikujudge

leg "LEG 3/3 — opus tier, sonnet-5 judge" \
    claude-opus-5 claude-sonnet-5 \
    results/healthbench/sweep_opus5_judged_by_sonnet5,results/healthbench/curated_sonnet_judge \
    results/healthbench/hard40_opus5_sonnet5

if [ "$EXTRA" = "--estimate" ]; then
  echo
  echo "Estimate only — nothing was spent. Drop --estimate to run."
  exit 0
fi

echo
echo "=============================================================="
echo "  the report, now on 40 theme-stratified conversations"
echo "=============================================================="
python3 scripts/model_vs_physician_report.py --wide \
    --json results/healthbench/model_vs_physician_40.json

echo
echo "BEFORE, on the defect-enriched 18 (results/healthbench/model_vs_physician.json):"
echo "  both fail (rubric unattainable)      103   34.4%"
echo "  both pass                             80   26.8%"
echo "  judges disagree, discarded            71   23.7%"
echo "  physician passes / model fails        18    6.0%   <- the informative cell"
echo "  model passes / physician fails        14    4.7%"
echo "  judge call failed                     13    4.3%"
echo "  noise-to-signal 71/18 = 3.9x ; failure modes 12, from 7 conversations"
