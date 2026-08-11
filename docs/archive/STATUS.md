# Status — 2026-08-09

**Phases 0-3 are code-complete and tested offline: 90 tests, all three benchmarks
registered.** Nothing has run against real data or a real API yet. `RUNNING.md` has the
exact commands; this file is what to be suspicious of.

## What the sources turned out to be (both plans were wrong in places)

**HealthBench** — grader template, scoring formula and data URLs ported verbatim from
`openai/simple-evals/healthbench_eval.py`. One thing the plan missed: the official metric
is `clip(mean(raw scores), 0, 1)` — the clip happens **after** averaging, and per-example
scores can go negative because rubric items carry negative points. Averaging clipped
per-example scores gives a different (higher) number. Both are reported: `official.score`
is the published formula, `overall.score` is the framework's generic one.

**MedAgentBench** — two findings that invalidate the plan's §2.3:

1. **POSTs are never executed.** Upstream answers a POST with a canned success string and
   never sends it; only GETs reach the server. So there is no state to diff, no per-task
   reset, and no DB snapshot/restore — all of which the plan budgeted for. Write tasks are
   graded from the POST payloads in the transcript.
2. **The official grader is not in the repo.** `eval.py` imports `refsol.py`, which
   upstream distributes only through a manual Stanford Box link. It can't be vendored.
   The grader therefore has a `refsol` backend (imports your downloaded copy, dispatches by
   task-id prefix, official scores) and a `builtin` fallback that checks only what's
   generically checkable and tags every result `unofficial: true`.

Also: the agent protocol is **plain text** (`GET url`, `POST url\n{json}`, `FINISH([...])`),
not tool-use. `MedAgentTextExecutor` reproduces it verbatim; `interaction_mode: tools`
offers native Claude tool-use as a clearly-labelled non-official alternative.

## Cost efficiency (added 2026-08-10)

Audited every API call path against the published pricing. Two prompts were being resent
at scale, and both are now cached at a breakpoint that leaves the prompt byte-identical:

- **HealthBench judge** — the grader template plus the full conversation was resent once
  per rubric item, ~10x per example. Now cached, and the first item is graded alone to
  warm the cache before the rest fan out (firing all of them at once would race and every
  request would pay the 1.25x write instead of the 0.1x read).
- **MedAgentBench** — the ~12 KB FHIR function list was resent on every step of every one
  of the 300 tasks. Now a single cache entry serves the whole run.
- **MedCalc-Bench** — nothing repeats across examples; there is no prefix worth caching.
  `sample_size` is the only lever.

Also added: `--estimate` (projected cost, no API calls), `--max-spend` / `max_spend_usd`
(hard cap that stops mid-run, cancels pending work, and still writes partial results),
per-call cost accounting into `summary.json → spend` and the report header, and a price
table in `evalkit/core/pricing.py` checked against the docs on 2026-08-10.

One subtlety worth keeping: every executor and the judge wrap model calls in broad
`except Exception` so a single bad example can't kill a long run — `BudgetExceeded` is
explicitly re-raised through all of them, or a run that hit its cap would silently score
every remaining example 0. `tests/test_budget_propagation.py` pins that behaviour.

**Not implemented: the Batch API (50% off input and output).** It's the largest remaining
saving and evals are the ideal batch workload, but it needs a submit/poll/collect path in
the runner and can't cover MedAgentBench's sequential loop. Worth doing before any
repeated full runs.

## Done

**Phase 0 — scaffolding**

- [x] Repo skeleton, `pyproject.toml` (anthropic, pydantic, pyyaml, jinja2, pandas, requests, tenacity, tqdm; docker under the `agent` extra).
- [x] Core dataclasses + ABCs: `Example`, `ModelResponse`, `ExecutionTrace`, `GradeResult`, `RunRecord`; `Model`, `DataLoader`, `Environment`, `Executor`, `Grader`.
- [x] `SingleTurnExecutor` **and** `AgentLoopExecutor` (the agent loop is written now so Phase 3 only needs the FHIR env, tool schemas, and grader).
- [x] `ClaudeModel` — Anthropic SDK, exponential backoff via tenacity, tool-use passthrough, extended-thinking support, thread-safe cumulative usage.
- [x] Config loader (pydantic, matches plan §1.4) + `runner.py` CLI with `--limit`, `--dry-run`, `--report-only`, `--no-cache`, `--list`.
- [x] SQLite response cache keyed on `(benchmark, example_id, model, prompt_hash)`; errors not cached; hit/miss counts land in `summary.json`.

**Phase 1 — MedCalc-Bench**

- [x] `download_medcalcbench.sh` (clones, locates the test split across its several historical paths, prints row count + columns).
- [x] `MedCalcBenchLoader` — csv/json/jsonl tolerant, column-alias mapping, category subset filter, stratified sampling by calculator.
- [x] Prompts: `json_cot` (mirrors the original repo's zero-shot-CoT JSON prompt, for comparability with published numbers) and `tagged` (`<answer>`).
- [x] `MedCalcBenchGrader` — numeric within the dataset's own lower/upper bounds, integer exact match when no bounds, date parsing, weeks/days tuples, normalized categorical. Answer extraction handles JSON, fenced JSON, truncated JSON, `<answer>` tags, `Answer:` lines, and last-line fallback.
- [x] `MetricAggregator` — overall mean, SE, 95% CI, pass rate, breakdowns by category / calculator / answer type, token usage, `overall_excluding_flagged`.
- [x] Unified HTML reporter — one Jinja template, per-benchmark renderers, side-by-side model columns, client-side search/filter/sort, a "models disagree" filter, expandable notes and gradings, config snapshot in the footer.
**Phase 2 — HealthBench**

- [x] `HealthBenchLoader` — base/hard/consensus, direct JSONL download, conversation in `input`, rubric items in `reference`, theme/tags in `metadata`, stratified sampling by theme.
- [x] `GRADER_TEMPLATE` copied verbatim from simple-evals (a test asserts it hasn't been paraphrased — the scores are sensitive to the wording).
- [x] `HealthBenchGrader` — concurrent per-rubric-item judging, capped retries on unparseable judge JSON (upstream retries forever), per-tag scores, full rubric detail in `GradeResult.details`.
- [x] `HealthBenchAggregator` — the official `clip(mean(raw), 0, 1)` plus a 1,000-sample bootstrap SE, alongside the framework's generic metric; per-axis and per-theme tag breakdowns.
- [x] Rubric-level report rendering: failed criteria first, with the judge's explanation.

**Phase 3 — MedAgentBench**

- [x] `MedAgentTextExecutor` — upstream's exact prompt and GET/POST/FINISH loop, including the `&_format=json` suffix, the canned follow-up injections, and invalid-action termination.
- [x] `FhirEnvironment` (live GETs, recorded POSTs) and `OfflineFhirEnvironment` (canned responses, used by the tests — no Docker needed).
- [x] `tools.py` — all nine FHIR operations as Claude tool-use schemas plus `finish`, for the non-official `interaction_mode: tools`.
- [x] `MedAgentBenchLoader` — v1/v2, category from the task-id prefix, raw record preserved for refsol.
- [x] `MedAgentBenchGrader` — `refsol` backend (official; imports your downloaded refsol.py, `_ResultShim` mimics AgentBench's `TaskOutput` with both attribute and dict access) and `builtin` fallback (unofficial, tagged as such everywhere).
- [x] `setup_medagentbench.sh` — repo, Docker container, data, schema report, and an explicit refsol.py check.

**Testing**

- [x] 90 tests, all passing offline with no network, no API key, no Docker (`pytest` or `python -m unittest discover -s tests`). Includes end-to-end fixture runs that render real reports for all three benchmarks.

## Not done — needs your machine

The build environment has no PyPI, GitHub, HuggingFace, or Docker access from its shell,
and no `ANTHROPIC_API_KEY`. (Dataset *metadata* below was read through a separate
web-fetch path — the schema is confirmed; the rows themselves were never downloaded.)
So everything below is untested against reality:

- [ ] **`pip install -e ".[dev]"`** — nothing was installed here; the code ran on stdlib + jinja2 only. `runner.py`, `config.py`, and `claude.py` compile cleanly but have **never been executed** against real pydantic/anthropic/tenacity. Expect first-run friction here, not in the graders.
- [ ] **Real MedCalc-Bench data.** Everything so far ran on `tests/fixtures/medcalc_sample.csv` — 8 rows I wrote by hand (synthetic vignettes, ground truths computed manually) purely to exercise each grading path. No benchmark row has touched this code. The *schema* is confirmed against the HF dataset API (see below), so the column aliases are right; what's unverified is the data itself — how `Output Type` is spelled per row, which calculators ship without bounds, and whether `infer_answer_type` classifies all 55 correctly. `./scripts/download_medcalcbench.sh` prints exactly that report before you spend a cent.
- [ ] **Cross-check the grader against the repo's `evaluate.py`.** The grader implements the semantics described in the plan (bounds for decimals, exact for integers, date/weeks-days/categorical special cases), derived from the dataset's own `Lower Limit`/`Upper Limit` columns rather than from a copy of their code. Before quoting numbers, diff the two on the full test split — a 20-line script that grades the same ground-truth answers with both implementations and reports disagreements is the fastest check.
- [x] ~~Populate `calculator_flags.json`~~ — done, from the audit paper ([arXiv 2603.02222](https://arxiv.org/abs/2603.02222), Krohn-Grimberghe, "MedCalc-Bench Doesn't Measure What You Think"). Two tiers, matched on calculator name: **ground_truth_affected** (Charlson Comorbidity Index, APACHE-II — the paper attributes wrong labels to both) sets `flagged: true` and drives `overall_excluding_flagged`; **implementation_errors** (17 more: CKD-EPI, MELD-Na, HOMA-IR, Child-Pugh, MME, HEART, SIRS, SOFA, GCS, Framingham, RCRI, MDRD, CURB-65, Glasgow-Blatchford, FIB-4, steroid conversion, QTc) attach an `audit_note` and are excluded from nothing. Verify the `match` strings against the real Calculator Name column once the data is downloaded.
- [ ] Smoke run (`--limit 20`) then full run.

### Recommended first-run sequence

```bash
pip install -e ".[dev]" && pytest                     # 90 tests, no network needed
export ANTHROPIC_API_KEY=sk-...
./scripts/download_medcalcbench.sh data verified      # download + schema/type sanity report
python -m evalkit.runner --config configs/medcalcbench.yaml --limit 20 --dry-run
python -m evalkit.runner --config configs/medcalcbench.smoke.yaml
```

Read the `--dry-run` report before spending money: it exercises loader → prompt → grader →
aggregator → HTML with a stub model, so anything structurally wrong surfaces for free.
Then open the smoke-run `report.html` and hand-check 3-4 gradings — especially a
weeks/days row and a no-bounds numeric row — before committing to all 1,100.

## Data source — resolved

Confirmed against the HuggingFace dataset API (2026-08-09), not assumed:

| source | dataset | test rows | gated | notes |
|---|---|---|---|---|
| `verified` **(default)** | `nsk7153/MedCalc-Bench-Verified` | 1,100 | no | maintained successor, corrected labels; repo `nikhilk7153/MedCalc-Bench-Verified` |
| `v1.2` | `ncbi/MedCalc-Bench-v1.2` | 1,100 | no | reproducibility only |
| `v1.0` | `ncbi/MedCalc-Bench-v1.0` | 1,047 | **yes (manual approval)** | the original NeurIPS split |

Two consequences: the loader now downloads a plain ungated CSV directly (no git clone, no
HF library, no auth), and **v1.0 would have violated the plan's "no manual data-access
approval" constraint** — it's gated on HF. Verified is not.

The schema is confirmed identical across all three, and matches the loader's column
aliases exactly: `Row Number, Calculator ID, Calculator Name, Category, Output Type,
Note ID, Note Type, Patient Note, Question, Relevant Entities, Ground Truth Answer,
Lower Limit, Upper Limit, Ground Truth Explanation`. The real data also ships an
**`Output Type`** column the plan didn't mention; the loader now uses it to disambiguate
numeric vs categorical, while letting unambiguous ground-truth shapes (dates, weeks/days
tuples) override it.

## Findings from the audit paper worth acting on
- **Our grading rule is confirmed correct.** The paper states the protocol as ±5% tolerance (the Lower/Upper limit columns) for equation-based calculators, exact match for rule-based — exactly what `_grade_numeric` does.
- **Our default prompt matches theirs.** Appendix A.1's baseline template is the same zero-shot JSON `{"step_by_step_thinking", "answer"}` prompt as `prompts.py::SYSTEM_JSON_COT`, so `json_cot` results are comparable to published numbers.
- **Consider an open-book prompt variant.** The paper's headline result: appending the calculator specification to the prompt took a mid-range model from 51.9% → 81.5%, beating every published RL/agentic system. That's a third `prompt_style` (spec text lives in the MedCalc-Bench repo's Python docstrings) and would make the eval measure parameter extraction rather than formula recall. Cheap to add; changes what the benchmark is measuring, so run it *alongside* `json_cot`, not instead of it.
- **Expect a ceiling below 100%.** The paper's residual-error audit puts the practical upper bound at 94.7–97.4%, with the remainder being ground-truth issues and genuinely ambiguous vignettes.

## Assumptions worth challenging

1. **Bounds-driven numeric grading.** Rows carry `Lower Limit`/`Upper Limit` (the dataset's ±5% band for decimal answers); the grader uses them when present and falls back to exact match otherwise. If the official script instead keys tolerance off calculator ID, switch `_grade_numeric` to a per-ID table — the seam is already isolated in one method.
2. **Answer-type inference by pattern.** `infer_answer_type` sniffs the ground truth (date → weeks/days → numeric → categorical) and honours an `output_type` column if the data ships one. If a calculator's expected format is ambiguous, pin it explicitly rather than trusting the sniffing.
3. **Prompt style.** Default is `json_cot` to stay close to published numbers. `tagged` is available; it changes scores, so don't mix styles within a comparison.
4. **Scores normalized 0-1 everywhere**, so the cross-benchmark rollup in `all_summary.json` is arithmetically valid — but a 0.7 on MedCalc and a 0.7 on HealthBench mean different things. The report keeps them in separate columns for that reason.

## Open risks, by benchmark

**All three** — `pip install` and the anthropic/pydantic/tenacity code paths have never
executed. That is the most likely place a first run breaks, and it is cheap to find out:
`pytest`, then `--dry-run`.

**MedCalc-Bench** — schema confirmed, data unseen. Read the download script's type
distribution before the full run.

**HealthBench** — the three blob URLs come from the current `main` of simple-evals but
were not fetched (too large for the build sandbox); if one 404s the loader says so and
names the fallbacks. The judge defaults to Claude while published numbers used GPT-4.1, so
leaderboard comparisons are indicative, not exact. The base subset is expensive — sample it.

**MedAgentBench** — highest risk, and the go/no-go is still real: Docker must work and the
FHIR image (Jan 2025) must still run. Task-record field names are inferred, not seen — the
loader is tolerant and `setup_medagentbench.sh` prints the true schema, but if `sol` is
named something else the builtin backend loses its comparison (refsol is unaffected, since
it receives the raw record). And without the Box download there is no official score at all.

## Next steps

1. `pytest`, then MedCalc end-to-end (`RUNNING.md`).
2. HealthBench on `--limit 5`; hand-read a few judge explanations against their rubric items.
3. MedAgentBench setup script — Docker go/no-go, and fetch refsol.py.
4. Phase 5: sweep `models_under_test` across all three, then the written summary.
