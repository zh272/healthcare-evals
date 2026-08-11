# Implementation Plan: Unified Healthcare Eval Framework

**Status:** Phases 0-3 **implemented and tested offline** (2026-08-09) — 90 tests, all three benchmarks registered as plugins. No run against real data or a real API yet. Phases 4-5 partially pre-built. `RUNNING.md` has the exact commands.
**Revision note:** this supersedes the original planning doc in the project knowledge (which is read-only). Changes from the original are marked **[REVISED]** with the reason. Per-task progress is in §4; `STATUS.md` has the operational detail.

**Context docs:** `healthcare_workflow_benchmarks_survey.md` (benchmark survey), `selected_evals.md` (why these 3). Both still apply unchanged.

**Goal:** one Python framework (`evalkit`) with pluggable Model / DataLoader / Grader / Executor / Environment / Reporter components, then three benchmarks on top: **MedCalc-Bench**, **HealthBench** (base + Hard + Consensus), **MedAgentBench**. A 4th benchmark should be a new plugin, not a framework change.

**Scope constraints (unchanged):**
- Only Claude models as models-under-test.
- No benchmark requiring manual data-access approval. **[REVISED — see §2.1: the originally-specified MedCalc-Bench source turned out to be gated. Resolved by switching sources, not by relaxing the constraint.]**
- Grader model defaults to Claude, swappable in config.

---

## 1. Architecture — **built as designed**

### 1.1 Core abstractions

Implemented in `evalkit/core/` exactly as specified. `Example`, `ModelResponse`, `ExecutionTrace`, `GradeResult`, `Model`, `DataLoader`, `Environment`, `Executor`, `Grader`, `MetricAggregator`, `Reporter` all match the original signatures.

Additions made during implementation:

- **`RunRecord`** (`example + trace + grade + model_name`) — one row of `raw_results.jsonl`, with `to_dict`/`from_dict`. Needed so `--report-only` can re-render from disk without re-running anything.
- **`ResponseCache` / `CachedModel`** (`core/cache.py`) — the plan called for response caching; it's implemented as a *Model decorator* over SQLite rather than as runner logic, so the grader model gets caching for free in Phase 2.
- **`EchoModel`** (`core/model.py`) — stub model behind `--dry-run`, letting the full pipeline run with no API key.
- **`parse_json_object`** (`core/grader.py`) — tolerant JSON extraction (fenced, truncated, embedded). Shared by MedCalc answer parsing and, later, the HealthBench judge.

Design principle held: **DataLoader, Grader, and Executor are the only things a new benchmark must implement.**

### 1.2 Repo layout — as built

```
healthcare-evals/
├── README.md, RUNNING.md, STATUS.md, pyproject.toml, .gitignore
├── docs/IMPLEMENTATION_PLAN.md      <- this file
├── configs/
│   ├── medcalcbench.yaml + medcalcbench.smoke.yaml   [ADDED] cheap 20-row config
│   ├── healthbench.yaml
│   └── medagentbench.yaml
├── evalkit/
│   ├── core/{types,model,dataloader,environment,executor,grader,registry,config,cache}.py
│   ├── models/claude.py
│   ├── benchmarks/medcalcbench/{__init__,loader,grader,prompts}.py
│   │   └── data/calculator_flags.json                [ADDED] audit findings, see §2.1
│   ├── benchmarks/healthbench/{__init__,loader,grader,prompts,aggregation}.py
│   ├── benchmarks/medagentbench/{__init__,loader,grader,executor,environment,tools}.py
│   ├── aggregation/metrics.py
│   ├── reporting/{html_report.py,templates/report.html.j2}
│   └── runner.py
├── scripts/{download_medcalcbench.sh,setup_medagentbench.sh}
├── results/<benchmark>/<timestamp>/<model>/{raw_results.jsonl,summary.json} + report.html + all_summary.json
└── tests/{test_medcalcbench_grader,test_pipeline,test_healthbench,test_medagentbench}.py + fixtures/
```

**[REVISED]** Results are nested one level deeper than planned (`<run>/<model>/raw_results.jsonl`) so a multi-model run keeps one directory per run rather than one per model-run.

### 1.3 Config schema

As designed, plus: `seed`, `data_dir`, `cache_path`, `report_title`, `prompt_style`, `interaction_mode`, `loader_options`, `grader_options`, `env_options`. The plugin knobs are read via `getattr`, so a new benchmark can add options without touching the config model.

---

## 2. Benchmark-specific mapping

### 2.1 MedCalc-Bench — **DONE (code); not yet run on real data**

**[REVISED — data source]** The plan specified `github.com/ncbi-nlp/MedCalc-Bench`, test split ~1,047 instances. Verified against the HuggingFace dataset API on 2026-08-09:

| source key | dataset | test rows | gated | status |
|---|---|---|---|---|
| `verified` **(default)** | `nsk7153/MedCalc-Bench-Verified` | 1,100 | no | maintained successor, corrected labels |
| `v1.2` | `ncbi/MedCalc-Bench-v1.2` | 1,100 | no | reproducibility only |
| `v1.0` | `ncbi/MedCalc-Bench-v1.0` | 1,047 | **yes — manual approval** | the original NeurIPS split |

Two consequences:

1. **The originally-specified source violates the project's DUA-free constraint.** v1.0 is gated on HuggingFace behind manual approval. Verified is not. Default switched to `verified`.
2. **No git clone needed.** The loader fetches a plain ungated CSV over HTTPS (`requests`), so `download()` is a single request with no HF library and no auth. The GitHub repo remains a documented fallback.

**[REVISED — schema]** The real schema carries an **`Output Type`** column the plan didn't mention:
`Row Number, Calculator ID, Calculator Name, Category, Output Type, Note ID, Note Type, Patient Note, Question, Relevant Entities, Ground Truth Answer, Lower Limit, Upper Limit, Ground Truth Explanation` (identical across all three sources).

`infer_answer_type` uses it to separate numeric from categorical, but **unambiguous ground-truth shapes override it**: gestational age is typed as a string while its answer is a `('X weeks', 'Y days')` tuple, and grading that as a string would fail any model that formats it differently.

- **Executor:** `SingleTurnExecutor`. Two prompt styles: `json_cot` (default) and `tagged`. **[CONFIRMED]** the audit paper's Appendix A.1 shows the official baseline template is the same zero-shot JSON `{"step_by_step_thinking", "answer"}` prompt as `prompts.py::SYSTEM_JSON_COT`, so `json_cot` results are comparable to published numbers.
- **Grader:** `MedCalcBenchGrader(DeterministicGrader)`. **[CONFIRMED]** the paper states the protocol as ±5% tolerance (the Lower/Upper limit columns) for equation-based calculators and exact match for rule-based — exactly what's implemented. Answer extraction handles JSON, fenced JSON, truncated JSON, `<answer>` tags, `Answer:` lines, and a last-line fallback.
- **No Environment** (stateless). ✔

**[RESOLVED — the calculator-bug audit]** The plan said "cross-check against the known 2026 audit (arXiv 2603.02222) listing ~20 calculator bugs." Paper retrieved and read: Krohn-Grimberghe, *"MedCalc-Bench Doesn't Measure What You Think: A Benchmark Audit and the Case for Open-Book Evaluation"* (https://arxiv.org/abs/2603.02222).

It reports 20+ implementation errors but **only confirms two as corrupting ground-truth labels**, so `data/calculator_flags.json` encodes two tiers rather than one flat list:

- `ground_truth_affected` — **Charlson Comorbidity Index** (a `liver_diease` key typo zeroes liver-disease points for every affected patient) and **APACHE-II** (a mapping mismatch drops chronic-health points; 10 of 19 confirmed ground-truth errors in the paper's residual audit). These set `flagged: true` and drive `overall_excluding_flagged`.
- `implementation_errors` — 17 more (CKD-EPI, MELD-Na, HOMA-IR, Child-Pugh, MME, HEART, SIRS, SOFA, GCS, Framingham, RCRI, MDRD, CURB-65, Glasgow-Blatchford, FIB-4, steroid conversion, QTc). These attach an informational `audit_note` and are **excluded from nothing** — the paper doesn't establish that they corrupt the shipped labels, and silently dropping them would overstate scores.

Matching is on calculator *name* (the paper reports names, not IDs); `flagged_calculator_ids` is available to pin IDs after inspecting the real data.

**[NEW — worth acting on]** The paper's headline finding: appending the calculator specification to the prompt ("open-book") took a mid-range model from 51.9% → 81.5%, beating every published RL-trained and agentic system. Adding a third `prompt_style` is cheap and would reframe the eval as parameter extraction rather than formula recall. Run it *alongside* `json_cot`, not instead of it. Also note the paper's practical ceiling: 94.7-97.4%, the remainder being ground-truth issues and genuinely ambiguous vignettes.

### 2.2 HealthBench — **DONE (code); not yet run**

Grader template, scoring formula and the three data URLs were ported from
`openai/simple-evals/healthbench_eval.py` (source retrieved 2026-08-09). `SingleTurnExecutor` reused unchanged.

**[REVISED — the official metric is not a plain mean.]** `calculate_score` divides achieved points by the sum of *positive* points, and rubric items carry negative points, so a per-example score can be **negative**. simple-evals then computes `clip(mean(raw scores), 0, 1)` — clipping **after** averaging — with a 1,000-sample bootstrap SE. Averaging per-example clipped scores (what a generic aggregator does) gives a different, higher number. Both are now reported: `official.score` and `overall.score`. This required a new framework seam, `BenchmarkPlugin.aggregator_factory`.

Other deviations, all deliberate:
- Judge retries are **capped** (upstream loops forever on unparseable JSON); after the cap the item counts as not met and `judge_errors` is recorded.
- Judge model defaults to Claude; published numbers used gpt-4.1. Swap `grader.model` to cross-check.

Open: the blob URLs are from the current `main` of simple-evals but were not fetched (too large for the build sandbox). If one 404s the loader raises with the fallbacks named (`openai/simple-evals`, `m42-health/healthbench`).

### 2.3 MedAgentBench — **DONE (code); Docker go/no-go outstanding**

**[REVISED — three assumptions in the original plan were wrong.]** Verified against the upstream repo (`src/server/tasks/medagentbench/`, retrieved 2026-08-09):

1. **The protocol is plain text, not tool-use.** The agent must emit literal `GET url?...`,
   `POST url\n{json}`, or `FINISH([...])`; anything else ends the episode as an invalid action.
   The function list is injected into the prompt as raw JSON. `MedAgentTextExecutor` reproduces
   this verbatim (default). `interaction_mode: tools` offers Claude tool-use via `tools.py` as a
   clearly-labelled non-official alternative.
2. **POSTs are never executed.** Upstream replies with a canned "POST request accepted and
   executed successfully" and never sends the payload; only GETs reach the server. So the plan's
   per-task reset, DB snapshot/restore and end-state diff are all unnecessary — the server is
   read-only during a rollout. `reset()` clears recorders, `get_state()` returns the recorded POST
   payloads, and write tasks are graded from the transcript.
3. **The official grader is not in the repo.** `eval.py` imports `refsol.py`, which upstream
   distributes only via a manual Stanford Box link, then dispatches by task-id prefix
   (`refsol.task1(case_data, results, fhir_api_base)`). It cannot be vendored, and
   reimplementing 300 task-specific checks would not produce MedAgentBench's numbers. Hence two
   backends: `refsol` (official — imports the downloaded file; `_ResultShim` mimics AgentBench's
   `TaskOutput`) and `builtin` (unofficial fallback, tagged in every result and in the report).

Still the go/no-go: Docker must work and the Jan-2025 FHIR image must still run.
`scripts/setup_medagentbench.sh` checks all of it, including whether refsol.py is present.

---

## 3. Aggregation & reporting — **DONE**

`MetricAggregator` produces overall mean, **standard error and 95% CI [ADDED]**, pass rate, per-stratum breakdowns driven by `plugin.strata_keys` (MedCalc: category / calculator name / answer type), token usage, error and unparsed-answer counts, and `overall_excluding_flagged`. `MetricAggregator.combine` emits the cross-benchmark `all_summary.json` matrix.

`Reporter` is one Jinja template driven by `raw_results.jsonl` with the three per-benchmark renderers as designed, plus **[ADDED]** a "models disagree" filter (fastest way to spot grader bugs when comparing two models), a config snapshot in the footer, and audit notes rendered inline per example. Single static file, no server.

---

## 4. Phased task checklist

### Phase 0 — Scaffolding — **COMPLETE**
- [x] Repo skeleton; `pyproject.toml` (anthropic, pydantic, pyyaml, jinja2, pandas, requests, tenacity, tqdm; docker under an `agent` extra).
- [x] Core dataclasses/ABCs.
- [x] `ClaudeModel` — Anthropic SDK, tenacity backoff, tool-use passthrough, extended-thinking support, thread-safe usage tracking.
- [x] Config loader + `runner.py` CLI (`--limit`, `--dry-run`, `--report-only`, `--no-cache`, `--list`).
- [x] Response caching keyed on `(benchmark, example_id, model, prompt_hash)`; errors never cached.

### Phase 1 — MedCalc-Bench — **CODE COMPLETE, UNRUN**
- [x] `download_medcalcbench.sh` — downloads + prints a schema/type sanity report.
- [x] `MedCalcBenchLoader` — 3 sources, csv/json/jsonl tolerant, column aliases, category subset, stratified sampling, row-count guard.
- [x] Prompt templates + `SingleTurnExecutor` wiring.
- [x] `MedCalcBenchGrader` + two-tier audit flags.
- [x] 41 tests passing offline, incl. a fixture end-to-end run that renders a real report.
- [ ] **Smoke test on ~20 examples against real data.**
- [ ] **Full run on one model.**

### Phase 2 — HealthBench — **CODE COMPLETE, UNRUN** (see §2.2)
- [x] `HealthBenchLoader` (base/hard/consensus, direct JSONL download, stratified sampling by theme).
- [x] Verbatim grader template + `calculate_score` port; a test guards against paraphrasing.
- [x] `HealthBenchGrader` — concurrent rubric-item judging, capped retries, per-tag scores.
- [x] `HealthBenchAggregator` — official clipped mean + bootstrap SE, axis/theme breakdowns.
- [ ] Hand-check 2-3 judge outputs, then sampled base + full hard/consensus runs.

### Phase 3 — MedAgentBench — **CODE COMPLETE, UNRUN** (see §2.3)
- [x] `setup_medagentbench.sh` (repo, Docker, data, schema report, refsol.py check).
- [x] `MedAgentBenchLoader`, `tools.py` (9 operations + finish), `FhirEnvironment` + offline variant.
- [x] `MedAgentTextExecutor` (official protocol) and tool-use mode via `AgentLoopExecutor`.
- [x] `MedAgentBenchGrader` with refsol/builtin backends.
- [ ] Docker go/no-go, download refsol.py, 10-task smoke, full 300.

### Phase 4 — Cross-benchmark polish — **partially pre-built**
- [x] `MetricAggregator` breakdowns, generic over `strata_keys`.
- [x] Unified `Reporter` + per-benchmark renderers.
- [x] `all_summary.json` combiner.
- [x] README "how to add a new benchmark".

### Phase 5 — Model sweep + final report — **NOT STARTED**
- [ ] Re-run all 3 across Claude model sizes via `models_under_test`; final side-by-side report + written summary with caveats.

---

## 5. Verification checklist — updated

| item | status |
|---|---|
| Anthropic API key for model-under-test and grader | **open** — not available in the build environment |
| MedCalc-Bench source, licensing, gating | **resolved** — v1.0 is gated; default switched to Verified (ungated, 1,100 rows) |
| MedCalc-Bench schema and column names | **resolved** — confirmed via the HF dataset API; loader aliases match all 14 columns |
| MedCalc-Bench tolerance thresholds | **resolved** — ±5% via the dataset's own Lower/Upper Limit columns for equation-based, exact match for rule-based; confirmed by the audit paper |
| The ~20 flagged calculators | **resolved** — paper read; 2 ground-truth-affected, 17 informational; encoded in `calculator_flags.json` |
| `pip install` / real-dependency execution | **open** — no PyPI in the build environment; `runner.py`, `config.py`, `claude.py` compile but have never executed against real pydantic/anthropic/tenacity |
| `infer_answer_type` correctness across all 55 calculators | **open** — the download script prints the type distribution; check it before the full run |
| Numeric rows shipping without bounds (stricter exact-match path) | **open** — counted by the download script |
| HealthBench blob URLs live | **open** |
| Docker available; MedAgentBench FHIR image builds | **open** |

## 6. Known gaps in this plan's original assumptions

1. **"~1,047 instances" / ncbi-nlp repo** — superseded; see §2.1.
2. **"~20 calculator bugs, patch or flag them"** — too coarse. Only 2 are established as affecting labels; flagging all 20 would have overstated the corrected score. Now two-tiered.
3. **No mention of `Output Type`** — the column exists and matters for grading.
4. **Cross-benchmark rollup** — scores are normalized 0-1 so the arithmetic is valid, but a 0.7 on MedCalc and a 0.7 on HealthBench are not the same claim. The report keeps them in separate columns deliberately; don't average across benchmarks in the final write-up.
