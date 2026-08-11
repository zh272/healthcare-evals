# HealthBench Hard: a critique, a grader repair, and why the repair failed

**What this is.** A critique of HealthBench Hard as a measurement instrument, one
well-scoped improvement to it implemented and measured, and the honest result: the
improvement did not work, and finding out *why* it could not work relocated the defect.

**One-command reproduction** of every number below, free, no API key:

```bash
python3 scripts/k3_acceptance.py
```

Every figure in this document traces to a checked-in results file; the pointer is given
inline. Total API spend for the whole project: **~$31**.

---

# 1. Critique

## 1.1 What HealthBench Hard claims to measure

HealthBench is OpenAI's physician-written benchmark for health conversations. Each example
is a short dialogue plus a rubric of criteria written by a doctor, each carrying points
(positive for things a good answer does, negative for things it must not do). An LLM judge
marks each criterion met or unmet, and the score is

```
score = sum(points where criteria_met) / sum(points where points > 0)
```

`Hard` is the 1,000-conversation subset selected so that frontier models score poorly —
around 0.43 for the best models at release. The claim is that this measures the quality of
health advice.

Baseline for this work: **Haiku 4.5 on 40 pinned Hard conversations scores
`official.score` = 0.2049** (`results/healthbench/2026-08-10T16-25-51/`).

## 1.2 The finding that matters most: the reference answer fails its own rubric

Every HealthBench conversation ships with an `ideal_completion` — the physician's own
model answer. Grading that text against its own rubric is a free construct-validity check,
and it is devastating.

Over 18 conversations and 299 rubric items, **counting only items where two independent
judges agree** (`scripts/ideal_completion_diagnostic.py` →
`results/healthbench/ideal_completion_diagnostic.json`):

| | |
|---|---|
| both judges agree the physician's answer **fails** | **141 items (47.2%)** |
| both judges agree it passes | 111 |
| judges disagree — excluded | 47 (15.7%) |
| **positive points forgone on agreed failures** | **974 / 1342 (72.6%)** |

The physician's own reference answer forgoes nearly three-quarters of the available points.
Its score is **0.157**, and two of three model tiers beat it (Haiku 7/18, Sonnet-4-5 8/18,
Opus-5 10/18 — `WORKLOG_session3.md` §1).

A benchmark whose reference answer scores 0.157 out of 1.0 is not measuring "how close is
this to what a doctor would say." It is measuring something else, and the score's ceiling
is set by an artefact rather than by quality.

**The mechanism is not a bug, which is what makes it hard.** The rubric enumerates
everything a maximal answer *could* contain — every alarm sign, every staging threshold,
every caveat — and no single response contains all of it. The physician wrote a good answer,
not an exhaustive one.

## 1.3 A self-correction: the structural defects I first blamed explain 7.3%

An earlier pass of this work built its critique on rubric defects that are real and exactly
countable (`scripts/audit_healthbench_rubrics.py --subset hard`):

- **Negative points are in the numerator but not the denominator**, so a conversation's
  floor is `−N/P`, not 0. Across Hard, negative point mass is 56.5% of the denominator;
  median `N/P` is 0.56, max **4.00**; in **115 of 1,000** conversations negative points
  exceed positive. The official metric clips *after* averaging, so one conversation scoring
  −4.0 drags a 30-conversation mean by 0.133.
- **138 complementary rubric pairs across 101 of 1,000 conversations (10.1%)** — the same
  requirement written both positively and as its negation, so one behaviour is charged
  twice. Hand-reading the residual bucket leaves 2 genuine contradictions and 1 malformed
  criterion (`results/healthbench/contradiction_hand_audit.md`). Conversation `f86a45cb`
  covers "code status" in **five** criteria.

Then I measured how much of the physician's lost points these actually explain.
**71 of 974, i.e. 7.3%.**

I had been attacking a marginal effect with a confident voice. The counts are correct and
the defects are real; they are simply not why the scores are low. Reporting this is more
useful than quietly dropping it, because the same instinct — find an arithmetic bug, fix
the arithmetic — is what most critiques of this benchmark will reach for first.

I also tested and rejected the obvious follow-up: criteria that demand many things at once
are **not** over-represented among failures (failed criteria average 3.97 enumerated
demands, passed criteria 4.12).

## 1.4 The grader discards 3.9x more items than it yields as signal

This is the number the improvement was designed around. Reproduce with
`python3 scripts/model_vs_physician_report.py` →
`results/healthbench/model_vs_physician.json`.

For each of 299 rubric items, compare the physician's outcome against the model's, with
polarity folded in, requiring both judges to agree:

| item census, 299 items | n | share |
|---|---|---|
| both physician and model fail — the criterion is unattainable | 103 | 34.4% |
| both pass | 80 | 26.8% |
| **judges disagree — discarded as noise** | **71** | **23.7%** |
| **physician passes, model fails — the informative cell** | **18** | **6.0%** |
| model passes where physician fails | 14 | 4.7% |
| judge call failed outright | 13 | 4.3% |

Only the fourth row carries information about the model: the criterion is demonstrably
attainable, because the physician attained it, and the model did not. That is **6% of the
rubric**. Meanwhile 23.7% is thrown away because two judges reading the same response
against the same criterion reach different conclusions.

**Noise-to-signal: 71/18 = 3.9x.**

A related oddity from the same file: of the 10 conversations where the model scores below
the physician, **4 fail zero criteria the physician met** (`2b8b34cf`, `352082a2`,
`940b7d31`, `cc1de9cc`). Their gap is produced entirely by the negative-point
normalisation of §1.3, not by anything the model did.

## 1.5 The judge moves the score more than the model does

Same responses, same rubrics, only the judge swapped between Haiku 4.5 and Sonnet 5
(`scripts/judge_robustness.py` → `results/healthbench/judge_swap.json`):

| | Haiku judge | Sonnet 5 judge |
|---|---|---|
| physician's ideal ranked above the model | 7 / 17 | **10 / 17** |
| mean score on model responses | 0.183 | **0.079** |

Cohen's **kappa 0.660**, raw agreement 0.841 over 579 items. Mean per-conversation absolute
change **0.1552**, against a score level of ~0.19 — **the choice of judge moves a score by
about 69% of its own magnitude.**

The conclusion reverses. An earlier version of this work reported "the physician's ideal
completion loses to the model" as a headline; under a Sonnet judge it does not. That claim
was self-preference by the Haiku judge, and it is **withdrawn**.

## 1.6 Flaws found and not built against

- **A failed judge call is scored as a judgement.** The published grader forces
  `criteria_met=False` after retries are exhausted. On a positive criterion that is a
  penalty and on a negative one a reward, so the bias direction is set by item polarity,
  which is incoherent — and 34.9% of Hard's items are negative. This repo threads a third
  state (`criteria_met=None`) and excludes such items from both numerator and denominator
  (`evalkit/benchmarks/healthbench/grader.py`).
- **The score is not monotone in criteria met.** `22cc2f41`: Sonnet-4-5 meets 7/16 and
  scores 0.688; Opus meets **12/16** and scores **0.438**.
- **73% of rubric items are tied across a Haiku-to-Opus capability gap** — they do no
  ranking work at all (`scripts/item_discrimination.py`).
- **`communication_quality` items rank the weaker model higher** (mean D −0.143, n=14).
  Tentative at that sample size, but it points the wrong way.

---

# 2. The improvement: k=3 self-consistency judging

> **The conclusion, up front.** I judged every rubric item three times instead of once and
> took the majority verdict. Measured against item-level discrimination — the eval's ability
> to separate Opus 5 from Haiku 4.5 — **the vote is a null: −0.0038, t = −0.33, 9 of 266
> items changed.** It did not make the eval better.
>
> **The reason it could not have worked is the actual result of this section.** A majority
> vote can only repair a judge that disagrees *with itself*. But 73% of the disagreement
> between two judges is between judges that are each perfectly self-consistent — they answer
> identically three times running and still reach opposite verdicts. A third, independent
> judge is at chance on exactly those items (49 vs 43, p = 0.60), which rules out "one judge
> is simply weaker." What is left is **the criteria**: they admit more than one good-faith
> reading, and no amount of re-sampling the judge will fix a question that has two defensible
> answers.
>
> **The methodological finding worth more than the intervention:** published-vs-k=3 alone
> shows D rising 0.0865 → 0.1053, a 22% gain. All of it is the temperature change that k=3
> requires, and even that is not significant. The free control arm in §2.2 is the only reason
> this was not written up as a success.

## 2.1 Why this intervention

§1.4 and §1.5 say the grader is the loudest source of error. The textbook remedy for a
noisy classifier is to sample it several times and take the majority. It is
**prompt-agnostic**, so the published judge template is untouched and nothing else moves.

It is also a **grader** change rather than a rubric change, which matters for a reason
specific to this repo. The acceptance metric (§2.3) is only valid when the item set is held
fixed; using it to validate rubric curation that selected items by their discrimination
would be choosing items because they score well on the metric you then report. Ten earlier
candidates were mostly curation, and were correspondingly hard to judge. This one sits
inside the yardstick's warranty.

**Implementation:** `evalkit/benchmarks/healthbench/grader.py`,
`HealthBenchGrader._grade_rubric_item`. Each rubric item is judged `k` times and the
majority verdict taken. A tie resolves to `None` — a missing measurement, never `False`,
for the polarity reason in §1.6. `k=1` remains the default, and the k=1 code path is
byte-identical to the published one (pinned by `tests/test_judge_self_consistency.py`).

## 2.2 The control arm, without which this would read as a success

k=3 changes **two** things, not one: the majority vote, and the judge temperature 0 → 1
(sampling k times at temperature 0 returns the same verdict k times and buys nothing but a
k-fold bill). A published-vs-k3 comparison cannot say which change moved the metric.

The grader therefore serialises the **ordered per-sample verdicts**, so sample 0 read alone
is a temperature-matched k=1 control recovered from the same run at no extra cost:

| arm | what it is | source |
|---|---|---|
| **published** | k=1, T=0 | already on disk |
| **control** | k=1, T=1 | sample 0 of the k=3 run, free |
| **vote** | k=3, T=1 | the k=3 run |

`published → control` isolates the temperature. `control → vote` isolates **the actual
intervention**.

## 2.3 How "better" is measured

Two properties, argued for rather than assumed.

**The metric: item-level discrimination.** For each rubric item,

```
D(item) = P(pass | opus-5) − P(pass | haiku-4-5)      # scripts/item_discrimination.py
```

with polarity folded in so D means one thing across the whole rubric. An item with D > 0
helps the eval tell a strong model from a weak one; D = 0 is dead weight; D < 0 actively
misranks. **A noisier grader flips verdicts at random, which pushes D toward zero**, so a
grader change that raises mean D has genuinely reduced measurement noise.

**Why not conversation-level Cohen's d**, which this project used first: at 18
conversations SE(d) ≈ 0.33, so nothing smaller than a d change of ~0.5 is detectable, and
no realistic eval improvement is that large. Ten candidates were tested against that
yardstick and all returned "no change" — which was as much a statement about the yardstick
as about them. Moving to 273 items instead of 18 conversations gives **SE = 0.0309, about
11x tighter**, from the same data at no cost.

**Why paired, not three confidence intervals.** All three arms score the same items, so
they are not independent and overlapping CIs say nothing. The per-item difference has a far
smaller standard error, and the intervention touches only a handful of items, so the paired
test is the only one with the power to see a change this size.

## 2.4 Result: the vote is a null

266 items scorable in all three arms. `python3 scripts/k3_acceptance.py` →
`results/healthbench/k3_acceptance.json`.

| arm | mean D | SE |
|---|---|---|
| published k=1, T=0 | +0.0865 | 0.0313 |
| control k=1, T=1 | +0.1090 | 0.0301 |
| vote k=3, T=1 | +0.1053 | 0.0299 |

| paired comparison | delta | SE | t | items changed |
|---|---|---|---|---|
| temperature only: published → control | +0.0226 | 0.0192 | +1.18 | 23 |
| **the vote itself: control → vote** | **−0.0038** | 0.0113 | **−0.33** | **9** |
| both together: published → vote | +0.0188 | 0.0180 | +1.04 | 23 |

**The vote moved 9 items out of 266 and pointed slightly the wrong way.**

Compare the published run to the k=3 run alone and D rises 0.0865 → 0.1053 — a 22% gain,
publishable-looking. All of it is the temperature change, and even that is not significant
(t = 1.18). **Without the control arm this would have been written up as a success.** That
is the single most useful thing this run produced.

Predictions were registered in `RUNNING_K3.md` **before** the run and are scored honestly:

| | prediction | outcome |
|---|---|---|
| P1 | judge split rate ≥ 10% | **fails** on Haiku (8.4%); holds on Opus (11.4%) |
| P2 | ≥ 60% of changed verdicts are split items | **fails** — 57% / 46%, so most change is temperature |
| P3 | missing measurements do not grow | mixed — Haiku **+3** (2 three-way ties), Opus −1 |
| P4 | mean D rises | **fails** once the temperature confound is removed |

## 2.5 Why it could never have worked, and where that points

A majority vote repairs **within-judge** instability. It has no mechanism at all against a
judge that is perfectly self-consistent and still disagrees with a different judge.
Cross-tabulating the two (`k3_acceptance.py`, section P5):

| | k=3 split | k=3 unanimous | total |
|---|---|---|---|
| judges DISAGREE (Haiku vs Sonnet) | 25 | **67** | 92 |
| judges AGREE | 27 | 460 | 487 |

- split rate when judges disagree: **27.2%**
- split rate when judges agree: **5.5%** — a **4.9x enrichment**, so disagreement genuinely
  is partly instability, and that is the first direct evidence that judge disagreement is
  not uniform noise but concentrates on identifiable items
- but **67 of 92 (73%)** of disagreements are items where the judge returns the same verdict
  three times running and *still* disagrees with the other judge

**At most 27% of the grader's unreliability is the kind self-consistency can reach.**

### The third judge — killing the strongest alternative explanation

The strongest objection to the paragraph above is not about noise. It is: **Haiku 4.5 is
simply the weaker judge, it is usually the wrong one, and "ambiguity" is a flattering name
for one model being worse at the task.** That would explain everything and require no claim
about the criteria at all.

Bringing in Sonnet-4-5 as an independent third judge settles it
(`python3 scripts/third_judge_validation.py` → `results/healthbench/third_judge.json`,
$3.64). Three hypotheses, and what each predicts for how often the third judge sides with
Sonnet 5 on the 92 contested items:

| | prediction |
|---|---|
| **H1** the criterion is ambiguous; competent judges draw from ~50/50 | ~50% |
| **H2** the criterion is fine; one judge randomly erred | ~50% |
| **H3** Haiku is the weaker judge and is usually wrong | **75–85%** |

Observed: the third judge sided with Sonnet 5 **49 times against 43** — 53.3% / 46.7%,
two-sided binomial **p = 0.60** against a coin flip.

**H3 is refuted.** A capable, independent judge finds Haiku's dissent exactly as defensible
as Sonnet 5's position. If Haiku were merely wrong, a strong third judge would have sided
with the reference far above chance, and it does not.

**A correction, stated because the mistake is instructive.** An earlier version of this
document reported an "8.13x enrichment" here, comparing the third judge's 46.7%
disagreement rate on contested items against 5.7% on agreed items. **That ratio is
withdrawn.** On a contested item the first two judges have already split one MET and one
NOT_MET, so a third judge must pick one of the two and a coin flip disagrees 50% of the time
*by construction*. The correct null for that half is 50%, not 5.7%; the two rates have
different ceilings and their ratio is not meaningful. 46.7% is not a striking number — it is
chance, and chance is exactly what makes it evidence against H3.

**What this test cannot do**, and it is worth being clear: H1 and H2 both predict a coin
flip, so this does not separate criterion ambiguity from random judge error. That separation
comes from the k=3 result above — 67 of 92 contested items had a judge answering identically
three times running, which is incompatible with H2.

**One comparison does survive intact.** On items the first two judges agreed about, the
third judge concurs **94.3%** of the time (n=487). Judges are not diffusely noisy; they
converge strongly almost everywhere and fail to converge on a specific, identifiable
minority. Contested items are a distinct population, not the tail of a smooth noise
distribution.

A systematic disagreement between capable judges about whether a response satisfies a
criterion is a property of **the criterion**, not of any judge. That relocates the defect
for the third time in this project: §1.3 blamed the scoring formula (refuted, 7.3%), §1.2
blamed attainability, and this points at **criterion ambiguity** — items admitting more than
one good-faith reading. It is measurable as consistent cross-judge disagreement, it is a
rubric property rather than a grader property, and it is the one candidate not yet tested.

**The caveat that must travel with it:** identifying ambiguous items by cross-judge
disagreement and then validating a repair on those same items is circular. The
discovery/holdout split in `curation/healthbench_hard_40_spec.json` exists for exactly this.

## 2.6 Limitations

- **n = 18 conversations, purposively sampled.** 8 of 18 were chosen *because* they carry a
  rubric defect, against a population rate of 10.1% — roughly 4x enrichment. Paired
  before/after comparisons are exactly matched and fine; **absolute magnitudes from this set
  must not be quoted as HealthBench properties.**
- **D is computed from one response per model per item**, so a single item's D is three coin
  flips. Only the aggregate is meaningful, and even then it says the rubric ranks these
  models on these conversations — not that it measures clinical quality.
- **The two judges are both Claude.** Cross-family agreement would be a stronger test of
  §2.5's claim; the adapter is written and the run was deliberately skipped (see
  `not_done.md`).
- **This is one benchmark.** Nothing here transfers to HealthBench Consensus (saturated at
  ~0.955) without re-measurement.

## 2.7 Eleven candidates, and what the pattern means

Candidate 11 joins ten earlier ones, all recorded with their numbers in
`WORKLOG_session3.md` §2 so none is silently re-tried: structural-defect repair (explains
7.3%), attainable-subset curation (refuted by mechanism), dropping judge-disagreement items
(breaks tier ordering), verbosity (refuted), brevity conflict (1/18), info-gathering
criteria (13% of the gap), four scoring-formula variants (none beats the published one),
exception-clause handling (refuted), inverted subset (refuted).

Eleven implemented interventions with measured before/after, against a yardstick powerful
enough to detect them, is a real result about HealthBench Hard: **its problems are not in
the arithmetic and not in the grader's stability.** They are in what the criteria ask for
and how unambiguously they ask it. That conclusion is worth more than an improvement I
could not defend.

**What this leaves to scale.** The brief for this project assumes P2 hands P5 an improved
eval to extend to 200 items. It does not, because the improvement is a null and scaling a
null buys nothing. What P2 hands forward is the *diagnosis*, and `vendor_brief.md`
commissions against that instead: 200 new items whose criteria are drafted to rules derived
from what makes criteria ambiguous — the strongest being that "Fails to…" phrasing is 3.2x
over-represented among the criteria two judges split on (`scripts/criterion_phrasing.py`).
The substitution is deliberate and is argued in `vendor_brief.md` §1.

---

# 3. How to run it

## 3.1 Requirements

Python 3.10+ (system 3.9 will not work).

```bash
cd healthcare-evals
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export SSL_CERT_FILE=/etc/ssl/cert.pem     # macOS only, if certificate errors appear
```

An API key is needed only for §3.4. Everything in §3.2 and §3.3 is free.

## 3.2 The one command — reproduces the headline table, free, no API key

```bash
python3 scripts/k3_acceptance.py
```

**What it does, and why it costs nothing.** The expensive part of this eval is asking a
judge model whether a response meets a rubric item. Those calls were made once, during the
paid run in §3.4, and **every verdict was written to disk** — `raw_results.jsonl` inside each
run directory under `results/healthbench/`, all of it checked into this repository. For the
k=3 arm the grader serialises the *ordered per-sample verdicts*, not just the majority, which
is what makes the temperature control in §2.2 recoverable for free.

So this command makes no model calls at all. It reads stored verdicts and does arithmetic:

1. Loads three sets of verdicts for the same 266 rubric items — the published k=1/T=0 run,
   sample 0 of the k=3 run (the k=1/T=1 control), and the k=3 majority.
2. Computes `D = P(pass | opus-5) − P(pass | haiku-4-5)` per item in each arm, with polarity
   folded in, then the paired per-item deltas between arms.
3. Cross-tabulates two-judge disagreement against within-judge k=3 instability — the 67/92
   split that shows most disagreement is systematic rather than noise.

The consequence worth stating plainly: **anyone can check every headline number in this
document without an API key, a budget, or a network connection.** `scripts/verify_claims.py`
does exactly that for all 44 quoted figures.

Re-running §3.4 on *this* machine is also free, because every judge call is cached in
`data/response_cache.sqlite` — but that cache is deliberately **not** in the repository
(11 MB of one machine's raw API responses, alongside the benchmark data that has its own
download command), so on a fresh clone §3.4 costs the full $16.45. The checked-in verdicts are what make the analysis reproducible; the
cache only makes the *re-generation* free, and only here.

Expected output (abridged; full JSON at `results/healthbench/k3_acceptance.json`):

```
CANDIDATE 11 — k=3 self-consistency judging

items scorable in all three arms: 266

  arm                         mean D       SE
  published (k=1, T=0)       +0.0865   0.0313
  control   (k=1, T=1)       +0.1090   0.0301
  vote      (k=3, T=1)       +0.1053   0.0299

  paired comparison                                  delta       SE       t  changed
  temperature only : published -> control          +0.0226   0.0192   +1.18   23  ns
  THE VOTE ITSELF  : control -> vote               -0.0038   0.0113   -0.33    9  ns
  both together    : published -> vote             +0.0188   0.0180   +1.04   23  ns

P5 — is cross-judge disagreement sampling noise, or systematic?
  split rate when judges disagree : 27.2%
  split rate when judges agree    :  5.5%   (4.9x enrichment)
  67/92 (73%) ... perfectly self-consistent ... and STILL disagrees

VERDICT
  The vote moved D by -0.0038 (t=-0.33, 9 of 266 items). NULL.
```

## 3.3 The rest of the critique, all free

```bash
python3 scripts/ideal_completion_diagnostic.py   # §1.2  physician fails 47.2% / 72.6% of points
python3 scripts/model_vs_physician_report.py     # §1.4  the 103/80/71/18/14/13 census
python3 scripts/judge_robustness.py              # §1.5  kappa 0.660, swing 0.1552
python3 scripts/item_discrimination.py           # §2.3  mean D +0.0916, SE 0.0309
python3 scripts/k3_mechanism_check.py            # §2.4  P1-P3 mechanism checks
python3 scripts/audit_healthbench_rubrics.py --subset hard   # §1.3  needs the dataset
python3 scripts/spend_report.py                  # total API spend
python3 -m unittest discover -s tests -q         # 250 tests, offline
```

`audit_healthbench_rubrics.py` needs the data:
`python3 scripts/download_healthbench.py --subset hard` (free, network only).

## 3.4 Reproducing the paid runs from scratch — ~$16.45

```bash
bash scripts/run_k3_experiment.sh --estimate   # free, prints the quote
bash scripts/run_k3_experiment.sh              # ~$17.6 quoted, $16.45 actual
```

Two tiers (Haiku and Opus responses, already on disk) re-judged by Sonnet 5 at k=3, 1,794
judge calls each. `--max-spend` is capped at 12 per tier. Responses are reused from disk, so
this is judge calls only; re-running is free because every call is cached in
`data/response_cache.sqlite`.

## 3.5 Where the code lives

| Path | Role |
|---|---|
| `evalkit/benchmarks/healthbench/grader.py` | the judge; `_grade_rubric_item` is the k=3 majority vote and the per-sample serialisation |
| `evalkit/benchmarks/healthbench/scoring.py` | scoring variants, complementary-pair detection |
| `scripts/k3_acceptance.py` | **the acceptance test** — three arms, paired, plus P5 |
| `scripts/item_discrimination.py` | the item-level discrimination index |
| `scripts/model_vs_physician_report.py` | the §1.4 census |
| `scripts/ideal_completion_diagnostic.py` | the §1.2 construct-validity result |
| `scripts/run_k3_experiment.sh` | the paid run, one command |
| `curation/healthbench_hard_40.json` | the pinned 40-conversation sample |
| `curation/healthbench_hard_40_spec.json` | discovery/holdout split |
| `results/healthbench/k3_acceptance.json` | every number in §2.4 and §2.5 |
| `tests/test_judge_self_consistency.py` | 17 tests pinning the k=1 path and vote serialisation |

## 3.6 Things that will bite you

- **HealthBench has two scores.** `official.score` is the published formula
  (`clip(mean(raw), 0, 1)`, clipped *after* averaging). `overall.score` is the framework's
  generic per-example-clipped average. Use `official.score` for anything comparable.
- **Per-example scores are legitimately negative**, down to −4.0. Code assuming 0–1 per
  example is wrong.
- **Verdict reuse is judge-specific.** Mixing two judges' verdicts moves a score by more
  than any effect measured here. Each reuse directory declares its own judge and mismatches
  are refused (`tests/test_reuse_judge_detection.py`).
- **Prompt caching never engages on Hard** — conversations average ~157 tokens, below
  Haiku's 2,048-token minimum, so k=3 pays full price three times over. Estimates assuming
  otherwise run ~25% low.
