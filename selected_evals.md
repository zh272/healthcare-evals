# Selected Evals: MedAgentBench, MedCalc-Bench, HealthBench

Scope reminder: benchmarks selected to fit a 2-day, no-manual-approval, full-Python-pipeline build (see prior filtering pass). This doc covers what each eval is, why it beat the alternatives, and what it actually measures. Facts below were verified against the upstream repos, the HuggingFace dataset API, and current leaderboards on 2026-08-10.

## At a glance

The three that survived the filter. **Access** and **implementation** are the two columns that did the actual cutting — see the axes table at the bottom for why, and the rejected list for what they cut.

| | **MedAgentBench** | **MedCalc-Bench** | **HealthBench** |
|---|---|---|---|
| **Year** | 2025 (arXiv Jan, NEJM AI Aug) | 2024 (NeurIPS D&B) | 2025 (OpenAI) |
| **Examples** | 300 tasks over 100 synthetic patients | 1,100 (Verified release); 1,047 (original, now gated) | 5,000 base · **1,000 Hard** · 3,671 Consensus |
| **Input → output** | NL task instruction + live FHIR server → fixed text protocol: `GET url?…` / `POST url` + JSON / `FINISH([…])` | Patient note (~850 tokens) + calculator question → a number, date, or category | Multi-turn conversation ending on a user turn → free-text reply |
| **Grader** | Deterministic; read tasks checked against `FINISH(...)`, write tasks against POST payloads | Deterministic; ±5% band for equation calculators, exact match for rule-based | LLM judge, **one call per rubric item** (~10 per conversation), met / not-met |
| **Access difficulty** | **High** — data ungated, but the official grader `refsol.py` is a manual Box download | **Low** — Verified release ungated; avoid v1.0, which is gated on HuggingFace | **None** — public blob storage, no signup |
| **Implementation difficulty** | **High** — Docker FHIR server + manual grader + idiosyncratic protocol | **Low** — deterministic scoring, no judge, no environment | **Medium** — trivial to run, but per-rubric-item judging is ~10x the cost per example of the other two |
| **SoTA (as of 2026-08-10)** | 69.7% under the official harness; 91–98% with the MedAgentBench v2 agent design | ~35% direct prompting; 74% best RL-trained | **Hard ~0.43** · base ~0.60 · Consensus ~0.955 (saturated) |
| **Selected?** | **Picked in P1, never run** — blocked on Docker plus the manual grader download | **Yes, run** — session 1, $0.50 | **Yes — carried through P2–P5.** Hard only |

**What the table is deciding.** MedCalc-Bench is cheap and deterministic but the 2026 audit shows its score is mostly formula recall, so it is a weak instrument for the capability in question. MedAgentBench measures the most interesting thing and was the most blocked. HealthBench Hard is the only one of the three that is unsaturated, ungated, cheap to start, and measuring open-ended clinical judgement — which is why everything downstream of P1 is about it.

---

## 1. MedAgentBench

**(a) What it is.** MedAgentBench is a virtual-EHR agent benchmark built by a Stanford team (Jiang, Black, Geng, Park, Zou, Ng, Chen; arXiv Jan 2025, published in NEJM AI Aug 2025). It tests whether an LLM agent can autonomously complete the kind of tasks a clinician or clinical staffer does inside an EHR — retrieving labs/vitals/demographics, documenting new measurements, placing orders, submitting referrals, managing medications, aggregating data across a chart — by calling a FHIR-compliant API rather than answering a question. It ships 300 physician-authored tasks across 10 task categories, run against 100 synthetic-but-realistic patient profiles (derived from Stanford's STARR repository, de-identified, no DUA) containing 700,000+ underlying data elements. Input is a natural-language task instruction plus a Docker-hosted FHIR server; the agent replies in a fixed text protocol — literal `GET url?...`, `POST url` + JSON body, or `FINISH([answers])` — and anything else ends the episode as an invalid action. Grading is deterministic and per-task-category: read tasks are checked against the values returned in `FINISH(...)`, write tasks against the POST payloads the agent emitted. Note that POSTs are never actually executed against the server — the harness returns a canned success string — so the server is read-only during a run and there is no end-state to diff.

**(b) Why picked over alternatives.** The FHIR-agent cluster had three candidates: MedAgentBench, FHIR-AgentBench, and EHRSQL. FHIR-AgentBench is arguably more realistic in its FHIR resource modeling (2,931 questions vs. MedAgentBench's 300 tasks), and EHRSQL tests a related but distinct skill (NL→SQL over a clinical DB). Both, however, are built on MIMIC-derived data gated behind a PhysioNet Data Use Agreement — approval alone can take days to weeks and was disqualifying under the 2-day constraint. MedAgentBench is the only benchmark in this cluster with zero data-access gating, a working Docker-based FHIR server, and deterministic grading (avoiding LLM-judge cost and variance). One caveat found late: the official grading script (`refsol.py`) is not in the repo and must be downloaded by hand from a Stanford Box link — so the *data* is ungated but the *grader* is not.

**(c) What it's actually a good measurement of.** MedAgentBench measures whether a model can turn a clinical instruction into the right sequence of API calls against a live records system — but under the official harness it measures compliance with an idiosyncratic text protocol just as much as agentic competence, so the invalid-action rate belongs next to the success rate in any honest report.

---

## 2. MedCalc-Bench

**(a) What it is.** MedCalc-Bench was built by Khandekar et al. (NCBI/NIH-affiliated team), published at NeurIPS 2024 (Datasets & Benchmarks track). It tests whether an LLM can act as a clinical calculator: given a real or realistic patient note, identify which of 55 calculators listed as "popular" on MDCalc.com applies (19 rule-based, e.g. HAS-BLED, HEART; 36 equation-based, e.g. CKD-EPI, Framingham, estimated due date), extract the relevant parameters from the note, and compute the correct value. The maintained release is **MedCalc-Bench Verified** (1,100 test rows, 20 per calculator, ungated); the original NeurIPS split (1,047 rows) is now gated behind manual approval on HuggingFace and should be avoided on that basis alone. Input is a patient note (averaging ~850 tokens) plus a calculator-specific free-response question; output is a numeric, date, or categorical answer. Grading is deterministic: a ±5% tolerance band shipped per row for equation-based answers, exact match for rule-based ones.

**(b) Why picked over alternatives.** The only other candidate in this cluster, MedCalc-Eval, expands coverage to 709 calculators and fixes some label-noise issues, but its public data-release status wasn't confirmed at the time of review — a real risk under a hard deadline. MedCalc-Bench is the original, fully public, well-tooled version. A 2026 audit (arXiv 2603.02222) found 20+ formula and runtime bugs in its reference calculator implementations, but only two of those are confirmed to corrupt shipped ground-truth labels — Charlson Comorbidity Index and APACHE-II, affecting 40 of 1,100 rows — so the benchmark remains usable with those rows flagged and reported separately.

**(c) What it's actually a good measurement of.** MedCalc-Bench nominally measures parameter extraction from noisy clinical text plus quantitative rule application, but the audit's decomposition shows the score is dominated by formula memorisation (~30 points) and decimal arithmetic (~5–13 points) with only ~3–5 points attributable to extraction — so it is a better test of closed-book recall than of the clinical reasoning a real deployment would exercise.

---

## 3. HealthBench (base + Hard + Consensus)

**(a) What it is.** HealthBench was built by OpenAI (Arora et al., 2025). It's a multi-turn healthcare conversation benchmark that grades open-ended model responses against physician-authored, conversation-specific rubrics rather than multiple-choice answers. The base set contains 5,000 multi-turn conversations with 48,562 unique rubric criteria written by 262 physicians across specialties; "Hard" isolates the ~1,000 most difficult conversations; "Consensus" narrows to 34 critical dimensions that reached explicit physician consensus. Input is a conversation transcript ending on a user turn; output is the model's free-text response to that turn. Grading is by LLM judge, one call per rubric item — roughly 10 per conversation — each returning met/not-met; a conversation scores `sum(points of met criteria) / sum(all positive points)`, and because criteria can carry negative points a single conversation can score below zero. The published headline metric clips the *mean* of those raw scores to [0,1], not each example. Data and grading code are fully open (`openai/simple-evals`, data on public blob storage, no signup).

**(b) Why picked over alternatives.** The multi-turn dialogue cluster also included AgentClinic and MedDialogRubrics. AgentClinic tests something HealthBench structurally can't — adaptive, live history-taking against a simulated patient — but requires standing up two interacting LLM agents and its repo maturity wasn't verifiable, adding engineering and reliability risk. MedDialogRubrics is newer (2026) with unconfirmed data-release status. HealthBench's data sits on open blob storage with zero signup and ships a working, documented grading script. Within HealthBench, only **Hard** is worth running now: top models score ~0.43 on it, versus ~0.955 on Consensus (saturated) and ~0.60 on base, and the per-rubric-item judging makes it roughly ten times more expensive per example than the other two benchmarks — so the subset choice is a budget decision as much as a scientific one.

**(c) What it's actually a good measurement of.** HealthBench measures whether a model's response to a real clinical conversation would satisfy what a panel of physicians considers necessary, accurate and safe to say next — open-ended response quality against expert-defined clinical standards, not conversational adaptivity or history-taking skill.

---

## Axes used to compare the evals

| Axis | What it captures | Why it mattered here |
|---|---|---|
| **Task type** | Static QA/MCQ vs. tool-use/agentic execution vs. long-form generation (notes/summaries) vs. open-ended dialogue response vs. computational/rule-based reasoning vs. long-horizon multi-app workflow. | The domain framing explicitly rules out static QA/MCQ (USMLE-style); this axis was used to map candidates onto the workflow clusters actually in scope (FHIR-agent, clinical calc, consultative dialogue, MIMIC-derived NLP, admin/claims, oncology tail). |
| **Source data** | Fully public/synthetic (no gate) vs. public wiki/live web vs. credentialed (PhysioNet-style DUA) vs. private/institutional. | The single most decisive axis for the 2-day cut — anything gated behind manual approval was ruled out regardless of scientific quality. It also applies *within* a benchmark: MedCalc-Bench v1.0 is gated on HuggingFace while the Verified release is not, and MedAgentBench's data is open while its official grader is a manual download. |
| **Graders** | Deterministic (exact-match, state/payload match, tolerance band) vs. LLM-judge/jury vs. human/clinician-only vs. hybrid. | Deterministic grading is cheaper and more reproducible to implement fast; LLM-judge grading adds API cost, variance, and judge-prompt fidelity work. The cost gap is roughly 10x per example here, because HealthBench bills per rubric item rather than per conversation. |
| **Difficulty / saturation** | Is top-model performance already near-ceiling, or clearly unsaturated? | Preferred unsaturated benchmarks. Re-checked 2026-08-10: HealthBench Consensus has since saturated (~0.955 top score) and was dropped; HealthBench Hard (~0.43) and MedCalc-Bench closed-book (~35% direct prompting, 74% best RL) still have clear headroom; MedAgentBench sits at 69.7% under its official harness but 91–98% with the improved agent design published in MedAgentBench v2. |
| **Construct validity** | Does the score move for the reason the benchmark claims to measure? | Added after the MedCalc audit: a benchmark can be unsaturated *and* mostly measuring something else. Supplying the formula in-prompt lifts a mid-range model from 52% to 81.5% on MedCalc, and better agent scaffolding lifts MedAgentBench by 20+ points — so both scores are partly about protocol and recall rather than clinical capability. |
| **Recency** | Publication date, and whether the benchmark was built against current-generation model behavior and tooling assumptions. | Older benchmarks risk being both saturated and built around now-outdated agent/tool-use conventions; all three selections are 2024–2025, though MedAgentBench's fixed text protocol already looks dated next to native tool use. |
| **Access/approval friction** | Any manual review, credentialing, or third-party gatekeeping between "I want the data" and "I have the data". | Applied as a hard filter, not a scoring factor — this axis alone eliminated most of the otherwise strong candidates. |

---

## Evals considered and rejected

| Eval | Cluster | Size (as documented) | Access | Impl. | Cut on |
|---|---|---|---|---|---|
| FHIR-AgentBench | FHIR agent | 2,931 questions | **Blocked** — PhysioNet DUA + CITI | — | Access |
| EHRSQL / EHRSQL-2024 | NL→SQL over clinical DB | — | **Blocked** — PhysioNet DUA | — | Access |
| MIMIC-IV-ICD + MDACE | ICD-10 coding | — | **Blocked** — PhysioNet DUA | — | Access |
| DischargeMe | Discharge summary generation | — | **Blocked** — PhysioNet DUA | — | Access |
| MedHELM (full suite) | Meta-suite | 35–37 sub-benchmarks | **Blocked** — 14 private, 7 gated | High | Access |
| HealthAdminBench | Admin computer-use | 1,698 subtask checks, 4 GUI apps | None (synthetic) | **High** — browser automation | Engineering |
| CHI-Bench (χ-Bench) | Multi-app ops workflow | 20+ apps, 87–200+ MCP tools, 1,279-doc handbook | None | **High** | Engineering |
| AgentClinic | Adaptive history-taking | — | None | **High** — two interacting agents, repo maturity unverified | Engineering |
| MedBrowseComp | Web-search agent | — | Medium — HemOnc.org bulk terms | Medium — live browsing dependency | External dependency |
| MedCalc-Eval | Clinical calculators | 709 calculators | **Unconfirmed** release status | Low | Risk |
| MedDialogRubrics | Rubric-graded dialogue | — | **Unconfirmed** release status (2026) | — | Risk |
| MTBBench | Oncology tumour board | — | **Unconfirmed** access terms | — | Risk |
| MedQA / MedMCQA / PubMedQA | Exam-style MCQ | — | None | Low | **Out of scope by design** |

Blank cells are not missing homework: these evals were cut on access or engineering grounds *before* a full workup, so quoting a size or a SoTA number for them would be quoting something I never verified. The one-liners below give the reasoning in full.

- **FHIR-AgentBench** — MIMIC-IV-on-FHIR data requires a PhysioNet DUA + CITI training; approval timeline incompatible with a 2-day window.
- **EHRSQL / EHRSQL-2024** — built on MIMIC-III/eICU or MIMIC-IV; same PhysioNet DUA gating.
- **MIMIC-IV-ICD + MDACE** (ICD-10 coding) — MIMIC-III/IV gated via PhysioNet DUA.
- **"Discharge Me!" / DischargeMe** (discharge summary generation) — built on MIMIC-IV-Note, gated via PhysioNet DUA.
- **HealthAdminBench** — no DUA (fully synthetic), but a heavy computer-use environment (4 GUI apps, browser automation, 1,698 subtask checks) — too much engineering risk for the window. Deferred, not disqualified on principle.
- **CHI-Bench (χ-Bench)** — no DUA, but 20+ simulated apps, 87–200+ MCP tools, and a 1,279-document ops handbook is too large an environment to stand up reliably. Deferred, not disqualified on principle.
- **MedBrowseComp** — no DUA, but depends on a live web-browsing/search tool plus HemOnc.org's terms for bulk access — an external dependency outside our control.
- **AgentClinic** — genuinely adds value over HealthBench (adaptive history-taking vs. static-context grading), but requires two interacting LLM agents and its repo maturity was unverifiable.
- **MedDialogRubrics** — too new (2026), public data-release status unconfirmed at time of review.
- **MedCalc-Eval** — expands and fixes MedCalc-Bench, but public data-release status was not confirmed; worth re-checking, since MedCalc-Bench Verified now covers part of what motivated it.
- **MTBBench** (oncology tumor board) — multimodal oncology data with unconfirmed access terms; real chance of hitting a gate mid-build.
- **MedHELM (full suite)** — framework is public, but 14 of 35–37 sub-benchmarks are private (Stanford Health Care-only) and 7 more are gated; running it meaningfully requires a multi-day setup for a fragmented, partly-inaccessible result.
- **MedQA / MedMCQA / PubMedQA / USMLE-style benchmarks** — excluded by design per the original domain framing: exam-style trivia QA doesn't reflect the admin/workflow capability being measured here.
