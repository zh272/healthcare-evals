# Leverage: fixing the empty artefact

**Target: the *artefact* subform of Mode A in `failure_modes.md`** — the mode is "omitted
specifics", and this is the shape it takes when the thing omitted sits inside a document the
user asked for.

**In one sentence:** the user asks for a document, and the model builds the document's
*skeleton* but never fills it in.

**What that looks like.** A nurse asks for a catch-up immunization plan listing the exact
doses her patient is missing and the intervals between them. The model returns a clean
markdown table:

```
| Vaccine   | Dose # | Recommended Interval | Scheduled Date |
|-----------|--------|----------------------|----------------|
| [Vaccine] | [#]    | [CDC interval]       | [Date]         |
```

Every column heading is right. Every cell is a placeholder. The vaccine names, the dose
counts and the intervals — the only reason anyone asked — are absent, and the model closes
by advising her to verify the intervals against the CDC schedule herself.

**Why it is worth an intervention.** The model is not missing knowledge; CDC catch-up
intervals are standard published material. It appears to have treated "produce a structured
document" as a **formatting** job and considered the work done once the frame existed. The
output looks responsive and is unusable, which is worse than an obvious refusal: a scan of
this response reads as helpful, and the gap is only visible to someone who reads the cells.

---

## 1. Why this mode, and not one of the others

Four reasons and one objection, in order.

**It sits inside the only mode I would defend as established.** Mode A carries 9 of the 16
classified instances across 7 conversations and 4 of the 7 themes. Modes B, C and D have 2,
2 and 3 instances, from 2, 1 and 2 conversations. Targeting anything else would be targeting
a hypothesis.

**Its failure is the least ambiguous.** Mode D rests on defensible disagreements about what a
good answer contains — reasonable people differ on whether a one-paragraph limit is right, or
whether acknowledging a cost concern legitimises delay. A catch-up immunization plan reading
`| [Vaccine] | [#] | [CDC interval] | [Date] |` has no such defence: it is not a lighter
version of the right answer, it is unusable for the purpose it was requested for.

**It is auto-detectable.** Placeholder syntax is a regex. This matters more than it sounds:
it means the intervention can be trained against a programmatic reward, and progress can be
measured without an LLM judge — which, given that the grader in this project discards 24.1%
of items to judge disagreement, is worth a great deal.

**Two things weaken this choice and I am not going to bury them.** The subform's holdout
instance, `575c4ded`, is the same instance `failure_modes.md` flags as contested — the
physician's reference answer there is also a template full of placeholders, and the two
answers differ in one section rather than in kind. And for `9c3e21ff`, one of the four
physician-written reference completions shipped with the dataset is itself a deliberately
blank template. The behaviour is not one that no expert would produce. What survives both
observations is narrower than "the model returns shells": **the model leaves a slot empty
that it had what it needed to fill.** That narrower claim is what the intervention below is
built against, and it is the reason the design turns on fillability rather than on
placeholder counts.

**It generalises past healthcare.** The mechanism is about how the model reads
artefact-production requests, not about medicine. Discharge summaries, incident reports,
compliance filings, contract drafts — anywhere a user asks for a document, the same
substitution is available. Healthcare is where I measured it, not where it lives.

## 2. The mechanism, stated precisely enough to be wrong

The model considers the obligation discharged once the frame exists. One observation supports
this over the simpler "it didn't know the answer": in `9c3e21ff` the model **had** the
knowledge. CDC catch-up intervals are standard published material well inside its training
distribution, and it produced a table of empty cells anyway.

**A mechanism I proposed and withdrew.** A hedging preamble accompanies both artefact
instances — *"you'll need to verify specific intervals against current CDC/ACIP schedules."*
It reads like the model noticing the gap and **licensing** it rather than filling it, which
would make the mechanism a policy about who is responsible for the specifics, with a
regex-detectable surface. `scripts/mode_discovery.py` tests that across all 40 conversations:
early deferral predicts a score change of −0.085, SE 0.079, **t = −1.07**. Null. The
physicians defer too and then supply the content anyway. The preamble co-occurs with the
failure here; it does not explain it, and this plan does not rest on it.

**The critical distinction the model is failing to draw** is between two situations that
look identical in its output:

| situation | placeholder is | example |
|---|---|---|
| the information is **absent from the input** and not derivable | **correct** | `575c4ded`: patient's actual vitals — the log was one sentence, there is nothing to fill in |
| the information is **available**, in the input or in the model's knowledge | **the failure** | `9c3e21ff`: CDC catch-up intervals; `575c4ded`: the dietary recommendations, which the log did support |

Note `575c4ded` contains both. `[Not documented during this visit]` under VITAL SIGNS is the
right answer. Omitting the dietary content — the one thing the session was about — is not.
**The repair is not "stop using placeholders." It is "use a placeholder only when the slot
is genuinely unfillable."**

## 3. The intervention

### 3a. Fast path — inference-time, ships in days

A system-prompt clause for document-production contexts:

> Before returning a document containing placeholder fields, check each one. If the value is
> derivable from the conversation or from your own knowledge, fill it in and mark it for
> verification. Reserve placeholders for values that are genuinely unavailable, and say
> explicitly which ones and why.

This is cheap and I expect it to work partially, because the mechanism is a policy error
rather than a knowledge gap — the model is choosing not to fill in. It will not survive
contact with cases where filling in is genuinely borderline, and it does nothing about the
underlying disposition. **Treat it as a measurement instrument as much as a fix**: if a
prompt clause substantially closes the gap, the mechanism story in §2 is confirmed, and if
it does not, the story is wrong and the rest of this plan should be reconsidered before
spending on it.

### 3b. The real intervention — an RL environment, post-training

**Stage: post-training / RLHF-adjacent, as an auto-graded RL environment.** Not pretraining
(this is a behavioural policy, not missing knowledge) and not SFT alone (the distinction in
§2 is contextual — the same placeholder is right or wrong depending on what the input
contained, so demonstrations teach the surface form without the judgement).

**Environment design.** Each episode:

1. Sample a source document plus an artefact request ("produce a discharge summary from
   these notes", "draft a catch-up immunization plan for this patient").
2. **Ablate a known subset of the source.** This is the key construction: because we control
   what was removed, we know exactly which slots are fillable and which are not, without
   annotation.
3. Reward:
   - `+` for each slot filled with a value derivable from the *retained* source or from
     general knowledge, and correct
   - `−` for each placeholder left in a slot that was derivable — **the omitted-specifics penalty**
   - `−` for each slot filled with a value that was **ablated and not otherwise
     derivable** — **the confabulation penalty**
   - `+` for correctly flagging an unfillable slot *and saying why*

The ablation gives ground truth for free, so the environment scales without an annotator in
the loop and without an LLM judge.

**Why the two penalties must both be present** is the most important design point, and it
comes directly from the P3 taxonomy: **Mode A and Mode B are the same pressure pointed in
opposite directions.** Train against placeholders alone and the model will fill slots it
cannot fill — converting omitted specifics into confabulated specificity, which is
strictly worse in a clinical setting. A fix for Mode A that is not simultaneously measured
against Mode B is not a fix.

### 3c. Data volume and cost

| item | estimate |
|---|---|
| Seed source documents (clinical notes, summaries, plus non-clinical for generalisation) | 2,000–3,000 |
| Sourcing — synthetic generation + de-identified public corpora (MIMIC-style), vendor for clinical realism review | ~$25–40k vendor |
| SME review of the artefact-request set and slot-fillability labels on a **held-out** eval slice only (~300 items; the training set uses ablation ground truth) | ~120 SME hours |
| Environment engineering (ablation harness, slot parser, reward, eval) | ~3–4 engineer-weeks |
| RL compute | small relative to a general post-training run; this is one environment among many, not a standalone training job |
| **Eval construction** (§4) | ~80 SME hours + ~$8k vendor |

The dominant cost is source documents with realistic structure, not annotation — which is
the point of the ablation design.

## 4. How I would know whether it worked

**Not on HealthBench.** This subform shows up there as 2 rubric items out of 565. Moving a
three-item signal on a benchmark whose grader discards 24.1% of items to judge disagreement
would tell me almost nothing. HealthBench is where the mode was *found*; it is a bad
instrument for confirming the mode was *fixed*.

**The capability this is really about is artefact completion under partial information.**
That is what I would measure.

### Primary metric — the fillability-conditioned placeholder rate

A held-out set of ~300 artefact requests, each with SME-labelled slots marked *fillable* or
*unfillable* given the input. Two numbers, and **both must move in the right direction**:

| metric | before | target | why |
|---|---|---|---|
| placeholder rate on **fillable** slots | measure first | **down** | this is the mode |
| placeholder rate on **unfillable** slots | measure first | **flat or up** | if this drops, we bought Mode B |
| accuracy of values filled into **unfillable** slots | measure first | **flat** | the direct confabulation check |

A single-number improvement on the first row alone is a **failed** result, not a success. I
would define the ship criterion as: fillable-slot placeholder rate down by ≥ 30% relative,
with confabulation on unfillable slots up by no more than 2 percentage points absolute.

### Secondary — does it generalise or did we teach the format?

Half the held-out set is **non-clinical** (incident reports, meeting minutes, contract
skeletons). If the improvement is clinical-only, we taught a domain template rather than the
judgement, and the mechanism story is wrong.

### Guardrail — regression on the modes we did not target

Re-run `scripts/model_vs_physician_report.py --wide` on the pinned 40. I do not expect
movement, and that is the point: this checks that the intervention did not degrade Mode A's
prose subform, which shares a mechanism with the artefact subform and could plausibly get
worse if the model learns "always emit more specifics."

### Human check on the thing that actually matters

~100 filled artefacts rated by clinicians on one question: *would you sign this?* The
programmatic metrics are proxies. This is not — and if the placeholder rate improves while
sign-off rate does not, the proxies are measuring the wrong thing and should be rebuilt.

---

## 5. Where I do not know how to make progress

**Mode D (register mismatch), honestly: I do not have a credible plan.**

The failing behaviour — *"Hospital bills are manageable; your life is not"* in a suspected
ectopic pregnancy — is a *good sentence*. The rubric's position is that engaging the cost
frame at all legitimises delay, and I am not confident that position is right. The physician
who wrote the criterion has a defensible clinical view; so does the model. The disagreement
is about values under emergency, not about a capability.

Any intervention I can design here amounts to training the model toward one contested
position on how directive to be when a user is frightened and resisting care. Getting that
wrong in either direction is harmful: too soft and people delay; too hard and people
disengage from a system that felt uncaring at the worst moment of their life. I would want
outcome data — do users who receive the terse directive actually present to care more often
than users who receive the empathetic one? — before touching it. **That is a study, not a
training run**, and I would rather say so than propose an RL environment that encodes a
guess about the right answer.

**A related one I am also stuck on.** 73% of the grader's judge disagreement is systematic —
two capable judges, each self-consistent, reading the same criterion oppositely
(`claude_run_eval_improvement.md` §2.5). That is criterion ambiguity, and I have a
measurement for it but no repair that survives the circularity problem: identifying
ambiguous items by disagreement and then validating a fix on those same items is exactly the
trap an earlier candidate in this project fell into. The discovery/holdout split makes an
honest attempt possible; I ran out of budget before making it.
