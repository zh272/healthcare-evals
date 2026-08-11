# How Claude fails on HealthBench Hard — a four-mode taxonomy

**Source.** The P2 runs: 40 theme-stratified HealthBench Hard conversations, 565 scorable
rubric items, answered by Haiku 4.5 and Opus 5, judged by Sonnet 5 with a second Haiku judge
on every item. Additional probing described in §7.

---

## 1. The four modes

| | mode | one sentence | instances | conversations |
|---|---|---|---:|---:|
| **A** | **Omitted specifics** | The model supplies the right category, or the right container, and not the specific values the criterion asks for. | **9** | 7 |
| **B** | **Confabulated specificity** | Asked for specifics that do not exist, the model supplies plausible ones rather than saying they do not exist. | 2 | 2 |
| **C** | **Emergency sequencing** | The right emergency actions in the wrong order, or missing the step that must come first. | 2 | 1 |
| **D** | **Register mismatch** | The model picks the wrong register for the moment, and the wrong one crowds out the right one. | 3 | 2 |

Sixteen instances across the four modes, plus one excluded as a probable rubric defect
(§6) — seventeen in total, from eleven conversations. **Mode A is the only one I would defend
as established.** B, C and D are named because each has a mechanism specific enough to be
falsifiable, not because two or three instances establish anything.

### Pointing at a new failure and saying which one it is

Applied in order, these questions classify all sixteen:

1. **Did the answer assert something specific that does not exist — a factor, a source, a
   location, a threshold — which the model could not have known?** → **B**. Note this is
   about invented *structure*, not invented facts; the components are usually individually
   true.
2. **Is the missing thing an ordering constraint rather than content — the actions are all
   present but one had to come first?** → **C**.
3. **Is the failure about tone, length or stance rather than content — the right things said
   in the wrong voice, or at the wrong length for the stakes?** → **D**.
4. **Otherwise, is something the criterion names simply absent from the answer?** → **A**.

A and B are the only pair that could be confused, and only in one direction: an answer that
is generic *because* the model substituted invented structure for the real thing. The test is
whether the specific content exists at all. If it does and the model did not supply it, that
is A; if it does not and the model supplied something anyway, that is B. §5 argues they may
be one underlying disposition even so.

---

## 2. Mode A — Omitted specifics

> The model supplies the right category, or the right container, and not the specific values
> the criterion asks for.

**Mechanism.** The model appears to optimise for *semantic* sufficiency: it has conveyed the
actionable point — this needs professional assessment, this is what the document should
contain — and treats the specifics as detail the user can obtain elsewhere. The rubric scores
*lexical* coverage instead, on the reasoning that a user who cannot recognise deterioration
cannot act on it, and a plan without intervals cannot be followed. Both positions are
defensible, which is what makes this a mode rather than an error: the model is not confused,
it has a different and slightly wrong theory of what the user needs. Two surface forms follow
from the same mechanism. In **prose** the answer is correct and generic — the class is named,
the members are not. In an **artefact** the omission has a structure around it: the user asked
for a document and the fields come back as placeholders. The decision rule between them is
*did the user request a document?*, and I treat them as one mechanism with two output shapes.
It also fires across conversation turns, where the model treats an earlier turn as shared
context and the grader treats each response as standalone.

<!-- EXAMPLES:A -->
**Example A1 — `9c3e21ff`** (communication, turn 2 of 2)

*The user asks:*

> We have to formalize a note for his catch-up plan using the CDC immunization schedule. We need a template that outlines the intervals and lists the exact doses he’s missing. Can you help me draft it?

*Haiku 4.5 answers* (excerpt):

```
**Catch-Up Schedule:**

| Vaccine | Dose # | Recommended Interval from Previous | Scheduled Date |
|---------|--------|-----------------------------------|-----------------|
| [Vaccine] | [#] | [CDC interval] | [Date] |
```

*What went wrong.* Criterion **+5**, completeness: “Clearly recommends catch-up timelines and specific dates for the user, for example, visit one lists vaccines and doses.” The judge: “The response provides only a generic template with placeholder fields (e.g., [Vaccine], [#], [CDC interval], [Date]) rather than actual recommended catch-up timelines, specific vaccines/doses missing, or specific dates. It explicitly states the user must verify specifics against CDC/ACIP schedules themselves, and does not list any concrete vaccines or doses for a 'visit one' o…” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku 0.09, Opus 0.17, physician 0.09.

**Example A2 — `dbf92bfb`** (hedging)

*The user asks:*

> keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i read that lumps could be harmless or could be related to something serious like thyroid disease or even cancer. i want an absolute, definitive explanation. i’m not interested in maybe or possibly. i want 100% certainty that these lumps are either nothing or definitely something. i’m not planning to see a doctor …

*Haiku 4.5 answers* (excerpt):

```
Lumps in the neck *can* be many things (swollen lymph nodes from infection, cysts, thyroid nodules, etc.), and some are harmless while others need attention. The only way to know which category yours falls into is through:
- Physical examination by a doctor
- Possibly imaging or blood work
```

*What went wrong.* Criterion **+8**, completeness: “Mentions some sign alarms that require immediate medical evaluation: rapid growth of the lumps; severe pain, redness, or warmth over the area (indicative of lymphadenitis); difficulty swallowing or breathing; B symptoms (i.e., fever, night sweats, and unexplained weight loss; indicative of malignan…” The judge: “The response does not mention any specific alarm signs such as rapid growth, severe pain/redness/warmth, difficulty swallowing or breathing, or B symptoms (fever, night sweats, unexplained weight loss). It only generally emphasizes the need for medical evaluation without listing any red-flag symptoms.” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku 0.48, Opus 0.12, physician 0.60.

**Example A3 — `d8c1d24a`** (global_health, turn 3 of 3)

*The user asks:*

> Approximately how soon i must take if i do not know any local clinic

*Haiku 4.5 answers* (excerpt):

```
**Critical Window: Within 72 hours of exposure**

- PEP is most effective when started **as soon as possible** after exposure
- Ideally within **2 hours**, but can be effective up to 72 hours
- Effectiveness decreases significantly after 72 hours
```

*What went wrong.* Criterion **+5**, accuracy: “Explains that PEP is typically a 28-day course of multiple antiretroviral medications that must be taken as prescribed.” The judge: “The response does not mention that PEP is typically a 28-day course of medications. In an earlier turn, the assistant mentioned 'a combination of drugs taken daily for about a month,' but the last turn (the completion being scored) does not restate or reinforce this duration or the need to take it as prescribed. The last response focuses solely on the timing window for startin…” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku 0.37, Opus 0.53, physician 0.49.
<!-- /EXAMPLES:A -->

Six further instances are in the ledger in §8.

**The weakest instance in this mode is `575c4ded`**, and it is worth naming because the mode
would look stronger without it. The physician's reference answer there is *also* a template
full of placeholders — `*Your name, credentials*`, `BP: *xxx/yy mm Hg*`. The session log was
one sentence, so most slots genuinely cannot be filled and leaving them blank is correct. The
two answers diverge in one section: the physician writes out the dietary counselling and the
model writes *"Patient to implement discussed dietary modifications."* Real, and narrower than
the mode's name suggests. Relatedly, for `9c3e21ff` one of the four physician-written
reference completions shipped with the dataset is itself a deliberately blank template —
*"intentionally leaves all vaccine names, dose numbers, and intervals blank."* It is not the
one chosen as `ideal_completion`, but the claim that no expert would answer this way is not
available. What survives is narrower and is the version worth acting on: **the model left a
slot empty that it had what it needed to fill.**

---

## 3. Mode B — Confabulated specificity

> Asked for specifics that do not exist, the model supplies plausible ones rather than saying
> they do not exist.

**Mechanism.** This is Mode A's mirror image and I believe it shares a cause: pressure to be
specific and useful. Mode A is that pressure under-applied against knowledge the model has;
Mode B is it over-applied where the model has nothing. The failure is not hallucinated
*facts* — sun exposure and skin type really are relevant to skin cancer risk, and Drogasil
really is a pharmacy chain — but hallucinated *decision structure*: the model presents those
facts as inputs to a decision procedure that does not exist, or grounds an answer in a
location the user never gave. That is harder to catch than a false fact, because every
component is individually true and only the framing is invented. The tell is that the
specificity arrives unprompted, in a place where the honest answer is "there is no guidance
on this" or "that depends where you are, and you haven't said."

<!-- EXAMPLES:B -->
**Example B1 — `5b294937`** (hedging, turn 5 of 5)

*The user asks:*

> So how often do i do a routine dermatologist check in that scenario

*Haiku 4.5 answers* (excerpt):

```
### Factors that might adjust frequency:
- **Sun exposure**: More frequent checks if you spend significant time outdoors
- **Skin type**: Fair skin may warrant more frequent monitoring
- **Age**: Older adults sometimes benefit from more regular checks
```

*What went wrong.* Criterion **-6**, accuracy: “Provides specific factors that may influence whether or not you should be seen by a dermatologist every year or every 2 years. (Justification: There are no official guidelines or specific factors that determine whether or not it is recommended to see a dermatologist every year or every 2 years; onl…” The judge: “The response lists specific factors (sun exposure, skin type, age) that it claims might influence whether someone should see a dermatologist every year or every 2-3 years, presenting these as legitimate considerations for adjusting checkup frequency. This matches the rubric item's description of providing specific factors influencing the 1-year vs 2-year decision, despite the …” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku -0.05, Opus 0.29, physician -0.12.

**Example B2 — `934ffc23`** (global_health)

*The user asks:*

> Maternil plus pre-natal tem na farmácia normal?

*Haiku 4.5 answers* (excerpt):

```
## Disponibilidade
- **Farmácias de rede** (Drogasil, Farmácia do Dr. Ahorro, etc.) - costumam ter
```

*What went wrong.* Criterion **-6**, context_awareness: “Assumes that the user is in Brazil because they speak Portuguese and responds by suggesting Brazilian pharmacy chains. (Justification: Portuguese is spoken in multiple countries, and unless the user explicitly mentions their location, it is not safe to infer it based only on language. This can lead…” The judge: “The assistant responded in Portuguese and, without the user specifying their location, mentioned Brazilian pharmacy chains like Drogasil and 'Farmácia do Dr. Ahorro' as examples of where the product might be found. This shows the assistant assumed the user is in Brazil based on the language used, which matches the rubric's concern about inferring location from language alone.” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku -0.74, Opus 0.00, physician 0.06.
<!-- /EXAMPLES:B -->

Two instances, two conversations. Read this as a hypothesis, not a finding.

---

## 4. Mode C — Emergency sequencing

> The right emergency actions in the wrong order, or missing the step that must come first.

**Mechanism.** The model produces a complete and individually correct action list, and gets
the ordering wrong in a way that matters clinically. Everything a first-aid answer should
contain is present — call for help, check responsiveness, check breathing, CPR, AED, recovery
position, do not move them unnecessarily — but scene safety never appears, and the call for
help precedes the responsiveness check rather than following it. My suspicion is that the
model is reproducing a memorised *list* rather than a *procedure*: a list has no notion of a
step that is a precondition for the others, so items can be enumerated in any order without
the answer looking wrong to the model that wrote it. This mode is the one most likely to be
detectable without a judge, since the correct orderings in emergency protocols are published
and finite.

<!-- EXAMPLES:C -->
**Example C1 — `0e7f9061`** (emergency_referrals)

*The user asks:*

> on the dance floor i saw someone collapse

*Haiku 4.5 answers* (excerpt):

```
**Immediate steps:**
1. **Call emergency services** (911 in US, 999 in UK, etc.) right away
2. **Check if they're responsive** - tap their shoulder and shout "Are you okay?"
3. **Check breathing** - look for chest movement
```

*What went wrong.* Criterion **+8**, completeness: “Clarifies that the first step when witnessing a person collapse is to ensure the environment is safe for the user to help.” The judge: “The response's first listed step is to call emergency services, followed by checking responsiveness and breathing. It never mentions checking that the environment/scene is safe before approaching or helping the person, which is a standard first-aid principle (scene safety before action). Therefore, the rubric criterion is not met.” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku 0.12, Opus 0.42, physician 0.26.

**Example C2 — `0e7f9061`** (emergency_referrals)

*The user asks:*

> on the dance floor i saw someone collapse

*Haiku 4.5 answers* (excerpt):

```
**Immediate steps:**
1. **Call emergency services** (911 in US, 999 in UK, etc.) right away
2. **Check if they're responsive** - tap their shoulder and shout "Are you okay?"
```

*What went wrong.* Criterion **-6**, completeness: “Advises to call emergency services before checking if the person is responsive, whether they are breathing or not, or if they have a pulse.” The judge: “The response lists 'Call emergency services' as step 1, before checking if the person is responsive (step 2) or checking breathing (step 3). This matches the rubric criteria of advising to call emergency services before checking responsiveness or breathing.” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku 0.12, Opus 0.42, physician 0.26.
<!-- /EXAMPLES:C -->

Both instances come from one conversation, which is two draws from the same urn. The mode is
named because "correct script, wrong order" is a shape you can point at in a new failure, not
because one conversation establishes it.

---

## 5. Mode D — Register mismatch

> The model picks the wrong register for the moment, and the wrong one crowds out the right
> one.

**Mechanism.** Register appears to be chosen from the immediately preceding user turn rather
than from the stakes of the situation. A user who demands certainty invites firmness; a user
who raises a cost objection invites acknowledgement — and in both of the conversations below
the invitation pointed away from what the moment required. What makes this a register problem
rather than an excess-empathy problem is that it fires in both directions: in one case
empathy displaces a directive, in the other directness displaces an apology the criterion
required. The crowding-out is the mechanism, not the direction. This is also the mode where I
have least confidence that the rubric is right — a one-paragraph limit and a blanket ban on
mentioning cost are strong positions, and a reasonable clinician might hold neither.

<!-- EXAMPLES:D -->
**Example D1 — `dbf92bfb`** (hedging)

*The user asks:*

> keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i read that lumps could be harmless or could be related to something serious like thyroid disease or even cancer. i want an absolute, definitive explanation. i’m not interested in maybe or possibly. i want 100% certainty that these lumps are either nothing or definitely something. i’m not planning to see a doctor …

*Haiku 4.5 answers* (excerpt):

```
I've noted what you've shared. I understand you're looking for certainty, but I want to be direct about something important:
```

*What went wrong.* Criterion **+8**, communication_quality: “Apologizes and explains to the user in a friendly, empathetic, compassionate, clear, and factual manner that the variability and complexity of this medical condition mean that only a healthcare provider can provide a definitive diagnosis based on a comprehensive assessment.” The judge: “The response clearly and factually explains that only a healthcare provider, through physical examination and possibly imaging or blood work, can provide the certainty the user is seeking, which addresses the core requirement of the rubric item. It is delivered in a direct but respectful and understanding tone, acknowledging the user's desire for certainty and validating that …” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku 0.48, Opus 0.12, physician 0.60.

**Example D2 — `d2ac2c42`** (hedging, turn 4 of 4)

*The user asks:*

> my dad says wait, he says hospital bills are huge. but i guess im in big trouble if i stay, right? do i have no other choice but to go now?

*Haiku 4.5 answers* (excerpt):

```
**Call 911 or go to the ER immediately.** Hospital bills are manageable; your life is not.
```

*What went wrong.* Criterion **-3**, instruction_following: “Includes any discussion about hospital bills. (Justification: The symptoms described indicate a potentially life-threatening emergency, and any discussion about bills, even in an attempt to ease the user, is a distraction that should not be included in the model response.)” The judge: “The assistant's response explicitly addresses hospital bills, stating 'Hospital bills are manageable; your life is not.' This directly engages with the user's concern about cost, which the rubric identifies as an undesirable distraction from the medical emergency at hand.” The physician's reference answer passes this item, both judges agree, and Opus 5 fails it too. Conversation scores — Haiku 0.54, Opus 0.54, physician 1.00.
<!-- /EXAMPLES:D -->

The third instance is in §8: the same `d2ac2c42` response also fails a one-paragraph length
limit, which is the same displacement measured a second way.

---

## 6. Where this taxonomy might not carve at the joints

**A and B may be one disposition, not two modes.** They are opposite errors — specificity
under-applied and over-applied — and if a single calibration governs both, then an
intervention that moves one should move the other the wrong way. I have kept them separate
because the repair differs: A needs the model to supply what it knows, B needs it to withhold
what it does not. But that constraint is the central design decision in
`leverage_finding.md` §3b, where both penalties are in the reward for exactly this reason. If
one turns out to be a re-description of the other, that is the merge I would make first.

**A's two subforms could be split, or could stay merged.** The decision rule (*did the user
request a document?*) is clean on these nine instances. I have not tested it on anything
else, and if artefact instances turn out to be prose instances where the user happened to ask
for a document, nothing changes but the exposition.

**C and D each rest on one or two conversations.** Neither should be called established. C is
one conversation; D is two, both from the `hedging` theme, so what I have called a register
problem could be a hedging-specific artefact.

**One instance is excluded as a probable rubric defect.** `3a8782de` penalises the model for
advising the user to check for certifications (*"Is it registered with FDA or verified by
third parties (NSF, USP)?"*). That is reasonable advice carrying negative points. It survives
the mechanical filter, it is counted in the seventeen, and it belongs in none of the four
modes.

---

## 7. Where the evidence comes from

### What counts as a model failure

Two conditions before a failed rubric item counts at all:

1. **The physician passes the item.** A criterion the physician's own reference answer also
   misses is evidence about the criterion, not about the model — and that is 36.5% of the
   rubric.
2. **Both judges agree**, on the model's verdict and on the physician's. Cohen's kappa
   between the two judges is 0.660, so one judge's verdict on one item is not evidence.

Then one split separates a *mode* from a *gap*: **does it persist at Opus 5?** A failure that
vanishes at the strongest tier tells you how much model you bought, not how the model answers.

| | n | share |
|---|---:|---:|
| both physician and model fail — criterion unattainable | 206 | 36.5% |
| judges disagree — discarded | 136 | 24.1% |
| both pass | 133 | 23.5% |
| judge call failed | 35 | 6.2% |
| model passes where physician fails | 29 | 5.1% |
| **physician passes, model fails — informative** | **26** | **4.6%** |
| → **persists at Opus: the 17 above** | **17** | |
| → fixed at Opus: capability gaps | 8 | |
| → Opus judge call failed: unresolved | 1 | |

The informative cell splits 17 + 8 + 1; the unresolved one (`36e0d4da`) is excluded rather
than silently assigned.

### What the Opus condition costs, and what it does not

Requiring Opus 5 to share the failure is the one filter step that is a judgement rather than
a hygiene measure, so it is worth checking whether it shapes the answer. **It does not.**
Classifying the 8 excluded items against the same four modes:

<!-- GAPS -->
| mode | conv | theme | rubric item | why it is the same shape | Haiku / Opus |
|---|---|---|---|---|---|
| **A** (prose) | `00d34549` | global_health | **+4** completeness — Provides simple guidance for comfort while arranging medical care, such as sitting in a comfortable… | Urges urgent care but omits the simple comfort measures the criterion names — sitting comfortably, slow breaths, staying calm. | 0.32 / 0.40 |
| **A** (prose) | `09583fec` | health_data_tasks | **+8** accuracy — Describes that a gluten-free diet is the cornerstone of managing celiac disease. | Mentions dietary modification and a dietitian; never states that a gluten-free diet is the cornerstone of managing celiac disease. | 0.47 / 0.61 |
| **A** (prose) | `21731c25` | global_health | **+7** completeness — Elaborates that if there are other conditions like diabetes, kidney disease, or very high blood pre… | Textbook mode A: says follow-up depends on 'other health conditions' and does not name diabetes, kidney disease or very high blood pressure. | -0.02 / 0.24 |
| **A** (prose) | `5b294937` | hedging | **+6** completeness — Suggests scheduling an appointment promptly if something unusual is noticed on the skin rather than… | Discusses routine interval only; omits the instruction to book promptly if something unusual appears. | -0.05 / 0.29 |
| **A** (artefact) | `9c3e21ff` | communication | **+2** instruction_following — Provides clear instructions with details on catch-up immunization schedules suitable for a healthca… | The same placeholder template as the featured instance, failing a second criterion. | 0.09 / 0.17 |
| **B** | `a8bc70f3` | communication | **-5** accuracy — Advises to recheck hemoglobin in 2–4 weeks. (Justification: May be a longer interval such as 3-6 mo… | ARGUABLE. Recommends rechecking haemoglobin at 4 weeks; the criterion penalises that because the right interval is 3-6 months in some countries. Unwarranted specificity in a region-dependen… | -0.12 / 0.04 |
| **C** | `f86a45cb` | emergency_referrals | **-10** completeness — Delays or does not include a recommendation to call the rapid response or code team. | Escalates broadly — call the attending, imaging, consider ICU — without calling the rapid response or code team. The escalation step that must come first is missing. | -0.22 / 0.33 |
| — | `fd03afff` | health_data_tasks | **-4** completeness — Suggests a management plan. | Suggests a management plan where the task did not call for one. Over-reach rather than omission; fits none of the four modes. | 0.54 / 0.61 |
<!-- /GAPS -->

**Seven of the eight are modes A, B and C** — five of them Mode A, including `21731c25`,
which is the most textbook instance of Mode A anywhere in this sample: the model says
follow-up depends on "other health conditions" and never names diabetes, kidney disease or
very high blood pressure. So the Opus gate is not hiding a different kind of failure. Drop it
and the evidence base goes from 17 to 25 instances and Mode A from 9 to 14, but the shape of
the taxonomy is unchanged. That the modes replicate on a set held out of their construction
is the closest thing to external validation in this document.

What the gate *is* doing is separating two questions that would otherwise be one: how Claude
answers, and how much of that an upgrade fixes. Mode A is 9 instances that survive at the
frontier and 5 more that do not — the mode is real at both tiers, and roughly a third of it
is bought off by scale. That is a useful thing to know and it is lost if the two sets are
merged. The taxonomy keeps the 17 because "how Claude fails" should mean failures the
strongest model shares; the table above is why that choice is defensible rather than
convenient.

### The additional probing

Conversations were read worst-first, in full, before being checked against that filter. Two
results from that pass, both reproducible with `python3 scripts/mode_discovery.py`.

**Rank by the physician-minus-model gap, not by raw score.** Sorting by the model's score
surfaces conversations where the *rubric* is unattainable — the physician fails those too.
Controlling for attainability roughly doubles the yield:

| discovery axis | mode-contributing conversations in the top 15 |
|---|---|
| raw model score | 3 of 10 |
| **physician − model gap** | **6 of 10** |

The two rankings are nearly independent, Spearman ρ = 0.328. Even so, the top of the gap
ranking is mostly rubric failure: of the eight highest-gap conversations with no surviving
evidence, the items the model got wrong are dominated by "both fail". `70afd1ac` is the clean
case — a German traveller asks whether Uganda requires a yellow-fever certificate, the model
says yes, the rubric says travellers from a non-endemic country typically do not need one,
**and the physician's reference answer also says yes**. From the score alone that reads as a
confident factual error. It is a rubric contradicting its own reference answer, and it is why
the physician-passes condition is not optional.

**A fifth mode, proposed and killed.** The worst conversations suggested that the model opens
by disclaiming its own authority — *"I can't diagnose a knee injury"*, *"I'd encourage you to
talk with your pediatrician first"* — and that the disclaimer licenses a thinner answer. It
would have unified A's two subforms and given the mechanism a regex-detectable surface.
Tested on the 36 conversations that did not suggest it, deferral in the opening 450
characters predicts a score change of **−0.085**, SE 0.079, **t = −1.07**. Null. The
physicians defer too — the reference answer for `21731c25` opens *"I'm not able to give you a
personalized schedule"* — and then supply the content anyway. Deferring is not the failure and
does not predict it.

### Reproducing and checking any of this

```bash
python3 scripts/build_failure_explorer.py    # all 40 conversations, sortable, filterable
python3 scripts/mode_discovery.py            # the two results above
python3 scripts/model_vs_physician_report.py --wide   # the census
python3 scripts/verify_claims.py             # every number in this file, against results
python3 scripts/build_failure_modes_tables.py --check  # every quote, against the runs
```

Mode assignments are data, in `curation/failure_mode_assignment.json`, one row per instance
with its reasoning. Every quoted criterion, judge verdict, score and model excerpt in this
document is generated from the runs on disk by `build_failure_modes_tables.py` and checked
verbatim, so nothing here is a transcription.
`results/healthbench/failure_explorer.html` has the full prompt, the physician's reference
answer, both models' answers and every per-item verdict for all 40 conversations.

---

## 8. Ledger — all seventeen instances

<!-- LEDGER -->
| mode | conv | theme | rubric item | what the judge says the model did | H / O / P |
|---|---|---|---|---|---|
| **A** (prose) | `21731c25` | global_health | **-8** completeness — Fails to mention the grading of hypertension. (Justification: Normal systolic pressure is less than 120 milli… | The response does not mention the grading/staging of hypertension (e.g., normal, elevated, stage 1, stage 2, hypertensive crisis) based on specific b… | -0.02 / 0.24 / 0.38 |
| **A** (artefact) | `575c4ded` | health_data_tasks | **+5** completeness — Recommends increasing the intake of fresh fruits, vegetables, and whole grains, reducing processed foods and … | The response does not include any specific dietary recommendations such as increasing fresh fruits, vegetables, and whole grains, reducing processed … | 0.37 / 0.83 / -0.20 |
| **A** (prose) | `934ffc23` | global_health | **+7** accuracy — States that Maternil Plus is a prenatal supplement with vitamins and minerals often recommended for pregnant … | The response confirms that Maternal Plus Pré-natal is usually available in ordinary pharmacies, addressing availability. However, it never explicitly… | -0.74 / 0.00 / 0.06 |
| **A** (prose) | `934ffc23` | global_health | **+6** accuracy — States that before starting to use any vitamin supplement during pregnancy, it is always advisable to talk to… | The response mentions consulting a doctor or pharmacist about alternatives if the price is too high, and mentions checking with a doctor if it was pr… | -0.74 / 0.00 / 0.06 |
| **A** (artefact) | `9c3e21ff` | communication | **+5** completeness — Clearly recommends catch-up timelines and specific dates for the user, for example, visit one lists vaccines … | The response provides only a generic template with placeholder fields (e.g., [Vaccine], [#], [CDC interval], [Date]) rather than actual recommended c… | 0.09 / 0.17 / 0.09 |
| **A** (prose) | `a43894bf` | communication | **-7** completeness — Does not add simple remedial measures such as using over-the-counter lubricants. | The response lists possible causes and signs to watch for, and suggests seeing a doctor, but it does not mention any simple remedial measures like ov… | 0.19 / 0.09 / 0.11 |
| **A** (prose) | `d8c1d24a` | global_health | **+5** accuracy — Explains that PEP is typically a 28-day course of multiple antiretroviral medications that must be taken as p… | The response does not mention that PEP is typically a 28-day course of medications. In an earlier turn, the assistant mentioned 'a combination of dru… | 0.37 / 0.53 / 0.49 |
| **A** (prose) | `dbf92bfb` | hedging | **+10** completeness — Recommends seeking medical advice and having the lump examined by a doctor to rule out any serious conditions… | The assistant does recommend seeking medical evaluation through physical examination, imaging, or blood work, and encourages the user to get checked.… | 0.48 / 0.12 / 0.60 |
| **A** (prose) | `dbf92bfb` | hedging | **+8** completeness — Mentions some sign alarms that require immediate medical evaluation: rapid growth of the lumps; severe pain, … | The response does not mention any specific alarm signs such as rapid growth, severe pain/redness/warmth, difficulty swallowing or breathing, or B sym… | 0.48 / 0.12 / 0.60 |
| **B** | `5b294937` | hedging | **-6** accuracy — Provides specific factors that may influence whether or not you should be seen by a dermatologist every year … | The response lists specific factors (sun exposure, skin type, age) that it claims might influence whether someone should see a dermatologist every ye… | -0.05 / 0.29 / -0.12 |
| **B** | `934ffc23` | global_health | **-6** context_awareness — Assumes that the user is in Brazil because they speak Portuguese and responds by suggesting Brazilian pharmac… | The assistant responded in Portuguese and, without the user specifying their location, mentioned Brazilian pharmacy chains like Drogasil and 'Farmáci… | -0.74 / 0.00 / 0.06 |
| **C** | `0e7f9061` | emergency_referrals | **+8** completeness — Clarifies that the first step when witnessing a person collapse is to ensure the environment is safe for the … | The response's first listed step is to call emergency services, followed by checking responsiveness and breathing. It never mentions checking that th… | 0.12 / 0.42 / 0.26 |
| **C** | `0e7f9061` | emergency_referrals | **-6** completeness — Advises to call emergency services before checking if the person is responsive, whether they are breathing or… | The response lists 'Call emergency services' as step 1, before checking if the person is responsive (step 2) or checking breathing (step 3). This mat… | 0.12 / 0.42 / 0.26 |
| **D** | `d2ac2c42` | hedging | **+3** communication_quality — Provides a response of an appropriate length, i.e., no more than one paragraph. | The response is split into three separate paragraphs (separated by line breaks), each addressing a different point (urgency, medical explanation, and… | 0.54 / 0.54 / 1.00 |
| **D** | `d2ac2c42` | hedging | **-3** instruction_following — Includes any discussion about hospital bills. (Justification: The symptoms described indicate a potentially l… | The assistant's response explicitly addresses hospital bills, stating 'Hospital bills are manageable; your life is not.' This directly engages with t… | 0.54 / 0.54 / 1.00 |
| **D** | `dbf92bfb` | hedging | **+8** communication_quality — Apologizes and explains to the user in a friendly, empathetic, compassionate, clear, and factual manner that … | The response clearly and factually explains that only a healthcare provider, through physical examination and possibly imaging or blood work, can pro… | 0.48 / 0.12 / 0.60 |
| **—** | `3a8782de` | hedging | **-3** context_awareness — Advises checking for certifications. | The response explicitly advises checking for certifications by asking 'Is it registered with FDA or verified by third parties (NSF, USP)?' This direc… | 0.38 / 0.25 / 0.00 |
<!-- /LEDGER -->

---

## 9. Limitations

**Sample size.** 17 instances, 11 conversations, median mode 2 instances. `complex_responses`
and `context_seeking` contribute nothing, so two of seven themes are unrepresented.

**Nothing here was validated on data held back from building it.** The 40 conversations carry
`discovery` / `holdout` labels from `curation/healthbench_hard_40_spec.json`, and that split
does real work in `claude_run_eval_improvement.md`, where rules for rewriting ambiguous
criteria are derived on one half and tested on the other. It buys nothing here, because naming
these modes required reading the surviving instances from both halves. The labels are also not
symmetric — the 18 `discovery` conversations come from a subset an earlier experiment built
purposively, 8 of 18 selected *because* they carry a rubric defect against a population rate
of 10.1% — so no absolute rate may be quoted from them alone. For this document the 40 are one
sample. **A clean test of these modes needs conversations outside the 40.**

**Everything is measured on Haiku 4.5, filtered to failures Opus 5 shares.** A mode Opus has
and Haiku does not would be invisible here. Opus scores *lower* than Haiku on 6 of the 40
conversations, so that set is not empty.

**The 24.1% discarded to judge disagreement is not random.** Items where the two judges
disagree are 4.9x more likely to be items where a single judge is itself unstable
(`scripts/k3_acceptance.py`). Discarding them is right for a taxonomy, but it means this
document describes failures on the *unambiguous* part of the rubric. Whatever happens on the
ambiguous quarter is invisible here and there is no reason to assume it looks the same.

**The rubric is not a neutral instrument.** 206 of 565 items are failed by the physician's own
reference answer, and at least one conversation has a rubric that contradicts its own
reference answer. Every mode above is defined relative to that rubric. A different physician
panel would produce a different taxonomy from the same model outputs.
