# Healthcare evals — HealthBench Hard, critiqued and repaired

A critique of HealthBench Hard as a measurement instrument, one improvement implemented and
measured, a failure-mode taxonomy, and a plan to act on it.

**The short version:** the improvement did not work, and finding out why relocated the
defect. HealthBench Hard's problem is not its scoring arithmetic (explains 7.3%) and not its
grader's stability (73% of judge disagreement is systematic, not noise). It is that its
criteria ask for more than a good answer contains, and ask for it ambiguously enough that
two capable judges consistently disagree about a quarter of them — and a third, independent
judge is at chance on exactly those items, which rules out one judge simply being weaker.

Total API spend: **~$40**.

## Run P2 in one command

```bash
python3 scripts/k3_acceptance.py
```

Free, no API key, no network. Reproduces every number in `claude_run_eval_improvement.md`
§2.4 and §2.5 from checked-in results.

For a clean environment first:

```bash
python3 -m venv .venv && source .venv/bin/activate    # Python 3.10+; 3.9 will not work
pip install -e ".[dev]"
export SSL_CERT_FILE=/etc/ssl/cert.pem                # macOS only, if certificate errors
```

## The documents

| File | What it is |
|---|---|
| **`selected_evals.md`** | **P1** — which benchmarks, grouped by what they can and cannot measure, and why these were picked |
| **`claude_run_eval_improvement.md`** | **P2** — critique on top, the improvement in the middle, runnable instructions at the bottom |
| **`failure_modes.md`** | **P3** — four named failure modes with item-level evidence, and what did not make the cut |
| **`leverage_finding.md`** | **P4** — how Anthropic could act on Mode A's artefact subform, including where I don't know how to fix things |
| **`vendor_brief.md`** | **P5** — commissioning brief for 200 items: what to buy, how to accept it, and the four properties the finished eval should have that HealthBench Hard does not |
| **`not_done.md`** | The cross-family judge run and why I chose not to do it, plus where I deliberately underinvested |

Working documents, not deliverables: `HANDOFF.md` (session-to-session state),
`WORKLOG_session3.md` (all eleven candidate improvements with their numbers),
`RUNNING.md` / `RUNNING_K3.md` / `RUNNING_WIDEN.md` (exact commands with cost controls).

## The P2 improvement, checked in

| | |
|---|---|
| Grader code | `evalkit/benchmarks/healthbench/grader.py` — `_grade_rubric_item` is the k=3 majority vote |
| Runner | `scripts/run_k3_experiment.sh` — the paid run, one command, ~$16.45 |
| Item set | `curation/healthbench_hard_40.json` (pinned 40), `curation/healthbench_hard_40_spec.json` (discovery/holdout split) |
| Acceptance test | `scripts/k3_acceptance.py` — three arms, paired, plus the P5 decomposition |
| Results | `results/healthbench/k3_acceptance.json`, `k3_mechanism.json`, `item_discrimination*.json` |
| Tests | `python3 -m unittest discover -s tests -q` — 250 tests, offline, no API key |
| **Failure explorer** | **Open `results/healthbench/failure_explorer.html`** — it is checked in, no build step. All 40 conversations, sortable and filterable: prompt, physician reference answer, both model answers, per-item verdicts from both judges. Open this before reading P3. Rebuilding it (`scripts/build_failure_explorer.py`) needs the dataset downloaded first. |
| **How P3 was derived** | `python3 scripts/mode_discovery.py` — the discovery pass, including the hypothesis it killed. Mode assignments live in `curation/failure_mode_assignment.json`. |

## Everything else that is free to run

```bash
python3 scripts/ideal_completion_diagnostic.py      # the physician fails 47.2% of its own rubric
python3 scripts/model_vs_physician_report.py --wide # the item census on 40 conversations
python3 scripts/judge_robustness.py                 # kappa 0.660, judge swings the score 69%
python3 scripts/item_discrimination.py              # the acceptance metric, mean D
python3 scripts/k3_mechanism_check.py               # pre-registered mechanism checks P1-P3
python3 scripts/third_judge_validation.py           # third judge at chance on contested items
python3 scripts/spend_report.py                     # where the money went
python3 scripts/mode_discovery.py                   # how P3's modes were found, incl. one that died
python3 scripts/criterion_phrasing.py               # the drafting rules behind vendor_brief.md §2.1
python3 scripts/verify_claims.py                    # every number in the docs, checked
```

`scripts/audit_healthbench_rubrics.py --subset hard` needs the dataset:
`python3 scripts/download_healthbench.py --subset hard` (free, network only).

## Architecture

`evalkit` is a small framework with benchmarks as plugins — MedCalc-Bench, HealthBench,
MedAgentBench. A benchmark supplies a loader, an executor and a grader, and registers
itself; the runner, cost tracking, response cache, budget guards and HTML reporting are
shared. `README` for adding a fourth is the `registry` docstring in
`evalkit/core/registry.py`.

Every number in the markdown files traces to a row in a results file and a line of grader
code; the pointer is given inline where the number appears, and
`python3 scripts/verify_claims.py` checks all 72 of them against the results on every run.
`python3 scripts/build_failure_modes_tables.py --check` does the same for the criteria,
verdicts and model excerpts quoted in P3.

## Reading order for a reviewer with 30 minutes

1. `claude_run_eval_improvement.md` §1.2 and §1.4 — the two findings the rest depends on
2. §2.4 — the result, and the control arm that stopped it being written up as a success
3. `failure_modes.md` §1 — the four modes and the rule for classifying a new failure
4. `not_done.md`
