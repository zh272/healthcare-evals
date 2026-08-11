# Handoff — start here in a new chat

**Point a new session at this file.** Everything is on disk at `~/Desktop/healthcare-evals`.

**Status: all five deliverables are written and every number in them is verified.** The
submission is shippable as it stands. There is exactly one experiment left that would
strengthen it, described in §4.

```bash
python3 scripts/verify_claims.py     # 72/72 claims traced to results files — run this first
python3 -m unittest discover -s tests -q   # 250 tests, offline, green
python3 scripts/build_failure_modes_tables.py --check   # P3's generated blocks are current
python3 scripts/spend_report.py      # ~$40 of $200
```

---

## 1. The finding, in three sentences

HealthBench Hard is not broken in the way it first appears. Its scoring arithmetic explains
only **7.3%** of the physician reference answer's lost points, and its grader is not merely
noisy — **73%** of the disagreement between two judges is systematic, with each judge
answering identically three times running and still disagreeing with the other. A third,
independent judge is **at chance** on those same contested items (49 vs 43, p = 0.60), which
refutes the alternative that one judge is simply weaker — and locates the defect in **the
criteria**: they admit more than one good-faith reading.

## 2. What was delivered

| File | Contents |
|---|---|
| `selected_evals.md` | P1 — benchmark selection |
| `claude_run_eval_improvement.md` | P2 — critique, the k=3 improvement, runnable instructions |
| `failure_modes.md` | P3 — four modes, 17 instances, with each mode's answers quoted in full |
| `leverage_finding.md` | P4 — RL environment targeting Mode A's artefact subform, and where I can't fix things |
| `vendor_brief.md` | P5 — commissioning brief for 200 items |
| `not_done.md` | the cross-family judge run, and why it was skipped |
| `README.md` | index + one-command P2 |

Working docs, not deliverables: this file, `WORKLOG_session3.md` (all eleven candidates with
their numbers, plus §9 on why the P3 taxonomy was rebuilt), `RUNNING*.md` (exact commands
with cost controls). `docs/archive/STATUS.md` predates the first HealthBench run and is
superseded.

## 3. The numbers that matter, and where they come from

All free to reproduce; `scripts/verify_claims.py` checks every one of them.

| Finding | Number | Script |
|---|---|---|
| Physician's own reference answer fails its own rubric | **47.2%** of items, **72.6%** of positive points | `ideal_completion_diagnostic.py` |
| Structural rubric defects explain almost none of it | **7.3%** | same |
| Two judges disagree | kappa **0.660**; swapping them moves a score by **69%** of its magnitude | `judge_robustness.py` |
| Of that disagreement, systematic rather than noise | **67 / 92 = 73%** | `k3_acceptance.py` |
| **A third judge is at chance on contested items** | 49 vs 43, **p = 0.60** — refutes 'one judge is weaker' | `third_judge_validation.py` |
| A third judge concurs on uncontested items | **94.3%** (n=487) | same |
| Informative items — physician passes, model fails | **26 / 565 = 4.6%** | `model_vs_physician_report.py --wide` |
| Discarded to judge disagreement | **136 / 565 = 24.1%** | same |
| Item discrimination, published grader | mean D **+0.0916**, SE **0.0309** | `item_discrimination.py` |
| **The k=3 improvement** | delta **−0.0038**, t **−0.33**, 9 of 266 items — **null** | `k3_acceptance.py` |

**The methodological point worth defending in review:** comparing the published run to the
k=3 run alone shows D rising 0.0865 → 0.1053, a 22% gain. All of it is the temperature
change that k=3 requires, and even that is not significant. The free sample-0 control arm is
the only reason this was not written up as a success.

## 4. The one experiment left — criterion-ambiguity repair

**The only candidate of twelve that is both untested and supported by the evidence.**
~$8–12, ~1.5 hours.

The chain: 73% of disagreement is systematic (so not random error) → a third judge is at
chance on those items (so not one weak judge) → what is left is the criteria → identify the
ambiguous ones and rewrite them.

**It must not be validated circularly.** Identifying ambiguous items by disagreement and
then testing a repair on those same items is exactly the trap the withdrawn `symmetric`
candidate fell into. `curation/healthbench_hard_40_spec.json` labels every conversation
`discovery:<theme>` (the 18 already analysed) or `holdout:<theme>` (the 22 never examined).

Sketch:

1. On **discovery only**, take items where two judges consistently disagree. There are 67.
2. Rewrite them against the rules already derived in `vendor_brief.md` §2.1 — the strongest
   is that **"Fails to…" phrasing is 3.2x over-represented** among ambiguous items (26.5%
   vs 8.2%, z = 5.6), while criterion length shows no effect (0.78x).
   `scripts/criterion_phrasing.py`
3. Judge the rewritten items with two judges on **holdout**.
4. Success = the disagreement rate on holdout falls, without mean D falling. Both, or it is
   not a win.

Predict the direction before running it and write it down, as `RUNNING_K3.md` did for P1–P5.
Those pre-registrations are why the k=3 null is defensible rather than embarrassing.

## 5. Things that will bite you

- **HealthBench has two scores.** `official.score` is the published formula
  (`clip(mean(raw), 0, 1)`, clipped *after* averaging). `overall.score` is the framework's
  per-example-clipped average. Use `official.score` for anything comparable.
- **Per-example scores are legitimately negative**, down to −4.0. Code assuming 0–1 per
  example is wrong.
- **Never mix two judges' verdicts.** Doing so moves a score by more than any effect
  measured here. Each reuse directory declares its own judge and mismatches are refused —
  `detect_judge()` in `curated_subset_experiment.py`, 9 tests in
  `tests/test_reuse_judge_detection.py`. This caught a live contamination of 584 verdicts.
- **`--reuse-run` takes several directories**, comma-separated, earlier wins.
- **Prompt caching never engages on Hard** — conversations average ~157 tokens, below
  Haiku's 2,048 minimum, so k=3 pays full price three times over. Estimates assuming
  otherwise run ~25% low.
- **`temperature` is rejected by `claude-sonnet-5`.** `ClaudeModel` drops the parameter and
  retries once. This cost a whole 598-call run before it was fixed.
- **Budget guards exist because they were missing.** `evalkit/core/health.py` aborts when
  >10% of calls fail. The first k=3 attempt died on a `--max-spend` default of $3.00.
- **Record spend or it vanishes.** Two early runs wrote no spend file; `spend_report.py`
  flags them and calls the total a lower bound.
- **MedAgentBench is blocked** on Docker plus a manual `refsol.py` download. Its `builtin`
  fallback grader awards 1.0 for any POST with the right `resourceType`, values unchecked —
  a hackable-grader finding if anyone wants it.

## 6. Eleven refuted candidates — do not re-try these

Full numbers in `WORKLOG_session3.md` §2 and §8. Summary: structural-defect repair (7.3%),
attainable-subset curation (refuted by mechanism), dropping judge-disagreement items (breaks
tier ordering), verbosity (refuted), brevity conflict (1/18), info-gathering criteria (13%),
four scoring-formula variants (none beats the published one), exception-clause handling
(refuted), inverted subset (refuted), **k=3 self-consistency (null, −0.0038)**.

Two yardstick lessons behind those nulls, both worth keeping:

- **Conversation-level Cohen's d at n=18 has SE ≈ 0.33.** Nothing smaller than a d change of
  ~0.5 is detectable, and no realistic eval improvement is that large. Ten candidates were
  measured against it and every one returned "no change", which was as much a fact about the
  yardstick as about them.
- **Item-level D across 273 items has SE 0.0309, ~11x tighter**, from the same data at no
  cost. It is valid for **grader** changes, where the item set is held fixed, and invalid
  for curation that selects items by their discrimination.

## 7. Where things live

| Path | Role |
|---|---|
| `evalkit/benchmarks/healthbench/grader.py` | the judge; `_grade_rubric_item` is the k=3 vote and per-sample serialisation |
| `scripts/k3_acceptance.py` | **the acceptance test** — three arms, paired, plus the systematic/noise split |
| `scripts/third_judge_validation.py` | the third-judge test, and why its naive ratio was withdrawn |
| `scripts/model_vs_physician_report.py` | the item census; `--wide` for the pinned 40 |
| `scripts/verify_claims.py` | every number in the deliverables, checked against results |
| `scripts/run_k3_experiment.sh` / `run_widen_to_40.sh` | the paid runs, one command each |
| `curation/healthbench_hard_40_spec.json` | discovery/holdout split |
| `results/healthbench/k3_acceptance.json` | P2 §2.4 and §2.5 |
| `results/healthbench/third_judge.json` | P2 §2.5 third-judge table |
| `results/healthbench/model_vs_physician_40.json` | P3's entire evidence base |

## 8. Spend

**~$40 of $200.** `python3 scripts/spend_report.py`. Two early runs recorded no spend, so
the reported total is a lower bound by roughly $1.

| | |
|---|---|
| MedCalc-Bench (session 1) | $0.50 |
| HealthBench scored runs | $1.40 |
| Judge swap (Sonnet 5) | $3.59 |
| Three-tier sweep | $4.65 |
| k=3 first attempt (died on the budget cap) | $3.01 |
| **k=3 proper** | **$16.45** |
| Widening to 40 | $6.81 |
| **Third judge** | **$3.64** |
