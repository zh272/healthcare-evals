# Widening to the pinned 40 — ready to run

**Status: staged, not yet run.** Run it *after* `run_k3_experiment.sh`, so the k=3 result
decides which grader the widened set is judged with.

```bash
cd ~/Desktop/healthcare-evals && source .venv/bin/activate
bash scripts/run_widen_to_40.sh --estimate     # free
bash scripts/run_widen_to_40.sh                # ~$6.6
```

## What it buys, in order of importance

**1. The right to quote absolute numbers.** The curated 18 were chosen purposively for a
different experiment — 8 of 18 carry a rubric defect, against a population rate of 10.1%,
about **4x enrichment**. Paired before/after comparisons on them are fine; absolute
magnitudes are not quotable as HealthBench properties. The pinned 40 are theme-stratified,
so they are.

**2. A taxonomy base that can carry a taxonomy.** Right now the informative cell is 18
items, yielding **12 failure-mode instances across 7 conversations, with 2 conversations
supplying half of them**, touching 3 of 7 themes. `emergency_referrals`,
`health_data_tasks`, `complex_responses` and `context_seeking` contribute nothing at all.
The brief asks for 3–6 modes that carve at the joints; that cannot be argued from 12
clustered instances.

**3. A discovery/validation split that isn't circular.** `curation/healthbench_hard_40_spec.json`
labels every conversation `discovery:<theme>` (the 18 already analysed) or
`holdout:<theme>` (the 22 never looked at). Modes are read off discovery; a grader change
they suggest is validated on holdout. Without this, an improvement derived from failure
analysis and then validated on the same conversations is fitted to the data that suggested
it — the trap `symmetric` fell into.

| | conversations | rubric items |
|---|---|---|
| discovery (the 18) | 18 | 299 |
| holdout (new) | 22 | 286 |
| **total** | **40** | **585** |

Note `communication` appears only in discovery, so a communication-specific mode has no
holdout to validate against. Say so rather than quietly generalising.

## The three legs

| leg | model | judge | cost |
|---|---|---|---|
| 1 | haiku-4-5 | sonnet-5 | $2.47 |
| 2 | haiku-4-5 | haiku-4-5 | $0.60 |
| 3 | opus-5 | sonnet-5 | $2.47 + ~$1.07 for 22 Opus responses |
| | | **total** | **~$6.6** |

Leg 2 is not optional. Every item in the report must carry the same verdict from two
judges, because kappa between them is 0.660 — a single judge's verdict on a single item is
not evidence. That gate currently discards 23.7% of items, which is itself one of the
strongest findings in the critique.

## Two bugs fixed to make this possible

- **`--reuse-run` now takes several directories**, comma-separated, earlier wins. Needed
  because the 22 new conversations' responses live in the runner's directory while the
  Sonnet verdicts already paid for live in the curated one. With one directory, one or the
  other gets re-paid for.
- **Judge detection per directory.** `--reuse-judge` is a single value describing every
  directory at once, so multi-directory reuse would have silently mixed a Haiku-judged run
  into a Sonnet-judged score — a contamination larger than any effect being measured. Each
  directory now declares its own judge (`analysis.json`, or a single-model spend record)
  and mismatches are **refused, not guessed**. First run of this caught it live: 584
  Haiku verdicts were about to be reused under a Sonnet run. 9 tests in
  `tests/test_reuse_judge_detection.py`.

## Before numbers, on the defect-enriched 18

Regenerate with `python3 scripts/model_vs_physician_report.py`.

| item census, 299 items | n | share |
|---|---|---|
| both physician and model fail — rubric unattainable | 103 | 34.4% |
| both pass | 80 | 26.8% |
| judges disagree — discarded | 71 | 23.7% |
| **physician passes, model fails — informative** | **18** | **6.0%** |
| model passes where physician fails | 14 | 4.7% |
| judge call failed | 13 | 4.3% |

- noise-to-signal **71/18 = 3.9x**
- of the 18: **12 persist at Opus** (failure modes), 5 fixed at Opus (capability gaps)
- 10 of 18 conversations score worse than the physician; **4 of those 10 fail zero
  criteria the physician met** (`2b8b34cf`, `352082a2`, `940b7d31`, `cc1de9cc`) — the gap
  there is negative-point normalisation, not model behaviour

After the run, the same table on 40 conversations lands in
`results/healthbench/model_vs_physician_40.json`, split by discovery/holdout.
