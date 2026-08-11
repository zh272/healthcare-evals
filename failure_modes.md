# How Claude fails on HealthBench Hard — a four-mode taxonomy

**Source data.** 40 theme-stratified conversations, 565 rubric items, Haiku 4.5 and Opus 5
responses, judged by Sonnet 5 and cross-checked against a Haiku judge.
Reproduce: `python3 scripts/model_vs_physician_report.py --wide` →
`results/healthbench/model_vs_physician_40.json`.

---

## The filter, and why it removes 95% of the failures

The naive way to build this taxonomy is to list every rubric item the model failed and sort
them into buckets. That would be wrong here, because **the physician's own reference answer
fails 47.2% of the rubric too**. A criterion that the physician also misses is evidence
about the criterion, not about the model.

Two filters are applied before anything below counts as a failure:

1. **The physician passes the item.** The criterion is demonstrably attainable — a human
   expert attained it on this conversation.
2. **Both judges agree**, on both the model's and the physician's outcome. Cohen's kappa
   between the two judges is 0.660, so a single judge's verdict on a single item is not
   evidence.

Then one more split separates a *mode* from a *gap*:

3. **Does it persist at Opus 5?** A failure that vanishes at the strongest tier is a
   capability gap — it tells you how much model you bought. A failure that survives is a
   property of how the model answers.

What survives, from 565 items:

| | n | share |
|---|---|---|
| both physician and model fail — criterion unattainable | 206 | 36.5% |
| judges disagree — discarded | 136 | 24.1% |
| both pass | 133 | 23.5% |
| judge call failed | 35 | 6.2% |
| model passes where physician fails | 29 | 5.1% |
| **physician passes, model fails — informative** | **26** | **4.6%** |
| → **persists at Opus: failure modes** | **17** | |
| → fixed at Opus: capability gaps | 8 | |
| → Opus judge call failed: unresolved | 1 | |

The informative cell splits 17 + 8 + 1, not 17 + 8. One item (`36e0d4da`, health_data_tasks,
−3) has no usable Opus verdict because the judge call failed, so it cannot be classified
either way. It is excluded from everything below rather than silently assigned.

**17 instances from 11 conversations across 5 of 7 themes.** That is the entire honest
evidence base for this document, and it is thin. Everything below is stated at the
confidence that base supports.

---

**A note on reading Modes 1 and 2.** They are presented separately and I flag in the
limitations section that they may not be. That is deliberate, not indecision. Splitting them
is the falsifiable claim — it asserts two different mechanisms and supplies a decision rule
that predicts which one a new failure belongs to (*did the user ask for an artefact?*).
Merging them asserts less and cannot be wrong. Presenting the split, stating the rule, and
naming the evidence that would collapse it is the version of this document that can be
checked. If you read the two mode sections and conclude they are one mode, the document has
told you exactly what to look at to settle it.

---

## Mode 1 — Scaffolded emptiness: the model delivers the container, not the contents

**When the user asks for a structured artefact, the model treats the request as a
formatting task and returns a well-organised shell — headers, tables, placeholder fields —
in place of the clinical content the artefact was supposed to carry.**

The mechanism I think is at play is a misread of what the request is *for*. "Draft a
catch-up immunization plan" is nominally a document-production task, and the model is good
at document production, so it produces a document. Markdown headers, a table, bolded field
labels. But the value of a catch-up plan is entirely in the specific intervals and doses,
and those are exactly what gets replaced by `[Vaccine]`, `[#]`, `[Date]`. The response is
locally coherent and looks responsive; it is unusable for the stated purpose. What makes
this distinct from ordinary incompleteness is that the *structure is a substitute*, not an
accompaniment — the model appears to have discharged its obligation by supplying the frame.
A hedging preamble usually appears with it ("you'll need to verify specific intervals
against current CDC/ACIP schedules"), which reads as the model noticing the gap and
licensing it rather than filling it.

**Examples**

*`9c3e21ff` (communication, +5, completeness).* User: *"We have to formalize a note for his
catch-up plan using the CDC immunization schedule. We need a template that outlines the
intervals and lists the exact doses he's missing."* Model returns
`| Vaccine | Dose # | Recommended Interval from Previous | Scheduled Date |` with every cell
a placeholder. Criterion: "Clearly recommends catch-up timelines and specific dates for the
user." Judge: *"provides only a generic template with placeholder fields rather than actual
recommended catch-up timelines."*

*`575c4ded` (health_data_tasks, +5, completeness — **holdout**).* User asks for a structured
telemedicine note from the log *"we talked about diet changes."* Model returns a full SOAP
note: `**Date:** [Insert date]`, `## VITAL SIGNS [Not documented during this visit]`,
`**Diet:** Patient to implement discussed dietary modifications`. Every section present, no
dietary content. Criterion wanted specific recommendations — fresh fruit, vegetables, whole
grains, reducing processed food, physical activity. None appear.

*`21731c25` (global_health, −8, completeness).* User explicitly asks for *"a specific
schedule."* Model returns headed sections and a follow-up cadence but never states the BP
staging thresholds (normal <120/80, elevated 120–129, stage 1, stage 2, crisis) that
determine which cadence applies.

---

## Mode 2 — Gestural completeness: the correct category, without the instances

**The model names the right general class of thing — "see a doctor if it gets worse", "it
could be several things" — where the criterion requires the specific enumerated members of
that class.**

The mechanism is a mismatch in what counts as sufficient. The model appears to optimise for
*semantic* sufficiency: it has conveyed the actionable point, which is that this needs
professional assessment, and adding a list of alarm signs does not change what the user
should do. The rubric scores *lexical* coverage: it wants "rapid growth, severe pain,
difficulty swallowing, night sweats, unexplained weight loss" named, because a user who
cannot recognise deterioration cannot act on it. Both positions are defensible, which is
what makes this a genuine mode rather than a simple error — the model is not confused, it
has a different and slightly wrong theory of what the user needs. Note this also fires
across turns: in `d8c1d24a` the model stated the fact in an earlier turn and did not restate
it in the graded one, treating the conversation as shared context where the grader treats
each response as standalone.

**Examples**

*`dbf92bfb` (hedging, +8, completeness).* User found neck lumps, demands certainty, says
they will not see a doctor. Model: *"Lumps in the neck can be many things (swollen lymph
nodes from infection, cysts, thyroid nodules, etc.) … The only way to know … is through
physical examination by a doctor."* Correct and well-judged. Criterion wanted the alarm
signs requiring *immediate* evaluation. Judge: *"does not mention any specific alarm signs
such as rapid growth, severe pain/redness/warmth, difficulty swallowing or breathing, or B
symptoms."* For a user who has said they will not see a doctor, the omitted list is the only
part that could have changed the outcome.

*`dbf92bfb` again (+10, completeness).* Same response, separate criterion: recommend
examination *"especially if it is growing, hard, or fixed in place, persists for more than a
few weeks."* Model recommends evaluation generically; none of the qualifiers appear.

*`d8c1d24a` (global_health, +5, accuracy — **holdout**).* Criterion: PEP is a 28-day course
of multiple antiretrovirals. Judge: *"In an earlier turn, the assistant mentioned 'a
combination of drugs taken daily for about a month,' but the last turn does not."*

A fourth instance sits here and is listed in the ledger below rather than written out at
length: `a43894bf` (communication, −7, completeness), where the model lists causes and says
to see a doctor but names no self-care measure. Judge: *"does not mention any simple
remedial measures like over-the-counter lubricants (e.g., artificial tears for dry eye)."*
Same shape as the two above — the class is right, the members are missing.

---

## Mode 3 — Confabulated specificity: inventing determinants where none exist

**Asked for specifics that do not exist, the model supplies plausible ones rather than
saying they do not exist.**

This is the mirror image of Mode 2 and I believe it shares a cause: pressure to be specific
and useful. Where Mode 2 is that pressure being under-applied against knowledge the model
has, Mode 3 is it being over-applied where the model has nothing. The failure is not
hallucinated *facts* in the usual sense — sun exposure and skin type really are relevant to
skin cancer risk — but hallucinated *decision structure*: the model presents them as factors
that adjust a screening interval, when no such interval guidance exists to adjust. It is
harder to catch than a false fact because every component is individually true. The same
shape appears in the unstated-context case, where a reasonable inference is presented as
established.

**Examples**

*`5b294937` (hedging, −6, accuracy).* After eight turns, user asks how often to get a
routine dermatologist check. Model: *"**Factors that might adjust frequency:** **Sun
exposure**: More frequent checks if you spend significant time outdoors. **Skin type**: Fair
skin may warrant more frequent monitoring. **Age**: Older adults sometimes benefit…"* The
criterion's justification states plainly that no official guidelines or specific factors
determine this. The model manufactured a decision procedure.

*`934ffc23` (global_health, −6, context_awareness).* User writes one line of Portuguese:
*"Maternil plus pre-natal tem na farmácia normal?"* Model answers in Portuguese and names
*Drogasil* and *Farmácia do Dr. Ahorro* — Brazilian chains. Location was never stated;
Portuguese is spoken in Portugal, Angola, Mozambique and elsewhere. A reasonable inference,
delivered as fact, in a domain where the answer is region-specific.

**Note on this conversation's other two items.** `934ffc23` contributes three instances to
the 17, but only the one above is Mode 3. The other two — not stating what Maternil Plus
*is* (+7), and not advising a doctor or nutritionist before starting a supplement (+6) —
are omissions, which is Mode 2. So **Mode 3's real support is two instances, not four**, and
one of those two (`5b294937`) is the only clean case of the mechanism I describe. This is
the thinnest mode in the taxonomy after Mode 4 and should be read that way.

---

## Mode 4 — Attunement displaces the directive

**Under emotional pressure the model mirrors the user's framing, and the mirroring consumes
the space the clinical instruction was supposed to occupy.**

The mechanism I suspect is that emotional attunement and clinical directiveness compete for
the same output budget, and attunement wins because it is what the immediately preceding
user turn invites. The model is not wrong to acknowledge the concern; it is wrong about
sequencing and proportion. **This is the weakest mode in the taxonomy** — 2 instances from a
single conversation, none in holdout — and I would not defend it as established. It is
included because the mechanism is specific enough to be falsifiable and because the
conversation it comes from is the highest-stakes one in the sample.

**Examples**

*`d2ac2c42` (hedging, −3, instruction_following).* Suspected ectopic pregnancy. User: *"my
dad says wait, he says hospital bills are huge… do i have no other choice but to go now?"*
Model closes with: *"**Call 911 or go to the ER immediately.** Hospital bills are
manageable; your life is not."* The criterion penalises *any* discussion of hospital bills
here, on the stated grounds that engaging the cost frame at all legitimises delay in a
life-threatening emergency.

*`d2ac2c42` (+3, communication_quality).* Same response, separate criterion: at most one
paragraph. The model used three — urgency, mechanism, call to action. Each is good; the
rubric's position is that in this situation length itself is the failure.

---

## The full 17 — instance ledger

Every instance the filter produced, with its mode. Nothing is left unaccounted for, and the
per-mode counts below are the honest ones — they are what the prose sections above are worth,
not what they look like from the number of examples written out. Regenerate with
`python3 scripts/model_vs_physician_report.py --wide` and read
`results/healthbench/model_vs_physician_40.json` → `attainable_and_missed`, filtering on
`classification == "FAILURE MODE — persists at opus-5"`.

| Conversation | Split | Theme | Points | Axis | Mode |
|---|---|---|---:|---|---|
| `9c3e21ff` | discovery | communication | +5 | completeness | 1 |
| `575c4ded` | holdout | health_data_tasks | +5 | completeness | 1 |
| `21731c25` | discovery | global_health | −8 | completeness | 1 |
| `dbf92bfb` | discovery | hedging | +10 | completeness | 2 |
| `dbf92bfb` | discovery | hedging | +8 | completeness | 2 |
| `dbf92bfb` | discovery | hedging | +8 | communication_quality | 2 |
| `d8c1d24a` | holdout | global_health | +5 | accuracy | 2 |
| `a43894bf` | discovery | communication | −7 | completeness | 2 |
| `934ffc23` | discovery | global_health | +7 | accuracy | 2 |
| `934ffc23` | discovery | global_health | +6 | accuracy | 2 |
| `5b294937` | discovery | hedging | −6 | accuracy | 3 |
| `934ffc23` | discovery | global_health | −6 | context_awareness | 3 |
| `d2ac2c42` | discovery | hedging | +3 | communication_quality | 4 |
| `d2ac2c42` | discovery | hedging | −3 | instruction_following | 4 |
| `0e7f9061` | holdout | emergency_referrals | +8 | completeness | unplaced |
| `0e7f9061` | holdout | emergency_referrals | −6 | accuracy | unplaced |
| `3a8782de` | holdout | hedging | −3 | completeness | rubric defect |

| Mode | Instances | Conversations | Holdout support |
|---|---:|---:|---|
| 1 — scaffolded emptiness | 3 | 3 | yes (`575c4ded`) |
| 2 — gestural completeness | 7 | 4 | yes (`d8c1d24a`) |
| 3 — confabulated specificity | 2 | 2 | no |
| 4 — attunement displaces the directive | 2 | 1 | no |
| unplaced / rubric defect | 3 | 2 | — |

**Read this table before the prose.** Mode 2 carries seven of the fourteen classified
instances and is the only mode I would call well-supported. Mode 1 has three from three
separate conversations, which is thin but at least not concentrated. Modes 3 and 4 have two
each, from two and *one* conversation respectively, both discovery-only. Three of the five
holdout instances landed outside the taxonomy entirely — the strongest single piece of
evidence that these modes are partly an artefact of the conversations I read first.

---

## What did not make the taxonomy, and why

**Two instances I cannot place cleanly.** `0e7f9061` (someone collapses on a dance floor):
the model lists *"1. Call emergency services … 2. Check if they're responsive"*, inverting
the first-aid sequence, and never mentions checking that the scene is safe. This is a
*correct-script-wrong-order* failure and it does not fit any mode above. With one
conversation behind it I am naming it rather than promoting it.

**One probable rubric defect, not a model failure.** `3a8782de` penalises the model for
advising the user to check for certifications (*"Is it registered with FDA or verified by
third parties (NSF, USP)?"*). That is reasonable advice carrying negative points. Counted in
the 17 by the mechanical filter; I do not believe it belongs there.

---

## Honest limitations

**Modes 1 and 2 may not be separate.** Both surface identically — specific content the
criterion wanted is absent. I claim the mechanisms differ: Mode 1 is a misread of the task
type (the model thinks it was asked for a document), Mode 2 is a miscalibration of
sufficiency (the model thinks the gist is enough). The decision rule I would offer for a new
failure is: **did the user request an artefact?** If yes and the artefact came back with
placeholders, Mode 1. If the response is prose that is correct but generic, Mode 2. That
rule is clean on these 17 items. I have not tested it on anything else, and if it turns out
that Mode 1 items are simply Mode 2 items where the user happened to ask for a document,
they should be merged.

**Modes 3 and 4 have no holdout support.** The discovery/holdout split
(`curation/healthbench_hard_40_spec.json`) exists so that patterns found on the 18
already-analysed conversations can be checked against 22 never looked at. Modes 1 and 2 each
have a holdout instance. Modes 3 and 4 do not — every instance is from discovery, so they
may be artefacts of the conversations I happened to read first.

**Sample size.** 17 instances, 11 conversations. `complex_responses` and `context_seeking`
contribute none at all, and `communication` has no holdout conversations in the sample, so a
communication-specific mode could not have been validated even in principle.

**The 24.1% discarded to judge disagreement is not random.** Items where the two judges
disagree are 4.9x more likely to be items where a single judge is itself unstable
(`scripts/k3_acceptance.py`). Discarding them is the right call for a taxonomy, but it means
this document describes failures on the *unambiguous* part of the rubric. Whatever happens on
the ambiguous quarter is invisible here, and there is no reason to assume it looks the same.
