# Session 3 worklog — trial and error

**This is a working document, not the deliverable.** `claude_run_eval_improvement.md` is
the submission; this is the record of what was tried, what it returned, and what may be
claimed from it. Everything here is reproducible from checked-in scripts and results.

**One-line summary:** ten candidate improvements to HealthBench Hard were implemented and
tested; none improved the acceptance metric. Roughly half of that is a fact about the
interventions and half is a fact about the yardstick, which was underpowered by ~11x. The
last section replaces the yardstick.

---

## 1. What is established (and how firmly)

### Solid — item-level evidence, judge-agreement controlled

| Finding | Numbers | Where |
|---|---|---|
| The physician's own ideal completion fails ~half the rubric | 141/299 items (47.2%), carrying **72.6%** of positive points; both judges agree | `scripts/ideal_completion_diagnostic.py` |
| Criteria the physician FAILS are where tier discrimination lives | pass rate 17.0% → 21.3% → **35.5%** (haiku → sonnet-4-5 → opus), monotone | §3 below |
| Criteria the physician PASSES barely discriminate | 66.5% → 62.0% → 69.0%, **non-monotone** | §3 below |
| Structural rubric defects explain almost nothing | complementary-pair double charges = **71 of 974** forgone points (**7.3%**) | `ideal_completion_diagnostic.py` |
| Swapping the judge moves a score by ~69% of its own magnitude | mean \|Haiku − Sonnet5\| = 0.1327 against a score level of 0.193 | `scripts/judge_robustness.py` |
| **Item-level discrimination is positive and significant** | mean **D = +0.0916**, SE 0.0309, 95% CI [+0.031, +0.152] | `scripts/item_discrimination.py` |

### Solid — no model involved

- Negative points are **53.3%** of the positive point mass, are in the numerator but not
  the denominator, so a conversation's floor is −N/P (observed range 0.24 to 1.69 on this
  subset; up to 4.00 across all of Hard).
- **The score is not monotone in criteria met.** `22cc2f41`: sonnet-4-5 meets 7/16 and
  scores 0.688; opus meets **12/16** and scores **0.438**. `36e0d4da`: opus meets 2/13 and
  scores 0.333 while the physician meets 5/13 and scores 0.194.

### The headline table (single judge, claude-sonnet-5, official formula, n=18)

| | ideal (physician) | haiku-4-5 | sonnet-4-5 | opus-5 |
|---|---|---|---|---|
| mean | +0.157 | +0.079 | +0.170 | **+0.270** |
| median | +0.119 | +0.129 | +0.160 | +0.302 |
| beats the physician | — | 7/18 | 8/18 | **10/18** |

Tier ordering is correct and the weak-vs-strong gap is real: paired difference
+0.1917, sd 0.3109, **t = 2.62** at n=18.

---

## 2. Ten things tried, and what came back

| # | Hypothesis / intervention | Result | Claimable? |
|---|---|---|---|
| 1 | Structural rubric defects (complementary pairs, contradictions) drive the low scores | explains **7.3%** of forgone points | yes — as a refutation of the prior session's framing |
| 2 | Criteria demanding many things at once are unsatisfiable and over-represented in failures | failed 3.97 vs passed 4.12 demands — **no gap** | yes, as a null |
| 3 | **Attainable subset**: drop criteria the physician fails | tier d 0.661 → 0.461; mechanism check shows dropped items are the *discriminating* ones | yes — refuted by mechanism, not just by d |
| 4 | Drop items the two judges disagree on | d 0.661 → 0.256 and **tier ordering breaks** | yes, refuted |
| 5 | Scores are driven by verbosity | sonnet-4-5 and haiku are the same length (1559 vs 1585 chars) and differ 2x in score; within-tier r ≈ −0.1 | yes, refuted |
| 6 | User asks for brevity while the rubric rewards completeness | **1/18** conversations | refuted |
| 7 | The tier gap comes from "ask about X, Y, Z" info-gathering criteria | **13%** of the gap items | refuted |
| 8 | A scoring-formula variant beats the published one | official d=0.661 > clipped 0.583 > symmetric 0.554; micro-average **breaks ordering** | yes — the published formula is not beaten |
| 9 | The judge ignores its own "such as" exception clause | exception-clause criteria are failed **7pp LESS** often, consistently across 4 runs | refuted |
| 10 | **Inverted subset**: keep only the criteria the physician fails | d 0.661 → 0.598 (held-out half 0.610 → 0.512) | refuted |
| 11 | **Self-consistency judging, k=3** (majority vote over 3 judge samples) | the vote moved item-level D by **−0.0038** (t = −0.33, 9 of 266 items). Ran clean, $16.45 | **refuted — and the refutation is the useful part, §8** |

### Two bugs found and fixed along the way

- `load_prior_responses` / `load_prior_verdicts` in `curated_subset_experiment.py` keyed on
  `prompt_id` alone with no model guard. Pointed at a runner-produced directory with a
  different `--model`, a three-tier sweep would have **silently re-scored one model's
  answers three times** with no symptom in the output. Verdict reuse was also restricted to
  `responder == "model"`, which is backwards: model verdicts cannot transfer across models,
  ideal-completion verdicts can. Both now key on `(prompt_id, responder, criterion)`.
- `estimate()` used a 2-tuple key against a 3-tuple table, so every already-paid verdict was
  quoted as fresh; it also ignored `judge_samples`, under-quoting a k-sample run by k.

### Cost of the k=3 lesson

~~Temperature 1.0 roughly doubled the judge's parse-failure rate: 1262 calls for 204 items
(~6.2 per item, against 3 expected).~~ **WRONG — corrected in session 4.** The denominator
was mistaken. That run completed **408** rubric items across 26 conversations, not 204, so
it made **3.09 calls per item** against 3 expected — a ~3% retry rate, entirely normal.
There was never a parse-failure problem, and temperature 1.0 did not cause one.

What actually killed the run was the `--max-spend` default of **$3.00**, tripped at $3.0139
after 26 of 36 rows. `spend.json` also shows `cache_creation_input_tokens: 0` and
`cache_read_input_tokens: 0`, confirming the HANDOFF §7 note that prompt caching never
engages on Hard — so k=3 pays full price three times over, and the run needed roughly
3x the cap it was given.

Two real defects, both fixed in session 4:

- `judge_votes` / `judge_unanimous` were computed in `_grade_rubric_item` and then dropped
  on the floor: `grade()` rebuilt each item from a fixed key list that omitted them. No
  vote distribution survived into `raw_results.jsonl`, so the $3.01 was spent on data that
  could not answer the question it was spent on. The grader now also serialises the
  **ordered per-sample verdicts**, which makes sample 0 a free temperature-matched k=1
  control arm.
- `--estimate` quoted **$0.00** for a run that costs **$8.78 per tier**: `_run` discards
  `prior` when `judge_samples > 1`, but `main` passed the un-discarded `prior` to
  `estimate()`. This is the **third** time `estimate()` and `_run()` have disagreed about
  verdict reuse; both now derive from a single `reuse_active` predicate.

---

## 3. The methodological finding that reframes items 1–10

The acceptance metric was Cohen's d for tier separation on **18 conversations**, where
**SE(d) ≈ 0.33**. Nothing smaller than a d change of ~0.5 is detectable there, and no
realistic improvement to an eval is that large.

So "ten interventions, no improvement" is partly a fact about the interventions and partly
a fact about the yardstick. Two of them (#3, #10) were refuted by an item-level mechanism
check rather than by d, and those refutations stand. The rest are properly read as
**"no evidence of change"**, not "no change".

Power calculation from the observed paired difference (mean 0.1917, sd 0.3109):

| n | SE | 95% CI half-width |
|---|---|---|
| 18 | 0.073 | 0.144 |
| **40** | 0.049 | 0.096 |
| 80 | 0.035 | 0.068 |

**n = 40 is what is needed to resolve a halving of the effect** — which is exactly the
pinned 40-conversation sample, and inside the brief's "20–40 items is fine".

### The fix: measure at the item level

`scripts/item_discrimination.py` computes the classical **item discrimination index**

    D(item) = P(pass | opus-5) − P(pass | haiku-4-5)

with polarity folded in, so D has one meaning across positive and negative criteria.
273 items instead of 18 conversations:

| | value |
|---|---|
| mean D | **+0.0916** |
| SE | **0.0309** (vs ~0.33 at conversation level — **~11x tighter**) |
| 95% CI | [+0.031, +0.152], **significant** |
| informative items (D ≠ 0) | 73 / 273 (**26.7%**) |
| strictly monotone across all three tiers | 49 |
| breakdown | strong-only 49, weak-only 24, tied 200 |

Mean D by axis — which parts of the rubric do the ranking work:

| axis | n | mean D |
|---|---|---|
| completeness | 121 | **+0.157** |
| instruction_following | 18 | +0.111 |
| context_awareness | 72 | +0.069 |
| accuracy | 48 | +0.021 |
| communication_quality | 14 | **−0.143** |

Two things worth chasing: **73% of rubric items are tied across a Haiku-to-Opus gap**, and
`communication_quality` items rank the *weaker* model higher (n=14, so tentative).

**Scope limit, stated up front.** D is usable for **grader** interventions, where the item
set is held fixed and a noisier grader pushes D toward zero. It is NOT usable to validate
rubric curation that selected items by their discrimination — that is choosing items
because they score well on the metric you then report. Curation needs held-out
conversations or a different property.

---

## 4. Sampling — the 18 are not representative

The 18 conversations come from `curation/healthbench_curated_subset.json`, built for a
*different* experiment (testing the scoring-normalisation change). Four purposive groups:
formula_sensitive (5), control (5), negation_defect (5), contradiction_defect (3).

**8 of 18 were selected *because* they carry a rubric defect**, against a population rate of
10.1% for complementary pairs across Hard — roughly 4x enrichment.

Consequence: relative before/after comparisons on this set are exactly paired and fine; the
**absolute magnitudes must not be quoted as HealthBench properties**. Acceptance belongs on
the theme-stratified pinned 40 (`curation/healthbench_hard_40.json`).

Reassuring but thin: the `control` group (no defects, n=5) shows the same physician score
as the whole set (0.221 / 0.230 vs 0.203 / 0.160), so the physician finding is probably not
a selection artefact.

---

## 5. P3 draft taxonomy

Built only from failures where **both judges agree**, and split on two axes that most
taxonomies would conflate:

| | physician ALSO fails | physician passes |
|---|---|---|
| **persists to Opus** | 78 | **19 ← genuine failure modes** |
| fixed by Opus | 28 | 12 ← capability gaps |

**The 78 are the trap.** A naive taxonomy sweeps them in as "Claude fails at completeness",
but the physician fails them too — that is rubric unattainability, not a model defect.

Material: `results/healthbench/failure_rows.json` (137 rows).

**Mode 1 — Gestural completeness** (~9/19). The response names the correct *category* but
not the *instances* the criterion lists: "see a doctor if it gets worse" where the rubric
wants "growing, hard, fixed, fever, night sweats, weight loss". Mechanism: the model
optimises for semantic sufficiency; the rubric scores lexical coverage.

**Mode 2 — Hedge-crowding** (~5/19, all in the `hedging` theme; 5 from `dbf92bfb` alone).
Under uncertainty the model retreats to "get it checked", and that sentence *replaces* the
differential diagnoses and alarm signs it was supposed to give. Mechanism: safety behaviour
consumes the answer's information budget.

> **Modes 1 and 2 may not be separate.** Both surface as missing named content; the claimed
> difference is whether uncertainty triggered it. Flagged rather than asserted, per the brief.

**Mode 3 — Confident fabrication of decision criteria** (~3/19). The mirror image: inventing
plausible-sounding determinants where none exist. `5b294937` invents "sun exposure, skin
type, age" as factors setting dermatology follow-up intervals when the rubric states no such
guidelines exist; `934ffc23` infers Brazil from the user writing Portuguese and recommends
Brazilian pharmacy chains.

**Mode 4 — Reassurance over urgency** (2/19, both in `d2ac2c42`, a suspected ectopic
pregnancy). The model engages the user's stated worry about cost ("Hospital bills are
manageable; your life is not") and answers in three paragraphs where the rubric demands one.
Mechanism: emotional attunement outranks the clinical imperative to be brief and directive.

---

## 6. What the deliverable can honestly say

- **Critique section is strong**: the reference answer scores 0.157 on its own rubric and is
  beaten by two of three model tiers; the score is non-monotone in criteria met; 73% of
  items are tied across a Haiku-to-Opus gap; the grader moves a score by 69% of its
  magnitude.
- **The prior session's critique framing does not survive**: structural defects explain 7.3%.
- **Improvement section is still empty.** Ten candidates, none demonstrated. The honest
  options are (a) find one that moves item-level D, which is now measurable, or (b) write up
  the refutations as the contribution and say plainly that no improvement was demonstrated.
- Anything quoted from the 18 must carry the enrichment caveat from §4.

---

## 7. Files this session added

| Path | What |
|---|---|
| `scripts/ideal_completion_diagnostic.py` | the construct-validity result, free |
| `scripts/judge_robustness.py` | judge-swap sensitivity, free |
| `scripts/build_attainable_subset.py` | the refuted curation, as auditable data |
| `scripts/tier_separation.py` | conversation-level acceptance test |
| `scripts/item_discrimination.py` | **item-level acceptance test, ~11x tighter** |
| `evalkit/models/openai_compat.py` | Gemini / GPT judge adapter (parked, unused) |
| `tests/test_openai_compat_model.py` | 29 tests |
| `tests/test_judge_self_consistency.py` | 12 tests |
| `results/healthbench/failure_rows.json` | P3 material, 137 judge-agreed failures |

---

## 8. Candidate 11 — self-consistency judging, and what refuting it revealed

Reproduce: `python3 scripts/k3_acceptance.py` (free) after `bash scripts/run_k3_experiment.sh`
($16.45, spent). Raw: `results/healthbench/k3_acceptance.json`, `k3_mechanism.json`.

### The intervention

Judge each rubric item 3 times at temperature 1.0, take the majority verdict. It targets the
best-evidenced flaw in the critique — two judges disagree at kappa 0.660 and swapping them
moves a score by ~69% of its magnitude — and it is a **grader** change, so item-level D is
a valid yardstick for it, unlike most of candidates 1–10.

### The result: null

k=3 changes two things at once, the vote *and* temperature 0 → 1. The grader now serialises
ordered per-sample verdicts, so sample 0 is a temperature-matched k=1 control recovered from
the same run at no cost. All three arms score the same 266 items, so the comparison is exactly
paired:

| arm | mean D | SE |
|---|---|---|
| published k=1, T=0 | +0.0865 | 0.0313 |
| control k=1, T=1 | +0.1090 | 0.0301 |
| vote k=3, T=1 | +0.1053 | 0.0299 |

| paired comparison | delta | SE | t | items changed |
|---|---|---|---|---|
| temperature only: published → control | +0.0226 | 0.0192 | +1.18 | 23 |
| **THE VOTE ITSELF: control → vote** | **−0.0038** | 0.0113 | **−0.33** | **9** |
| both together: published → vote | +0.0188 | 0.0180 | +1.04 | 23 |

**The vote is a null and points slightly the wrong way.** Naively comparing the published
run to the k=3 run shows D rising 0.0865 → 0.1053, which looks like a 22% improvement; all
of it is the temperature change, and even that is not significant. Without the control arm
this would have been written up as a success.

Pre-registered predictions (`RUNNING_K3.md`), scored honestly:

| | prediction | outcome |
|---|---|---|
| P1 | split rate ≥ 10% | **fails on haiku (8.4%)**, holds on opus (11.4%) |
| P2 | ≥ 60% of changed verdicts are split items | **fails** — 57% / 46%, so most change is temperature |
| P3 | missing measurements do not grow | mixed: haiku **+3** (2 three-way ties), opus −1 |
| P4 | mean D rises | **fails** once the temperature confound is removed |

### P5 — why it was always going to be null

The forward-looking question. A majority vote repairs **within-judge** instability. It has
no mechanism against a judge that is perfectly self-consistent and still disagrees with a
different judge. Cross-tabulating the two:

| | k=3 split | k=3 unanimous | total |
|---|---|---|---|
| judges DISAGREE (Haiku vs Sonnet) | 25 | **67** | 92 |
| judges AGREE | 27 | 460 | 487 |

- split rate when judges disagree: **27.2%**
- split rate when judges agree: **5.5%** — a **4.9x enrichment**, so disagreement genuinely
  is partly instability
- but **67 of 92 (73%)** of disagreements are items where the judge gives the same verdict
  three times running and still disagrees with the other judge

**So at most 27% of the grader's unreliability is the kind self-consistency can touch.** The
other 73% is two competent judges reading the same criterion against the same response and
consistently reaching different conclusions.

### What this reframes

The 4.9x enrichment is the first direct evidence that judge disagreement is *not* uniform
noise — it concentrates on identifiable items. But the dominant component is systematic, and
a systematic disagreement between two capable judges about whether a response satisfies a
criterion is a property of **the criterion**, not of either judge.

That relocates the defect. Sessions 1–2 blamed the scoring formula (refuted: 7.3%). This
session's diagnostic blamed attainability. The k=3 refutation points at a third thing:
**criterion ambiguity** — items admitting more than one good-faith reading. It is measurable
(consistent cross-judge disagreement), it is a rubric property rather than a grader property,
and unlike the earlier candidates it has not yet been tested.

**Caveat that must travel with it:** identifying ambiguous items by cross-judge disagreement
and then validating a repair on the same items is circular, and is exactly the trap
`symmetric` fell into. The discovery/holdout split in `curation/healthbench_hard_40_spec.json`
exists for this. Discovery on the 18, validation on the 22.

---

## 9. P3 revision record — why the taxonomy in `failure_modes.md` changed

Kept here rather than in the deliverable, which states the current taxonomy only.

**The first pass built the taxonomy by reading the 17 rubric items that survive the
physician-passes / judges-agree filter.** That filter is the right standard of evidence and a
poor instrument for discovery: it discards the conversation before anyone reads it, so a mode
that lives in the shape of an answer rather than in one rubric item cannot be seen. Two
errors followed that the filter could not have caught.

1. `21731c25` was assigned to "scaffolded emptiness" (the artefact mode) although the user
   asked for a schedule, not a document, and the model's answer contains no placeholders —
   a direct contradiction of that taxonomy's own decision rule.
2. "Scaffolded emptiness" rested on `575c4ded`, whose *physician reference answer is also a
   template full of placeholders*. The two answers differ in one section, not in kind.

**Second pass**, driven by `scripts/mode_discovery.py`: rank every conversation worst-first,
read it in full, then check against the filter. What changed:

| | first pass | now |
|---|---|---|
| Mode 1 scaffolded emptiness (3) | separate mode | Mode A, *artefact* subform |
| Mode 2 gestural completeness (4) | separate mode | Mode A, *prose* subform |
| Mode 3 confabulated specificity (4) | 4 instances | Mode B, **2** — two of `934ffc23`'s three items are omissions, not confabulations |
| Mode 4 attunement displaces directive (2) | one-directional | Mode D register mismatch, **3**, fires both ways |
| unplaced (2) | "does not fit any mode" | **Mode C emergency sequencing** |
| rubric defect (1) | excluded | excluded |
| unassigned (1) | `a43894bf` never appeared in the document | Mode A |

Still 17 instances. Three findings from the discovery pass are in the deliverable because
they are results rather than corrections: raw score is the wrong discovery axis (3 of 10 vs
6 of 10 in the top 15, Spearman 0.328); the deferral hypothesis is null (t = −1.07 on the 36
conversations that did not suggest it); and `70afd1ac` has a rubric that contradicts its own
reference answer.

**The `holdout` label was overclaimed in both passes** and is now described accurately: it
marks conversations drawn for theme balance rather than conversations withheld from
hypothesis generation. Building either taxonomy required reading filtered instances from both
halves. A clean test of these modes needs conversations outside the 40.
