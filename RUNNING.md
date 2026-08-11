# Running the evals

## Cost control (read this first if you're on a budget)

Three things protect the budget, all on by default:

```bash
# 1. See the bill before you pay it — no API calls made
python -m evalkit.runner --config configs/healthbench.yaml --estimate

# 2. Hard cap any run. The run stops mid-flight, writes partial results, and reports spend.
python -m evalkit.runner --config configs/medcalcbench.yaml --max-spend 5

# 3. Re-runs are free: responses are cached on disk by (benchmark, example, model, prompt)
python -m evalkit.runner --config configs/medcalcbench.yaml --report-only --run-dir results/...
```

Every run prints an estimate before starting and a spend breakdown at the end; `spend`
also lands in `summary.json` and on the report header card.

**Where the money actually goes**, and what's been done about it:

| | calls | the problem | fix |
|---|---|---|---|
| MedCalc-Bench | 1,100 | nothing repeats between examples | nothing to cache; use `sample_size` |
| HealthBench | 1 per example + **1 per rubric item** (~10x) | the grader template + full conversation was resent on every rubric item | prompt caching on the shared prefix, cache warmed by grading the first item alone before fanning out |
| MedAgentBench | up to 8 steps × 300 tasks | the ~12 KB FHIR function list was resent on **every step of every task** | prompt caching on the function block — one cache entry serves all 300 tasks |

Cache reads cost 10% of normal input tokens and writes cost 125%, so anything reused even
once is already cheaper. The split is byte-identical to the original prompt — tests assert
that — so caching changes the bill, never the scores.

**Further levers, in order of size:**

1. **Batch API — 50% off input *and* output.** Evals are the ideal batch workload (nobody
   is waiting on the response). Not implemented: it needs a submit/poll/collect path in the
   runner, and it can't work for MedAgentBench's sequential agent loop. Worth building if
   you plan repeated full runs — say the word.
2. **Cheaper judge.** HealthBench's judge cost scales with rubric items, not examples.
   Haiku 4.5 is ~1/3 of Sonnet 4.5. Check judge agreement on ~20 examples before trusting
   it across a full run.
3. **Model choice.** Sonnet 5 is on introductory pricing ($2/$10 per MTok) through
   2026-08-31 — currently cheaper *and* newer than Sonnet 4.5 ($3/$15).
4. **`sample_size`.** Stratified sampling keeps every category represented. A 300-example
   stratified sample answers most questions a 5,000-example run would.

Prices live in `evalkit/core/pricing.py` (checked against the pricing docs on 2026-08-10)
and can be overridden per-model in any config under `pricing:`.

### Planning a multi-model sweep against a fixed budget

```bash
python scripts/plan_budget.py --budget 200
```

Prints per-benchmark, per-model costs and the largest HealthBench sample that fits, with
every assumption listed. MedCalc's prompt size is measured from the real data; the
output-token counts are assumptions, and output costs 5x input — after a smoke run,
replace them in the script with what `summary.json → spend` actually reports.

`configs/sweep/*.yaml` are ready-made three-model sweeps (Haiku 4.5 / Sonnet 4.5 / Opus 5)
sized for a $200 budget: MedCalc full (1,100, ~$31), MedAgentBench full (300, ~$24), and
HealthBench **Hard** full (1,000, ~$93) — ~$148 total. Consensus is excluded on purpose:
top models score ~0.955 on it, so it costs money to learn nothing. Each config carries a
`max_spend_usd` cap above its estimate.


Every command runs from the repo root. Nothing here needs my involvement — the data
downloads happen on your machine and the API calls use your key.

---

## MedCalc-Bench — exact steps

### 0. One-time setup (~2 minutes)

```bash
cd healthcare-evals
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

Requires Python 3.10+. No Docker, no other services.

### 1. Check the code is sound — before spending anything

```bash
pytest
```

Expect **121 passed, 4 skipped**. No network or API key needed. If this fails, stop here and send me
the output — it means something about your environment differs from mine.

### 2. Set your API key

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

(Or put it in the config under a different env var name via `api_key_env`.)

### 3. Download the data + read the sanity report

```bash
./scripts/download_medcalcbench.sh data verified
```

This pulls a ~30 MB ungated CSV from HuggingFace — no token, no approval. It then prints
a report you should actually read:

- `1100 examples (expected 1100)` — if the count differs, the release changed.
- `categories:` — should show ~7 categories.
- `Output Type col:` vs `inferred types:` — the second is what the grader will use. If a
  category looks obviously misclassified (e.g. dates counted as categorical), fix
  `infer_answer_type` in `evalkit/benchmarks/medcalcbench/loader.py` before continuing.
- `numeric rows without bounds` — these are graded by exact match rather than the ±5%
  band. A large number here is worth a look.
- `audit: N rows on ground-truth-affected calculators` — Charlson and APACHE-II rows,
  excluded from `overall_excluding_flagged`.

### 4. Dry run — full pipeline, zero API calls

```bash
python -m evalkit.runner --config configs/medcalcbench.yaml --limit 20 --dry-run
```

Exercises loader → prompt → grader → aggregator → HTML with a stub model. Everything
structurally wrong surfaces here for free. Open the `report.html` it names and confirm the
patient notes, questions and ground truths look right.

### 5. Real smoke test — 20 examples, a few cents

```bash
python -m evalkit.runner --config configs/medcalcbench.smoke.yaml
```

This config carries `max_spend_usd: 1.0`, so it cannot run away from you.

Then open the printed `results/medcalcbench/<timestamp>/report.html` and hand-check 3-4
gradings before scaling up. Look specifically at:

- a **weeks/days** row (gestational age) — confirm the parse worked,
- a **no-bounds numeric** row — exact match is strict, make sure that's fair,
- any row where the score is 0 but the model's answer looks right — that's a grader bug,
  not a model failure.

### 6. Full run

```bash
python -m evalkit.runner --config configs/medcalcbench.yaml
```

1,100 examples, one model, `concurrency: 8`. Roughly 15-30 minutes and a few dollars on
Sonnet, depending on rate limits. Responses are cached in `data/response_cache.sqlite`, so
re-running after a grader change costs nothing:

```bash
python -m evalkit.runner --config configs/medcalcbench.yaml --report-only \
    --run-dir results/medcalcbench/<timestamp>
```

### 7. Compare models

Uncomment the second entry under `models_under_test` in `configs/medcalcbench.yaml` and
re-run. The report gets a column pair per model plus a **"models disagree"** filter — the
fastest way to spot grader bugs.

### What you get

```
results/medcalcbench/<timestamp>/
├── <model>/raw_results.jsonl    one row per example: input, transcript, grade, details
├── <model>/summary.json         overall + per-category/calculator/answer-type metrics
├── all_summary.json             cross-model matrix
└── report.html                  sortable, filterable, single file
```

Headline numbers live in `summary.json → overall.score` and
`overall_excluding_flagged.score`. Quote both.

---

## HealthBench

### 0. Get the data and read the sanity report (no API calls)

```bash
python3 scripts/download_healthbench.py                    # all three subsets, ~100 MB
python3 scripts/download_healthbench.py --subset hard       # just the one you need
```

Stdlib only, so it works before `pip install -e .`. It **asserts the published row
counts** (base 5,000 / hard 1,000 / consensus 3,671) and fails loudly on a mismatch — a
truncated download otherwise loads cleanly and produces a wrong number that looks right.
The loader now asserts the same counts, so the runner is guarded too.

Read the report it prints. `negative-point items` is the share of rubric items where a
failed judge call *rewards* the model; `ideal completions` is how many rows ship a
physician-written reference response, which any grader-quality experiment needs as its
control.

### 1. See the report layout for free

```bash
python3 scripts/preview_healthbench_report.py
open results/healthbench/_preview_fixture_run/report.html
```

Stub model, stub judge, no network. The scores are meaningless; the layout is the real
one — per-example conversation, full model response, every rubric item with the judge's
verdict and explanation, and the aggregate header.

### 2. Baseline smoke run — 30 conversations, roughly $1

```bash
python -m evalkit.runner --config configs/healthbench.smoke.yaml --estimate   # free
python -m evalkit.runner --config configs/healthbench.smoke.yaml --limit 3 --dry-run
python -m evalkit.runner --config configs/healthbench.smoke.yaml
```

`configs/healthbench.smoke.yaml` is HealthBench **Hard**, 30 conversations stratified
across themes, Haiku 4.5 as both model under test and judge, capped at `max_spend_usd:
2.0`. Run `--estimate` first: it reads the real rubric-item counts, so it is much better
than any guess. If it comes back above ~$1.80, add `--limit 20`.

### 3. Full runs

```bash
python -m evalkit.runner --config configs/healthbench.yaml               # hard + consensus in full
```

**Cost warning.** Every rubric item is a separate judge call — a conversation carries
roughly 10, and the base subset has 5,000 conversations, so a full base run is ~50,000
judge calls on top of 5,000 model calls. The shipped config runs **hard + consensus** only;
add `base` with a `sample_size` (stratified across themes) rather than in full.

Before trusting aggregates, open the report and read 2-3 judge explanations against their
rubric items. The judge defaults to Claude while published numbers used GPT-4.1, so treat
absolute comparisons to the leaderboard with care — `summary.json → official.score` is the
published formula, `overall.score` is the framework's per-example-clipped variant.

---

## MedAgentBench

Needs Docker and one manual download.

```bash
./scripts/setup_medagentbench.sh data
```

This clones the repo, starts the FHIR container on port 8080, downloads the task and
function files, and prints the task schema. It will also tell you if **`refsol.py` is
missing** — that file contains the official grading logic and upstream distributes it only
via a Box link in their README. Save it to
`data/MedAgentBench/src/server/tasks/medagentbench/refsol.py`.

Without it, set `grader_options.backend: builtin` for unofficial smoke-test scoring only;
every affected row is tagged UNOFFICIAL in the report.

```bash
python -m evalkit.runner --config configs/medagentbench.yaml --limit 10 --dry-run
python -m evalkit.runner --config configs/medagentbench.yaml --limit 10
python -m evalkit.runner --config configs/medagentbench.yaml               # all 300
```

Runs serially (the environment is stateful). POSTs are recorded rather than sent, matching
upstream, so the FHIR data stays clean and no per-task reset is needed.

---

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `no API key: set $ANTHROPIC_API_KEY` | key not exported in this shell |
| every example scores 0 | check `extracted_answer` in the report — usually a prompt/extraction mismatch, not the model |
| `expected 1100 rows, got N` | the dataset release changed; check the source URL in `loader.py::SOURCES` |
| HealthBench download 404s | blob URLs rotate; check openai/simple-evals for the current path, or use `loader_options.data_file` |
| `FHIR server not reachable` | `docker ps`, then `docker start medagentbench`; verify http://localhost:8080/ |
| rate-limit errors | lower `concurrency` (and `grader.max_workers` for HealthBench) |
| want to re-render a report | `--report-only --run-dir <path>` — free, uses cached results |
