#!/usr/bin/env bash
# Self-consistency (k=3 majority-vote) judging — the P2 improvement run.
#
#   bash scripts/run_k3_experiment.sh --estimate     # free, prints the quote
#   bash scripts/run_k3_experiment.sh                # ~$17.6, two tiers
#
# WHAT THIS IS
# ------------
# The improvement under test is a GRADER change: judge each rubric item k=3 times at
# temperature 1.0 and take the majority verdict, instead of once at temperature 0.
# It targets the best-evidenced flaw in the critique — two judges disagree on identical
# responses at kappa 0.660, and swapping the judge moves a score by ~69% of its own
# magnitude. Majority vote is the standard remedy for sampling noise and is prompt-
# agnostic, so the published judge template is untouched.
#
# WHY ONLY THESE TWO TIERS
# ------------------------
# The acceptance metric is the item discrimination index
#     D(item) = P(pass | opus-5) - P(pass | haiku-4-5)
# which needs exactly these two tiers. claude-sonnet-4-5 feeds only the secondary
# "strictly monotone across all three tiers" count, so it is deliberately NOT run here:
# if D does not move, the third tier is $8.78 spent on a null.
#
# WHY THE COMPARISON IS NOT CONFOUNDED
# ------------------------------------
# k=3 changes two things at once (the vote AND temperature 0 -> 1). The grader now
# serialises the ORDERED per-sample verdicts, so `judge_sample_verdicts[0]` is a
# temperature-matched k=1 arm recovered from this same run at no extra cost. Three arms,
# one bill:
#     before   : published k=1, temperature 0   (already on disk, free)
#     control  : k=1, temperature 1             (sample 0 of this run, free)
#     after    : k=3 majority vote              (this run)
#
# COST — responses are reused from disk, so this is judge calls only.
#     1,794 Sonnet-5 judge calls per tier, ~$8.78 each, ~$17.6 total.
# --max-spend is set to 12 per tier: above the quote, below the point where a runaway
# is expensive. The previous k=3 attempt died against a $3.00 cap after 26 of 36 rows.

set -euo pipefail
cd "$(dirname "$0")/.."

JUDGE=claude-sonnet-5
K=3
CAP=12
EXTRA="${1:-}"

run_tier () {
  local model="$1" reuse="$2" out="$3"
  echo
  echo "=============================================================="
  echo "  tier: $model   ->  $out"
  echo "=============================================================="
  python3 scripts/curated_subset_experiment.py \
      --model "$model" \
      --judge "$JUDGE" \
      --reuse-judge "$JUDGE" \
      --reuse-run "$reuse" \
      --out "$out" \
      --judge-samples "$K" \
      --only-original \
      --max-spend "$CAP" \
      $EXTRA
}

run_tier claude-haiku-4-5-20251001 \
         results/healthbench/curated_sonnet_judge \
         results/healthbench/k3_haiku_judged_by_sonnet5

run_tier claude-opus-5 \
         results/healthbench/sweep_opus5_judged_by_sonnet5 \
         results/healthbench/k3_opus5_judged_by_sonnet5

if [ "$EXTRA" = "--estimate" ]; then
  echo
  echo "Estimate only — nothing was spent. Drop --estimate to run."
  exit 0
fi

echo
echo "=============================================================="
echo "  before / after on the acceptance metric"
echo "=============================================================="
python3 scripts/item_discrimination.py --json results/healthbench/item_discrimination_k3.json
echo
echo "BEFORE (k=1, on disk): mean D = +0.0916, SE 0.0309, 73/273 informative,"
echo "                       26 items skipped for judge failure."
echo
echo "Read the split rate before believing any change in D:"
echo "  python3 scripts/k3_mechanism_check.py"
