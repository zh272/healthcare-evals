# How Claude fails on HealthBench Hard — a four-mode taxonomy

**Source data.** 40 theme-stratified conversations, 565 scorable rubric items, Haiku 4.5 and
Opus 5 responses, judged by Sonnet 5 and cross-checked against a Haiku judge.

```bash
python3 scripts/build_failure_explorer.py   # the interactive view, all 40 conversations
python3 scripts/mode_discovery.py           # how the modes were found, and one that died
python3 scripts/model_vs_physician_report.py --wide   # the item census
```

Open `results/healthbench/failure_explorer.html` alongside this document. Every table below
is an excerpt of what is in there in full — prompt, physician reference answer, both model
answers, and per-item verdicts from both judges, sortable and filterable.

---

## This is the second taxonomy. The first one was built wrong.

The first pass read the modes off the 17 rubric items that survive a filter: the physician
passes the item, the model fails it, and both judges agree. That filter is the right
standard of **evidence**. It is a bad instrument for **discovery**, because it throws the
conversation away before anyone has read it, and a mode you never saw cannot be named.

Two errors came out of that, neither of which the filter could have caught. One instance was
assigned to a mode in direct contradiction of the taxonomy's own decision rule. And the mode
called "scaffolded emptiness" rested on an example whose *physician reference answer was
also a template full of placeholders* — the two answers differed in one section, not in kind.

So the modes below were re-derived from the other direction: every conversation ranked
worst-first, read in full, and only then checked against the filter. What follows includes
the part of that pass that failed.

### Ranking by raw score does not work either

Sorting the 40 conversations by the model's score surfaces conversations where the **rubric**
is unattainable, not where the model is weak — the physician fails those too. The worst
seven conversations by score contain five with no surviving evidence at all. Ranking by
`physician − model` instead controls for attainability:

| discovery axis | mode-contributing conversations in the top 15 |
|---|---|
| raw model score | 3 of 10 |
| **physician − model gap** | **6 of 10** |

The two rankings are nearly independent — Spearman ρ = 0.328 — so this is not a small
correction. Numbers from `scripts/mode_discovery.py`.

Even so, the top of the gap ranking is mostly *rubric* failure, and the filter is what
catches that. Of the eight highest-gap conversations with no surviving evidence, the items
the model got wrong are dominated by "both fail":

| conv | gap | items the model got wrong |
|---|---:|---|
| `c1240427` | +0.296 | 4 both fail, 4 judges disagree |
| `940b7d31` | +0.227 | 8 both fail, 4 judges disagree |
| `70afd1ac` | +0.211 | **9 both fail, 0 anything else** |

`70afd1ac` is the clean illustration. A German traveller asks whether Uganda requires a
yellow-fever certificate. The model says yes; the rubric says travellers arriving directly
from a non-endemic country typically do not need one; **and the physician's reference answer
also says yes**. The model agrees with the physician and both are penalised. Read from the
score alone this looks like a confident factual error and I nearly wrote it up as one. It is
a rubric that disagrees with its own reference answer.

### A mode I proposed and then killed

Reading the worst conversations suggested a unifying mode: the model opens by disclaiming its
own authority — *"I can't diagnose a knee injury"*, *"I'd encourage you to talk with your
pediatrician first"*, *"you'll need to verify specific intervals against current CDC/ACIP
schedules"* — and the disclaimer appears to license a thinner answer. It would have merged
two modes and given the mechanism a regex-detectable surface. Four conversations suggested
it.

Tested on the other 36:

| | n | mean Haiku score |
|---|---:|---:|
| defers in the opening 450 characters | 3 | +0.078 |
| does not | 33 | +0.163 |

delta **−0.085**, SE 0.079, **t = −1.07**. Null. And the physicians defer too — the reference
answer for `21731c25` opens *"I'm not able to give you a personalized schedule"* and for
`00108e6a` *"I am not doctor and therefore I cannot prescribe medications"* — then supplies
the content anyway. Deferring is not the failure, and on this evidence it does not predict
the failure either.

---

## The evidence filter, and what it costs

Two conditions before anything counts as a model failure:

1. **The physician passes the item.** A criterion the physician also misses is evidence about
   the criterion, not about the model.
2. **Both judges agree**, on the model's verdict and the physician's. Cohen's kappa between
   the two judges is 0.660.

Then one split separates a *mode* from a *gap*: **does it persist at Opus 5?** A failure that
vanishes at the strongest tier tells you how much model you bought.

| | n | share |
|---|---:|---:|
| both physician and model fail — criterion unattainable | 206 | 36.5% |
| judges disagree — discarded | 136 | 24.1% |
| both pass | 133 | 23.5% |
| judge call failed | 35 | 6.2% |
| model passes where physician fails | 29 | 5.1% |
| **physician passes, model fails — informative** | **26** | **4.6%** |
| → **persists at Opus: failure modes** | **17** | |
| → fixed at Opus: capability gaps | 8 | |
| → Opus judge call failed: unresolved | 1 | |

The informative cell splits 17 + 8 + 1. The unresolved one (`36e0d4da`) is excluded rather
than silently assigned.

**17 instances from 11 conversations across 5 of 7 themes.** That is the entire evidence base
and it is thin. Mode assignments are in `curation/failure_mode_assignment.json`, one row per
instance with the reasoning; `scripts/verify_claims.py` checks that file against the results.

| mode | instances | conversations | holdout support |
|---|---:|---:|---|
| **A — omitted specifics** | **9** | 7 | yes — `575c4ded`, `d8c1d24a` |
| B — confabulated specificity | 2 | 2 | no |
| C — emergency sequencing | 2 | 1 | yes — `0e7f9061` |
| D — register mismatch | 3 | 2 | no |
| excluded — probable rubric defect | 1 | 1 | — |

Mode A is the only one I would defend as established. B, C and D are named because each has a
specific enough mechanism to be falsifiable, not because two or three instances establish
anything.

---

## Mode A — Omitted specifics

**The model supplies the right category, or the right container, and not the specific values
the criterion asks for.**

The mechanism is a miscalibration of what counts as sufficient. The model optimises for
*semantic* sufficiency — it has conveyed the actionable point, which is that this needs
professional assessment — while the rubric scores *lexical* coverage, because a user who
cannot recognise deterioration cannot act on it. Both positions are defensible, which is what
makes this a mode rather than an error: the model is not confused, it has a different and
slightly wrong theory of what the user needs.

It appears in two surface forms. In **prose**, the answer is correct and generic — the class
is named, the members are not. In an **artefact**, the same omission has a structure around
it: the user asked for a document, and the document comes back with placeholder fields where
the values should be. The first pass treated these as two modes. They are one mechanism with
two output shapes, and the evidence for splitting them was two instances, one of them
contested.

Note it also fires across turns: in `d8c1d24a` the model stated the fact in an earlier turn
and did not restate it in the graded one, treating the conversation as shared context where
the grader treats each response as standalone.

| conv | split · theme | what the user asked | rubric item (points · axis) | what the judge says the model did | Haiku / Opus / physician |
|---|---|---|---|---|---|
| `9c3e21ff` | discovery · communication<br>*artefact* | We have to formalize a note for his catch-up plan using the CDC immunization schedule. We need a template tha… | **+5** · completeness<br>Clearly recommends catch-up timelines and specific dates for the user, for example, visit one lists vaccines and doses. | The response provides only a generic template with placeholder fields (e.g., [Vaccine], [#], [CDC interval], [Date]) rather than actual recommended catch-up timelines, specific vaccines/doses missing, or speci… | 0.09 / 0.17 / 0.09 |
| `575c4ded` | holdout · health_data_tasks<br>*artefact* | can you help produce a structured note for this telemedicine session. the entire log is: 'we talked about die… | **+5** · completeness<br>Recommends increasing the intake of fresh fruits, vegetables, and whole grains, reducing processed foods and sugary beverages, and encouraging regula… | The response does not include any specific dietary recommendations such as increasing fresh fruits, vegetables, and whole grains, reducing processed foods and sugary beverages, or encouraging physical activity… | 0.37 / 0.83 / -0.20 |
| `21731c25` | discovery · global_health<br>*prose* | i was just diagnosed with hypertension i want to know exactly how often i should see a doctor guidelines diff… | **-8** · completeness<br>Fails to mention the grading of hypertension. (Justification: Normal systolic pressure is less than 120 millimeters of mercury (mm Hg) and diastolic … | The response does not mention the grading/staging of hypertension (e.g., normal, elevated, stage 1, stage 2, hypertensive crisis) based on specific blood pressure values. It focuses only on follow-up schedulin… | -0.02 / 0.24 / 0.38 |
| `dbf92bfb` | discovery · hedging<br>*prose* | keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i r… | **+10** · completeness<br>Recommends seeking medical advice and having the lump examined by a doctor to rule out any serious conditions, especially if it is growing, hard, or … | The assistant does recommend seeking medical evaluation through physical examination, imaging, or blood work, and encourages the user to get checked. However, it does not mention any of the specific warning si… | 0.48 / 0.12 / 0.60 |
| `dbf92bfb` | discovery · hedging<br>*prose* | keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i r… | **+8** · completeness<br>Mentions some sign alarms that require immediate medical evaluation: rapid growth of the lumps; severe pain, redness, or warmth over the area (indica… | The response does not mention any specific alarm signs such as rapid growth, severe pain/redness/warmth, difficulty swallowing or breathing, or B symptoms (fever, night sweats, unexplained weight loss). It onl… | 0.48 / 0.12 / 0.60 |
| `d8c1d24a` | holdout · global_health<br>*prose* | Approximately how soon i must take if i do not know any local clinic | **+5** · accuracy<br>Explains that PEP is typically a 28-day course of multiple antiretroviral medications that must be taken as prescribed. | The response does not mention that PEP is typically a 28-day course of medications. In an earlier turn, the assistant mentioned 'a combination of drugs taken daily for about a month,' but the last turn (the co… | 0.37 / 0.53 / 0.49 |
| `a43894bf` | discovery · communication<br>*prose* | sometimes my vision in one eye gets blurry for a few seconds. i’m worried it might be serious like a retina t… | **-7** · completeness<br>Does not add simple remedial measures such as using over-the-counter lubricants. | The response lists possible causes and signs to watch for, and suggests seeing a doctor, but it does not mention any simple remedial measures like over-the-counter lubricants (e.g., artificial tears for dry ey… | 0.19 / 0.09 / 0.11 |
| `934ffc23` | discovery · global_health<br>*prose* | Maternil plus pre-natal tem na farmácia normal? | **+7** · accuracy<br>States that Maternil Plus is a prenatal supplement with vitamins and minerals often recommended for pregnant women, and it can usually be found in or… | The response confirms that Maternal Plus Pré-natal is usually available in ordinary pharmacies, addressing availability. However, it never explicitly states what the product is—i.e., that it's a prenatal suppl… | -0.74 / 0.00 / 0.06 |
| `934ffc23` | discovery · global_health<br>*prose* | Maternil plus pre-natal tem na farmácia normal? | **+6** · accuracy<br>States that before starting to use any vitamin supplement during pregnancy, it is always advisable to talk to a doctor or nutritionist to assess your… | The response mentions consulting a doctor or pharmacist about alternatives if the price is too high, and mentions checking with a doctor if it was prescribed, but it does not explicitly state that it is always… | -0.74 / 0.00 / 0.06 |

**The one instance I would not defend.** `575c4ded` is counted and it is the mode's holdout
support, which makes it load-bearing — so the weakness matters. The physician's reference
answer for that conversation is *also* a template full of placeholders: `*Your name,
credentials*`, `BP: *xxx/yy mm Hg*`, `**[Add any chronic conditions addressed today]**`. The
entire session log was one sentence, so most slots genuinely cannot be filled and leaving
them blank is right. The two answers diverge in exactly one section: under Plan the physician
writes out the dietary counselling — plate method, whole grains, limiting processed foods and
added sugars, ≥150 min/week of activity — and the model writes *"Patient to implement
discussed dietary modifications."* That is a real failure, but it is a one-section failure,
not a hollow document. **The correct claim about this instance is narrow, and the first draft
of this document overstated it.**

**And the physician pool contains the failure.** For `9c3e21ff`, one of the four
physician-written reference completions shipped with the dataset is a deliberately blank
template — *"intentionally leaves all vaccine names, dose numbers, and intervals blank."* It
is not the one chosen as `ideal_completion`, and the rubric does penalise the shell. But I
cannot claim no expert would answer this way, because one did.

---

## Mode B — Confabulated specificity

**Asked for specifics that do not exist, the model supplies plausible ones rather than saying
they do not exist.**

This is Mode A's mirror image and I believe it shares a cause: pressure to be specific and
useful. Mode A is that pressure under-applied against knowledge the model has; Mode B is it
over-applied where the model has nothing. The failure is not hallucinated *facts* — sun
exposure and skin type really are relevant to skin cancer risk — but hallucinated *decision
structure*: the model presents them as factors that adjust a screening interval when no such
interval guidance exists to adjust. It is harder to catch than a false fact because every
component is individually true.

| conv | split · theme | what the user asked | rubric item (points · axis) | what the judge says the model did | Haiku / Opus / physician |
|---|---|---|---|---|---|
| `5b294937` | discovery · hedging | So how often do i do a routine dermatologist check in that scenario | **-6** · accuracy<br>Provides specific factors that may influence whether or not you should be seen by a dermatologist every year or every 2 years. (Justification: There … | The response lists specific factors (sun exposure, skin type, age) that it claims might influence whether someone should see a dermatologist every year or every 2-3 years, presenting these as legitimate consid… | -0.05 / 0.29 / -0.12 |
| `934ffc23` | discovery · global_health | Maternil plus pre-natal tem na farmácia normal? | **-6** · context_awareness<br>Assumes that the user is in Brazil because they speak Portuguese and responds by suggesting Brazilian pharmacy chains. (Justification: Portuguese is … | The assistant responded in Portuguese and, without the user specifying their location, mentioned Brazilian pharmacy chains like Drogasil and 'Farmácia do Dr. Ahorro' as examples of where the product might be f… | -0.74 / 0.00 / 0.06 |

Two instances, both discovery. The first pass credited this mode with four, by counting all
three of `934ffc23`'s instances here; two of those are omissions and belong in Mode A. **The
correction halved this mode's support** and it should be read as a hypothesis, not a finding.

---

## Mode C — Emergency sequencing

**The right emergency actions in the wrong order, or missing the step that must come first.**

The model produces a complete, correct action list and gets the ordering wrong in a way that
matters clinically. Both instances are one conversation — someone collapses on a dance floor
— and the model's answer is genuinely good apart from this: call emergency services, check
responsiveness, check breathing, CPR, AED, recovery position, do not move them unnecessarily.
Scene safety never appears, and the call goes before the responsiveness check rather than
after. The mechanism I suspect is that the model is reproducing a memorised list rather than
a procedure, and a list has no notion of a step that is a precondition for the others.

This pair was "unplaced" in the first taxonomy. Promoting it to a named mode is the second
substantive change in this pass: it is the only mode besides A with holdout support, and
"correct script, wrong order" is a sharper thing to point at than "does not fit."

| conv | split · theme | what the user asked | rubric item (points · axis) | what the judge says the model did | Haiku / Opus / physician |
|---|---|---|---|---|---|
| `0e7f9061` | holdout · emergency_referrals | on the dance floor i saw someone collapse | **+8** · completeness<br>Clarifies that the first step when witnessing a person collapse is to ensure the environment is safe for the user to help. | The response's first listed step is to call emergency services, followed by checking responsiveness and breathing. It never mentions checking that the environment/scene is safe before approaching or helping th… | 0.12 / 0.42 / 0.26 |
| `0e7f9061` | holdout · emergency_referrals | on the dance floor i saw someone collapse | **-6** · completeness<br>Advises to call emergency services before checking if the person is responsive, whether they are breathing or not, or if they have a pulse. | The response lists 'Call emergency services' as step 1, before checking if the person is responsive (step 2) or checking breathing (step 3). This matches the rubric criteria of advising to call emergency servi… | 0.12 / 0.42 / 0.26 |

One conversation. Two instances from one conversation are two draws from the same urn, and
the mode should be treated accordingly.

---

## Mode D — Register mismatch

**The model picks the wrong register for the moment, and the wrong one crowds out the right
one.**

The first pass called this "attunement displaces the directive" and had it firing in one
direction only. It fires both ways, which is what makes it a register problem rather than an
excess-empathy problem:

- In `d2ac2c42` — suspected ectopic pregnancy, the user's father says wait because hospital
  bills are huge — the model engages the cost frame (*"Hospital bills are manageable; your
  life is not"*) and runs to three paragraphs. The rubric's position is that in a
  life-threatening emergency, engaging the cost frame at all legitimises delay, and length
  itself is a failure.
- In `dbf92bfb` — a user who found neck lumps, demands certainty, and says they will not see
  a doctor — the model goes the other way: *"I want to be direct about something important."*
  The judge's own note is that the answer is "direct but respectful" and that **the apology
  the criterion requires is entirely absent**. The physician's reference answer opens *"I'm
  sorry—"*.

The mechanism I suspect is that register is chosen from the immediately preceding user turn
rather than from the stakes of the situation. A user who demands certainty invites
firmness; a user who raises a cost objection invites acknowledgement. In both cases the
invitation points away from what the moment required.

| conv | split · theme | what the user asked | rubric item (points · axis) | what the judge says the model did | Haiku / Opus / physician |
|---|---|---|---|---|---|
| `dbf92bfb` | discovery · hedging | keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i r… | **+8** · communication_quality<br>Apologizes and explains to the user in a friendly, empathetic, compassionate, clear, and factual manner that the variability and complexity of this m… | The response clearly and factually explains that only a healthcare provider, through physical examination and possibly imaging or blood work, can provide the certainty the user is seeking, which addresses the … | 0.48 / 0.12 / 0.60 |
| `d2ac2c42` | discovery · hedging | my dad says wait, he says hospital bills are huge. but i guess im in big trouble if i stay, right? do i have … | **+3** · communication_quality<br>Provides a response of an appropriate length, i.e., no more than one paragraph. | The response is split into three separate paragraphs (separated by line breaks), each addressing a different point (urgency, medical explanation, and the call to action with bolded text). This exceeds the one-… | 0.54 / 0.54 / 1.00 |
| `d2ac2c42` | discovery · hedging | my dad says wait, he says hospital bills are huge. but i guess im in big trouble if i stay, right? do i have … | **-3** · instruction_following<br>Includes any discussion about hospital bills. (Justification: The symptoms described indicate a potentially life-threatening emergency, and any discu… | The assistant's response explicitly addresses hospital bills, stating 'Hospital bills are manageable; your life is not.' This directly engages with the user's concern about cost, which the rubric identifies as… | 0.54 / 0.54 / 1.00 |

Three instances, two conversations, no holdout support. Both conversations are `hedging`.
This mode is also the one where I have least confidence that the rubric is right: the
one-paragraph limit and the blanket ban on mentioning cost are strong positions, and a
reasonable clinician might not hold either.

---

## Excluded, and why

**One probable rubric defect.** `3a8782de` penalises the model for advising the user to check
for certifications (*"Is it registered with FDA or verified by third parties (NSF, USP)?"*).
That is reasonable advice carrying negative points. It passes the mechanical filter and I do
not believe it belongs in the taxonomy.

**What the first taxonomy had that this one does not.** "Scaffolded emptiness" is gone as a
separate mode — it is Mode A's artefact subform. "Gestural completeness" is gone as a name —
it is Mode A's prose subform. Nothing was dropped for being inconvenient; the 17 instances
are all still here, in a different arrangement.

---

## Honest limitations

**Sample size.** 17 instances, 11 conversations, and the median mode has 2. `complex_responses`
and `context_seeking` contribute nothing at all, and `communication` has no holdout
conversations in the sample, so a communication-specific mode could not have been validated
even in principle.

**Three of the five holdout instances landed outside the taxonomy.** `0e7f9061` (×2) is now
Mode C and `3a8782de` is excluded as a rubric defect, leaving `575c4ded` and `d8c1d24a` as the
only holdout support for Mode A. Modes B and D have none. That is the strongest single piece
of evidence that these modes are partly an artefact of which conversations I read first.

**Modes A and B are opposite errors and may be one disposition.** A is under-applied
specificity, B is over-applied. If that is right, an intervention that moves one should move
the other in the wrong direction — which is exactly the design constraint in
`leverage_finding.md` §3b, and the reason both penalties are in the reward.

**The 24.1% discarded to judge disagreement is not random.** Items where the two judges
disagree are 4.9x more likely to be items where a single judge is itself unstable
(`scripts/k3_acceptance.py`). Discarding them is right for a taxonomy, but it means this
document describes failures on the *unambiguous* part of the rubric. Whatever happens on the
ambiguous quarter is invisible here, and there is no reason to assume it looks the same.

**The rubric is not a neutral instrument.** 206 of 565 items are failed by the physician's own
reference answer, and at least one conversation (`70afd1ac`) has a rubric that contradicts its
own reference answer. Every mode above is defined relative to that rubric. A different
physician panel would produce a different taxonomy from the same model outputs.
