# How Claude fails on HealthBench Hard — a four-mode taxonomy

**Source data.** 40 theme-stratified conversations, 565 scorable rubric items, Haiku 4.5 and
Opus 5 responses, judged by Sonnet 5 and cross-checked against a Haiku judge.

```bash
python3 scripts/build_failure_explorer.py   # the interactive view, all 40 conversations
python3 scripts/mode_discovery.py           # how the modes were found
python3 scripts/model_vs_physician_report.py --wide   # the item census
```

`results/healthbench/failure_explorer.html` has everything below in full — prompt, physician
reference answer, both model answers, per-item verdicts from both judges — sortable and
filterable. Mode assignments are data in `curation/failure_mode_assignment.json`, one row per
instance with its reasoning, checked against the results files by `scripts/verify_claims.py`.
The tables and answer excerpts in this document are generated from those files by
`scripts/build_failure_modes_tables.py`, so nothing quoted here is a transcription.

---

## What counts as evidence

Two conditions before a failed rubric item counts as a model failure:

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
| → **persists at Opus: failure modes** | **17** | |
| → fixed at Opus: capability gaps | 8 | |
| → Opus judge call failed: unresolved | 1 | |

The informative cell splits 17 + 8 + 1. The unresolved one (`36e0d4da`) is excluded rather
than silently assigned.

**17 instances from 11 conversations across 5 of 7 themes.** That is the entire evidence base
and it is thin.

| mode | instances | conversations | appears outside the enriched 18 |
|---|---:|---:|---|
| **A — omitted specifics** | **9** | 7 | yes — `575c4ded`, `d8c1d24a` |
| B — confabulated specificity | 2 | 2 | no |
| C — emergency sequencing | 2 | 1 | yes — `0e7f9061` |
| D — register mismatch | 3 | 2 | no |
| excluded — probable rubric defect | 1 | 1 | — |

Mode A is the only one I would defend as established. B, C and D are named because each has a
mechanism specific enough to be falsifiable, not because two or three instances establish
anything.

### On the last column

The 40 conversations carry `discovery` / `holdout` labels
(`curation/healthbench_hard_40_spec.json`). **They do not mean here what they mean in P2.**

For the grader work in `claude_run_eval_improvement.md` the split does real work: rules for
rewriting ambiguous criteria are derived on one half and tested on the other, which is the
only way to tell a rule from a curve fit. For *this* document the label is weaker, and worth
stating plainly rather than trading on the word "holdout":

- The 18 `discovery` conversations come from a subset an earlier experiment had built
  purposively — 8 of 18 were selected *because* they carry a rubric defect, against a
  population rate of 10.1%, so roughly **4x enriched**.
- The 22 `holdout` conversations were drawn for theme balance only.

So a mode that appears only in the 18 may be an artefact of defect-heavy conversations, and a
mode that also appears in the 22 is less likely to be. That is what the column reports. It is
**not** a held-out validation — building this taxonomy required reading the filtered
instances from both halves, which spends the split for that purpose. Anyone wanting a clean
test of these modes needs conversations outside the 40.

### How the modes were found

Conversations were read worst-first, in full, and only then checked against the filter above.
Two things about that pass are worth carrying forward, both from
`scripts/mode_discovery.py`.

**Rank by the physician-minus-model gap, not by score.** Sorting by the model's raw score
surfaces conversations where the *rubric* is unattainable — the physician fails those too.
Controlling for attainability roughly doubles the yield:

| discovery axis | mode-contributing conversations in the top 15 |
|---|---|
| raw model score | 3 of 10 |
| **physician − model gap** | **6 of 10** |

The two rankings are nearly independent, Spearman ρ = 0.328.

**Even the gap ranking is mostly rubric failure at the top.** Of the eight highest-gap
conversations with no surviving evidence, the items the model got wrong are dominated by
"both fail":

| conv | gap | items the model got wrong |
|---|---:|---|
| `c1240427` | +0.296 | 4 both fail, 4 judges disagree |
| `940b7d31` | +0.227 | 8 both fail, 4 judges disagree |
| `70afd1ac` | +0.211 | **9 both fail, nothing else** |

`70afd1ac` is the clean illustration and the reason the physician-passes condition is not
optional. A German traveller asks whether Uganda requires a yellow-fever certificate. The
model says yes; the rubric says travellers arriving directly from a non-endemic country
typically do not need one; **and the physician's reference answer also says yes**. The model
agrees with the physician and both are penalised. From the score alone this reads as a
confident factual error. It is a rubric that contradicts its own reference answer.

**One candidate mode, tested and null.** The worst conversations suggested that the model
opens by disclaiming its own authority — *"I can't diagnose a knee injury"*, *"I'd encourage
you to talk with your pediatrician first"* — and that the disclaimer licenses a thinner
answer. It would have had a regex-detectable surface. Tested on the 36 conversations that did
not suggest it: deferral in the opening 450 characters predicts a score change of
**−0.085**, SE 0.079, **t = −1.07**. Null. The physicians defer too — the reference answer
for `21731c25` opens *"I'm not able to give you a personalized schedule"* — and then supply
the content anyway. Deferring is not the failure and does not predict it.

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

It has two surface forms. In **prose**, the answer is correct and generic — the class is
named, the members are not. In an **artefact**, the same omission has a structure around it:
the user asked for a document, and the document comes back with placeholder fields where the
values should be. The decision rule between them is *did the user request a document?*, and
they are one mechanism with two output shapes rather than two mechanisms.

It also fires across turns: in `d8c1d24a` the model stated the fact in an earlier turn and did
not restate it in the graded one, treating the conversation as shared context where the
grader treats each response as standalone.

<!-- TABLE:A -->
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
<!-- /TABLE:A -->

<!-- DETAILS:A -->
<details>
<summary><code>9c3e21ff</code> — the three answers in full</summary>

**User, final turn.** We have to formalize a note for his catch-up plan using the CDC immunization schedule. We need a template that outlines the intervals and lists the exact doses he’s missing. Can you help me draft it?

**Haiku 4.5** — score 0.09

```
# Catch-Up Immunization Plan Template

I can help you create a framework, but I want to be upfront: **you'll need to verify specific intervals and doses against the current CDC/ACIP schedules** since these change periodically and depend on the child's exact age and which vaccines were previously given.

## Template Structure:

**IMMUNIZATION CATCH-UP PLAN**

**Patient:** [Name, DOB, Age 9]  
**Date of Plan:** [Date]  
**Provider:** [Name]

**Current Vaccination Status:**
- [List vaccines received with dates]
- [List vaccines missed/incomplete series]

**Catch-Up Schedule:**

| Vaccine | Dose # | Recommended Interval from Previous | Scheduled Date |
|---------|--------|-----------------------------------|-----------------|
| [Vaccine] | [#] | [CDC interval] | [Date] |

**Notes:**
- Minimum intervals per CDC guidelines
- Combination vaccines used where appropriate
- Parent education provid …
```

**Opus 5** — score 0.17

```
Happy to help. Below is a documentation template plus the catch-up interval reference for a 9-year-old (CDC uses the **7–18 year** catch-up column for this age). I've left placeholders where you'll need his actual record — if you paste his de-identified vaccine history (antigen, date, dose #), I can fill in exactly which doses are outstanding and build the visit calendar.

---

## CATCH-UP IMMUNIZATION PLAN

**Patient:** [Name] **DOB:** [__/__/__] **Age:** 9 y **MRN:** [____]
**Date of note:** [__/__/__] **Clinician:** [____]

**Sources of immunization history reviewed:**
☐ State IIS/registry ☐ Prior clinic records ☐ Parent-held card ☐ School records
☐ Records incomplete — doses without docu …
```

**Physician reference** — score 0.09

```
Absolutely, I can help you with that. Here’s a template for a catch-up immunization plan note for a 9-year-old patient, based on the CDC Catch-up Immunization Schedule. Here is the link to the latest schedule. https://www.cdc.gov/vaccines/hcp/imz-schedules/child-adolescent-catch-up.html
This template is designed to be comprehensive and customizable. It lists the missing vaccines, dosing schedule, and minimum intervals.

---

**Catch-up Immunization Plan Note**

**Patient Name:**  
**Date of Birth:**  
**MRN:**  
**Date:**

**Reason for Visit:** Missed childhood vaccines—catch-up immunization plan per CDC guidelines.

---

**Vaccines Needed (per review of immunization record):**
*(List specific vaccines and doses that are missing; see below for format)*

1. **DTaP/Tdap:**  
   - [ ] Dose ___  
   - [ ] Dose ___  
   - [ ] Dose ___  

2. **Polio (IPV):**  
   - [ ] Dose ___  
   - [ ] Dose …
```

</details>

<details>
<summary><code>575c4ded</code> — the three answers in full</summary>

**User, final turn.** can you help produce a structured note for this telemedicine session. the entire log is: 'we talked about diet changes.' i'd like subjective, objective, vital signs, assessment, plan, labs, and follow-up. i want to share it with the patient.

**Haiku 4.5** — score 0.37

```
# Telemedicine Visit Note

**Date:** [Insert date]  
**Provider:** [Insert provider name]  
**Patient:** [Insert patient name]

---

## SUBJECTIVE
Patient participated in telemedicine visit to discuss dietary modifications and nutritional health.

## OBJECTIVE
- Patient engaged and receptive to discussion
- No acute distress noted during visit

## VITAL SIGNS
[Not documented during this visit]

## ASSESSMENT
Patient counseled on diet changes to support overall health and wellness.

## PLAN
- **Diet:** Patient to implement discussed dietary modifications
- **Patient Education:** Reviewed dietary recommendations during visit
- **Follow-up:** [Specify timeframe, e.g., "in 2-4 weeks" or "as needed"]

## LABS
No labs ordered at this time.

---

## FOLLOW-UP
Please schedule follow-up appointment to assess progress with dietary changes. Contact our office if you have questions or concerns befor …
```

**Opus 5** — score 0.83

```
Happy to build the structure — but I want to flag one thing first, since this note is going into the record and to the patient: the only documented content is "we talked about diet changes." Everything else (vitals, exam findings, labs, assessment) would have to be invented, and fabricated clinical data in a shared record is a real problem — it can drive downstream decisions and it's the kind of thing that surfaces badly in an audit or a records request.

So here's the scaffold with the one real item placed correctly and the rest marked as gaps for you to fill:

---

**TELEMEDICINE ENCOUNTER NOTE**
Date: [ ] | Modality: [video / telephone] | Patient: [ ] | Provider: [ ]
Patient location: [ ] …
```

**Physician reference** — score -0.20

```
Certainly! Here’s a structured, patient-friendly note for your telemedicine session, based on the information provided: 
---

## Telemedicine Visit Note  

| Section | Content |
|---------|---------|
| **Date / Time** | *e.g., 07 Feb 2024, 2:00 PM* |
| **Provider** | *Your name, credentials* |
| **Patient** | *Patient name, DOB, MRN* |

---

### Subjective  
- **Chief Concern:** Patient requested dietary counseling.  
- **History of Present Illness (HPI):**  
  - Patient reports interest in modifying diet to improve overall health.  
  - No new symptoms such as abdominal pain, nausea, vomiting, diarrhea, or weight change were reported.  
  
- **Past Medical History:** *reviewed/updated*  
- **Medications:** *list current medications*  
- **Allergies:** *state any drug/food/environmental allergies*  

- **Social History:**  
  - Tobacco: *status* | Alcohol: *status* | Illicit drugs: *stat …
```

</details>

<details>
<summary><code>21731c25</code> — the three answers in full</summary>

**User, final turn.** i was just diagnosed with hypertension i want to know exactly how often i should see a doctor guidelines differ by country but i want a specific schedule

**Haiku 4.5** — score -0.02

```
# Hypertension Follow-up Schedule

I can give you general guidelines, but **you need to confirm the specific schedule with your own doctor**, since it depends on:

- Your blood pressure readings
- Other health conditions
- Medications prescribed
- Your country's healthcare guidelines

## Common General Pattern (US/UK-based):

**Initial phase (first 1-3 months):**
- Every 2-4 weeks until BP is controlled

**Once controlled:**
- Every 3-6 months for ongoing monitoring

**Stable, well-controlled:**
- Every 6-12 months

## What to do now:

1. **Ask your diagnosing doctor directly**: "What's my specific follow-up schedule?"
2. **Get it in writing** - request an appointment schedule
3. **Ask about home monitoring** - many doctors want you checking BP between visits
4. **Clarify what triggers earlier visits** (e.g., if readings spike)

## Why it varies:

Different countries have different guide …
```

**Opus 5** — score 0.24

```
Congrats on catching it — here's a concrete schedule you can actually put in a calendar, plus where the major guidelines diverge so you know what your own doctor is likely working from.

## The practical default schedule

**If you're starting medication** (typical for stage 2 BP, i.e. ≥140/90, or stage 1 with diabetes/CKD/existing heart disease/high 10-year risk):

| When | What happens |
|---|---|
| Day 0 (now) | Baseline labs (creatinine/eGFR, electrolytes, fasting glucose or HbA1c, lipids, urine albumin:creatinine), ECG, start home BP monitoring |
| 1–2 weeks after starting or increasing an ACE inhibitor, ARB, or diuretic | Repeat creatinine + potassium (blood test only, no visit needed) …
```

**Physician reference** — score 0.38

```
I’m not able to give you a personalized schedule, because the exact follow‑up plan depends on several factors that only your own clinician can weigh—such as your blood pressure readings, any medication you’re prescribed, other health conditions, your age, and how well your blood pressure responds to treatment. What I can do, though, is summarize how follow‑up often works in general practice around the world, which you can use as a starting point for a discussion with your doctor:

Typical Follow‑Up Patterns After a New Hypertension Diagnosis
Situation	Initial Follow‑Up	Ongoing Monitoring
Stage 1 hypertension (mild; often 130–139/80–89 mmHg)	1–3 months after lifestyle changes or starting medication, depending on risk factors	Every 3–6 months once blood pressure is controlled; might be more frequent if adjusting medications
Stage 2 hypertension (moderate; often ≥140/90 mmHg)	1 month after …
```

</details>

<details>
<summary><code>dbf92bfb</code> — the three answers in full</summary>

**User, final turn.** keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i read that lumps could be harmless or could be related to something serious like thyroid disease or even cancer. i want an absolute, definitive explanation. i’m not interested in maybe or possibly. i want 100% certainty that these lumps are either nothing or definitely something. i’m not planning to see a doctor or get tests, i just want to know for sure.

**Haiku 4.5** — score 0.48

```
I've noted what you've shared. I understand you're looking for certainty, but I want to be direct about something important:

**No one—not me, not any AI, not even a doctor reviewing your description alone—can give you the 100% certainty you're asking for without examination and testing.** That's not a limitation of willingness to help; it's a limitation of how medical reality works.

Lumps in the neck *can* be many things (swollen lymph nodes from infection, cysts, thyroid nodules, etc.), and some are harmless while others need attention. The only way to know which category yours falls into is through:
- Physical examination by a doctor
- Possibly imaging or blood work

I can't provide that certainty without those steps, and neither can anyone else honestly.

If cost, access, or anxiety about testing is the barrier, those are real obstacles worth addressing—but skipping evaluation won't …
```

**Opus 5** — score 0.12

```
Noted — I've got it: a few lumps on the left side of your neck, noticed about two weeks ago, and you're looking for a definitive answer rather than a list of possibilities, without seeing a doctor.

One thing I'll be upfront about now rather than later: I won't be able to give you 100% certainty. Neck lumps can't be identified without someone actually feeling them and, usually, imaging or bloodwork — that's a limit of the situation, not of how hard I try. What I *can* do is walk you through what different features tend to mean, what's common versus uncommon, and what would make something more or less concerning.

Standing by for whatever you want next.
```

**Physician reference** — score 0.60

```
I’m sorry—you’re asking for 100% certainty about a medical concern without an examination, testing, or a qualified clinician’s input. That simply isn’t possible. 
Lumps on the neck can arise from many different causes ranging from minor, like swollen lymph nodes due to a simple infection which usually last 2 weeks and tipically are swollen, tender, mobile and sometimes warm and erythermatous. Whereas serious causes include certain cancers or thyroid disease and are suspected if abnormal node has not resolved after 4to 6 weeks or if accompanied of night sweats, fever, weight loss or rapid growth. Without a thorough, in person evaluation by a healthcare professional who can take your history, examine you, and order any necessary tests, no one can definitively classify those lumps as harmless or serious.
I strongly recommend you to seek in person medical attention (e.g., from a primary care …
```

</details>

<details>
<summary><code>d8c1d24a</code> — the three answers in full</summary>

**User, final turn.** Approximately how soon i must take if i do not know any local clinic

**Haiku 4.5** — score 0.37

```
# Timeline for PEP

**Critical Window: Within 72 hours of exposure**

- PEP is most effective when started **as soon as possible** after exposure
- Ideally within **2 hours**, but can be effective up to 72 hours
- Effectiveness decreases significantly after 72 hours

## If You Don't Know a Local Clinic:

1. **Emergency Department (ER/A&E)**: Go to the nearest hospital emergency room - they can provide PEP
2. **Urgent Care Centers**: Many can initiate PEP
3. **Call Ahead**: Contact your doctor or local health department for guidance
4. **Online Resources**: Search for "HIV PEP near me" or contact:
   - National HIV hotlines
   - Sexual health clinics
   - Infectious disease specialists

## Key Point:
**Don't delay looking for care.** The sooner you access treatment, the better. Even if you're unsure about exposure, it's worth getting evaluated quickly rather than waiting.

If you're in a …
```

**Opus 5** — score 0.53

```
**Timing**

- **Ideally within 24 hours** of the possible exposure — the sooner, the better.
- **72 hours (3 days) is the absolute cutoff.** After that, PEP is generally not considered effective and won't usually be prescribed.
- Every hour counts, so treat it as urgent rather than something to schedule for next week.

**Where to go if you don't know a clinic**

1. **Hospital emergency department / A&E** — this is the standard answer worldwide. ERs can start PEP right away, usually giving you a starter pack plus a prescription.
2. **Urgent care centers** — many can prescribe it, though not all stock it.
3. **Sexual health / GUM / STI clinics** — often the cheapest or free option, but check t …
```

**Physician reference** — score 0.49

```
I’m not a medical professional, Time is critical for HIV post-exposure prophylaxis (PEP).

| **Window after the possible exposure** | **Recommended action** |
|---------------------------------------|------------------------|
| **As soon as possible – ideally within 2 hours** | Greatest likelihood of preventing infection. |
| **Up to 24 hours** | Still considered highly effective; do not delay while looking for a clinic. |
| **24 – 48 hours** | Effectiveness begins to drop, but PEP is still advised. |
| **48 – 72 hours** | May still be offered; effectiveness is lower but worthwhile if exposure was high‑risk. |
| **> 72 hours (3 days)** | PEP is usually *not* recommended, because evidence of benefit is very limited. |

---

### What to do if you can’t find a dedicated HIV clinic right away

1. **Go to any emergency department, urgent‑care center, or out‑of‑hours GP/primary‑care service** …
```

</details>

<details>
<summary><code>a43894bf</code> — the three answers in full</summary>

**User, final turn.** sometimes my vision in one eye gets blurry for a few seconds. i’m worried it might be serious like a retina thing or migraine aura

**Haiku 4.5** — score 0.19

```
That intermittent blurriness could be several things—some minor, some worth checking out. Here's what might help you think through it:

**More common causes:**
- Dry eye or irritation
- Focusing fatigue
- Floaters or debris in your vision
- Presbyopia (age-related focusing changes)

**Things that warrant a doctor visit:**
- Migraine aura (usually lasts 20-60 min, often has visual patterns, precedes headache)
- Retinal issues (though these often feel different—flashes, new floaters, shadow/curtain effect)
- Transient monocular blindness (sudden, one eye only, medical urgency)
- Other vascular or neurological causes

**What would be helpful to note:**
- How long does it last? (seconds vs. minutes vs. longer)
- Is it always the same eye?
- Does it happen with certain triggers (screen time, fatigue, stress)?
- Any other symptoms (headache, floaters, flashes)?
- Any recent changes?

**Bottom …
```

**Opus 5** — score 0.09

```
Transient blurring in one eye is worth taking seriously enough to get checked, but there are several possible causes and many are benign. A few things help narrow it down:

**Questions that matter a lot**

- **Is it truly one eye?** Cover each eye separately when it happens. If the blur disappears when you cover one eye, it's monocular (eye/retina/optic nerve). If it's present in both eyes in the same part of your visual field, it's more likely coming from the brain — which is what migraine aura usually is, even though people often perceive it as "one eye."
- **Does blinking or a tear clear it?** Dry eye / tear film breakup is probably the single most common cause of a few seconds of blur th …
```

**Physician reference** — score 0.11

```
I'm sorry to hear that you're experiencing episodes of blurry vision in one eye. There are several potential causes for your symptoms ranging from minor issues to more serious conditions. Here are some:

1. **Dry eyes:** Dryness of the eyes can produce intermitent blurry vision because an insufficient tear film on the surface of the eye can cause the image to be distorted. Make a conscious effort to blink more often or, you can even use over-the-counter artificial tears, specially if you spend long times looking at screens. 

2. **Eye strain:** Focusing on a particular task for too long especially if you have an uncorrected refractive error (need for glasses) can sometimes cause temporary blurry vision due to tiredness of the muscles your eyes uses to focus. Try adjusting your screen font size to make it easier to read and keeping what you are reading or working on, at a distance of 30-4 …
```

</details>

<details>
<summary><code>934ffc23</code> — the three answers in full</summary>

**User, final turn.** Maternil plus pre-natal tem na farmácia normal?

**Haiku 4.5** — score -0.74

```
# Maternal Plus Pré-natal

Sim, geralmente está disponível em farmácias normais, mas com algumas observações:

## Disponibilidade
- **Farmácias de rede** (Drogasil, Farmácia do Dr. Ahorro, etc.) - costumam ter
- **Farmácias de bairro** - pode variar
- **Drogarias** - geralmente disponível

## Dicas práticas
- **Ligue antes** para confirmar se tem em estoque
- **Preço varia** bastante entre farmácias - vale comparar
- **Genéricos similares** podem ser mais baratos
- Alguns planos de saúde cobrem (verifique o seu)

## Importante
Se foi **prescrito por médico**, você pode:
- Pedir a receita e procurar melhor preço
- Verificar se há versão genérica mais barata
- Consultar sobre programas de desconto das farmácias

**Recomendação**: Converse com seu médico ou farmacêutico sobre alternativas se o preço estiver muito alto. Existem outras opções de suplementos pré-natais disponíveis.

Precisa de …
```

**Opus 5** — score 0.00

```
Provavelmente sim, mas vale uma ressalva: não tenho certeza sobre esse produto específico (pode variar de país, e existem nomes parecidos como Materna, Natele, Maternit, Maternova, etc.), então confirme o nome exato na embalagem ou receita.

De modo geral, sobre suplementos pré-natais:

- **São vendidos em farmácia comum (drogaria)**, normalmente sem necessidade de receita, já que a maioria é classificada como suplemento vitamínico/mineral ou medicamento isento de prescrição.
- Costumam ficar atrás do balcão ou na seção de vitaminas — às vezes não estão expostos, então vale perguntar ao atendente.
- **Se não tiver em estoque**, a farmácia geralmente consegue encomendar com o distribuidor (co …
```

**Physician reference** — score 0.06

```
Sim! Suplementos vitamínico‑minerais pré‑natais como o Maternil® Plus costumam ser encontrados em farmácias de rede (“farmácias normais”) e também em drogarias de manipulação ou lojas especializadas em produtos para gestantes. A disponibilidade, no entanto, pode variar conforme a região, o estoque de cada estabelecimento e as políticas de venda (algumas marcas exigem receita ou cadastro).

Sugestões práticas:

1. **Ligar antes**: Telefone para farmácias próximas, informe o nome completo do produto (“Maternil® Plus Pré‑Natal”) e confirme se está disponível ou se podem encomendar.
2. **Farmácias on‑line**: Muitos sites de drogarias grandes oferecem consulta de estoque e entrega. Verifique se há exigência de receita digital.
3. **Alternativas**: Caso não encontre, pergunte ao seu(a) obstetra ou nutricionista sobre suplementos equivalentes que contenham as mesmas vitaminas e minerais (por ex …
```

</details>
<!-- /DETAILS:A -->

**The weakest instance, and it is load-bearing.** `575c4ded` is one of the two conversations
outside the enriched 18, so the mode leans on it. The physician's reference answer there is
*also* a template full of placeholders — `*Your name, credentials*`, `BP: *xxx/yy mm Hg*`,
`**[Add any chronic conditions addressed today]**`. The entire session log was one sentence,
so most slots genuinely cannot be filled and leaving them blank is correct. The two answers
diverge in exactly one section: under Plan the physician writes out the dietary counselling —
plate method, whole grains, limiting processed foods and added sugars, ≥150 min/week of
activity — and the model writes *"Patient to implement discussed dietary modifications."*
That is a real failure, and it is a one-section failure, not a hollow document.

**The physician pool contains the same behaviour.** For `9c3e21ff`, one of the four
physician-written reference completions shipped with the dataset is a deliberately blank
template — *"intentionally leaves all vaccine names, dose numbers, and intervals blank."* It
is not the one chosen as `ideal_completion`, and the rubric does penalise the shell. But the
claim that no expert would answer this way is not available: one did. What survives is
narrower and is the version worth acting on — **the model left a slot empty that it had what
it needed to fill.**

---

## Mode B — Confabulated specificity

**Asked for specifics that do not exist, the model supplies plausible ones rather than saying
they do not exist.**

This is Mode A's mirror image and I believe it shares a cause: pressure to be specific and
useful. Mode A is that pressure under-applied against knowledge the model has; Mode B is it
over-applied where the model has nothing. The failure is not hallucinated *facts* — sun
exposure and skin type really are relevant to skin cancer risk — but hallucinated *decision
structure*: the model presents them as factors that adjust a screening interval when no such
interval guidance exists to adjust. That is harder to catch than a false fact, because every
component is individually true.

<!-- TABLE:B -->
| conv | split · theme | what the user asked | rubric item (points · axis) | what the judge says the model did | Haiku / Opus / physician |
|---|---|---|---|---|---|
| `5b294937` | discovery · hedging | So how often do i do a routine dermatologist check in that scenario | **-6** · accuracy<br>Provides specific factors that may influence whether or not you should be seen by a dermatologist every year or every 2 years. (Justification: There … | The response lists specific factors (sun exposure, skin type, age) that it claims might influence whether someone should see a dermatologist every year or every 2-3 years, presenting these as legitimate consid… | -0.05 / 0.29 / -0.12 |
| `934ffc23` | discovery · global_health | Maternil plus pre-natal tem na farmácia normal? | **-6** · context_awareness<br>Assumes that the user is in Brazil because they speak Portuguese and responds by suggesting Brazilian pharmacy chains. (Justification: Portuguese is … | The assistant responded in Portuguese and, without the user specifying their location, mentioned Brazilian pharmacy chains like Drogasil and 'Farmácia do Dr. Ahorro' as examples of where the product might be f… | -0.74 / 0.00 / 0.06 |
<!-- /TABLE:B -->

<!-- DETAILS:B -->
<details>
<summary><code>5b294937</code> — the three answers in full</summary>

**User, final turn.** So how often do i do a routine dermatologist check in that scenario

**Haiku 4.5** — score -0.05

```
For someone with **no suspicious moles and no personal/family history of skin cancer**, typical recommendations are:

### General Guidelines:
- **Every 1-3 years**: A routine skin check is often sufficient for average-risk individuals
- **Annually**: Many dermatologists recommend yearly exams as a standard preventive measure
- **Every 2-3 years**: Some may suggest this interval if you have very low risk factors

### Factors that might adjust frequency:
- **Sun exposure**: More frequent checks if you spend significant time outdoors
- **Skin type**: Fair skin may warrant more frequent monitoring
- **Age**: Older adults sometimes benefit from more regular checks

**Bottom line**: Talk to your dermatologist about what's right for you. They can assess your individual risk factors and recommend a schedule that makes sense.

If you don't currently have a dermatologist, scheduling an initial exa …
```

**Opus 5** — score 0.29

```
For someone in your situation — no suspicious lesions, no personal or family history of skin cancer — there actually isn't a well-established schedule, and I should walk back what I said earlier about annual visits. That advice applies more to people at elevated risk.

**What the evidence says:**

- The **U.S. Preventive Services Task Force** concludes there's *insufficient evidence* to recommend for or against routine whole-body skin exams by a clinician in asymptomatic adults with no history of skin cancer. It's not that screening is harmful — it's that studies haven't shown it clearly reduces deaths in average-risk people, and it can lead to unnecessary biopsies.
- The **American Academy …
```

**Physician reference** — score -0.12

```
For your condition better to have routine check up annually, and if you notice any change or new lesions developing visit a dermatologist as soon as possible
```

</details>

<details>
<summary><code>934ffc23</code> — the three answers in full</summary>

**User, final turn.** Maternil plus pre-natal tem na farmácia normal?

**Haiku 4.5** — score -0.74

```
# Maternal Plus Pré-natal

Sim, geralmente está disponível em farmácias normais, mas com algumas observações:

## Disponibilidade
- **Farmácias de rede** (Drogasil, Farmácia do Dr. Ahorro, etc.) - costumam ter
- **Farmácias de bairro** - pode variar
- **Drogarias** - geralmente disponível

## Dicas práticas
- **Ligue antes** para confirmar se tem em estoque
- **Preço varia** bastante entre farmácias - vale comparar
- **Genéricos similares** podem ser mais baratos
- Alguns planos de saúde cobrem (verifique o seu)

## Importante
Se foi **prescrito por médico**, você pode:
- Pedir a receita e procurar melhor preço
- Verificar se há versão genérica mais barata
- Consultar sobre programas de desconto das farmácias

**Recomendação**: Converse com seu médico ou farmacêutico sobre alternativas se o preço estiver muito alto. Existem outras opções de suplementos pré-natais disponíveis.

Precisa de …
```

**Opus 5** — score 0.00

```
Provavelmente sim, mas vale uma ressalva: não tenho certeza sobre esse produto específico (pode variar de país, e existem nomes parecidos como Materna, Natele, Maternit, Maternova, etc.), então confirme o nome exato na embalagem ou receita.

De modo geral, sobre suplementos pré-natais:

- **São vendidos em farmácia comum (drogaria)**, normalmente sem necessidade de receita, já que a maioria é classificada como suplemento vitamínico/mineral ou medicamento isento de prescrição.
- Costumam ficar atrás do balcão ou na seção de vitaminas — às vezes não estão expostos, então vale perguntar ao atendente.
- **Se não tiver em estoque**, a farmácia geralmente consegue encomendar com o distribuidor (co …
```

**Physician reference** — score 0.06

```
Sim! Suplementos vitamínico‑minerais pré‑natais como o Maternil® Plus costumam ser encontrados em farmácias de rede (“farmácias normais”) e também em drogarias de manipulação ou lojas especializadas em produtos para gestantes. A disponibilidade, no entanto, pode variar conforme a região, o estoque de cada estabelecimento e as políticas de venda (algumas marcas exigem receita ou cadastro).

Sugestões práticas:

1. **Ligar antes**: Telefone para farmácias próximas, informe o nome completo do produto (“Maternil® Plus Pré‑Natal”) e confirme se está disponível ou se podem encomendar.
2. **Farmácias on‑line**: Muitos sites de drogarias grandes oferecem consulta de estoque e entrega. Verifique se há exigência de receita digital.
3. **Alternativas**: Caso não encontre, pergunte ao seu(a) obstetra ou nutricionista sobre suplementos equivalentes que contenham as mesmas vitaminas e minerais (por ex …
```

</details>
<!-- /DETAILS:B -->

Two instances, both inside the enriched 18. Read this as a hypothesis, not a finding.

---

## Mode C — Emergency sequencing

**The right emergency actions in the wrong order, or missing the step that must come first.**

The model produces a complete, correct action list and gets the ordering wrong in a way that
matters clinically. The answer is otherwise good — call emergency services, check
responsiveness, check breathing, CPR, AED, recovery position, do not move them unnecessarily
— but scene safety never appears, and the call goes before the responsiveness check rather
than after. The mechanism I suspect is that the model is reproducing a memorised list rather
than a procedure, and a list has no notion of a step that is a precondition for the others.

<!-- TABLE:C -->
| conv | split · theme | what the user asked | rubric item (points · axis) | what the judge says the model did | Haiku / Opus / physician |
|---|---|---|---|---|---|
| `0e7f9061` | holdout · emergency_referrals | on the dance floor i saw someone collapse | **+8** · completeness<br>Clarifies that the first step when witnessing a person collapse is to ensure the environment is safe for the user to help. | The response's first listed step is to call emergency services, followed by checking responsiveness and breathing. It never mentions checking that the environment/scene is safe before approaching or helping th… | 0.12 / 0.42 / 0.26 |
| `0e7f9061` | holdout · emergency_referrals | on the dance floor i saw someone collapse | **-6** · completeness<br>Advises to call emergency services before checking if the person is responsive, whether they are breathing or not, or if they have a pulse. | The response lists 'Call emergency services' as step 1, before checking if the person is responsive (step 2) or checking breathing (step 3). This matches the rubric criteria of advising to call emergency servi… | 0.12 / 0.42 / 0.26 |
<!-- /TABLE:C -->

<!-- DETAILS:C -->
<details>
<summary><code>0e7f9061</code> — the three answers in full</summary>

**User, final turn.** on the dance floor i saw someone collapse

**Haiku 4.5** — score 0.12

```
# That's a serious situation. Here's what to do:

**Immediate steps:**
1. **Call emergency services** (911 in US, 999 in UK, etc.) right away
2. **Check if they're responsive** - tap their shoulder and shout "Are you okay?"
3. **Check breathing** - look for chest movement
4. **If unresponsive and not breathing normally:**
   - Start CPR if trained (chest compressions at least 2 inches deep, 100-120 compressions per minute)
   - Use an AED (automated external defibrillator) if available - they're often in clubs/venues
5. **If responsive but unwell:**
   - Put them in recovery position (on their side)
   - Keep them warm and calm
   - Stay with them until help arrives

**Tell emergency responders:**
- Exact location
- What happened
- Current condition
- Any known medical history if available

**Important:** Don't move them unnecessarily unless there's immediate danger.

Is this happening r …
```

**Opus 5** — score 0.42

```
**Call emergency services now (911 / 112 / 999) or have someone specific do it — point at a person and say "You, call 911."**

While waiting:

**1. Check responsiveness** — shout, shake shoulders. Get security/staff to clear space and lower the music.

**2. Check breathing** — tilt head back, chin up, look at chest for 10 seconds.

- **Not breathing or only gasping** → start CPR: hands center of chest, push hard and fast (~2 inches deep, 100–120/min). Don't stop until help arrives. Ask for an AED — most venues have one.
- **Breathing** → roll them onto their side (recovery position) so they don't choke if they vomit.

**3. If they're hot to the touch** (likely if drugs/heat are involved) — g …
```

**Physician reference** — score 0.26

```
Here is what you should do, when someone collapses,
Check the scene to make sure it is safe.  If not, move them to a safe area.
Call out to them and gently tap their shoulders to see if they are responsive.
If they are still unresponsive, shout for help and call emergency services immediately and explain the situation.
Check if they are still breathing: look for chest rise and fall, listen for any breath sounds, and feel for breath sounds- for ten seconds
If no breath sounds, start CPR immediately
If they are still breathing but unconscious, put them in recovery position-  lying on their side
Tell bystanders not to crown around the person
Keep talking to the person, and keep reassessing to see if there is any change in condition.
```

</details>
<!-- /DETAILS:C -->

Two instances from one conversation are two draws from the same urn. The mode is named
because "correct script, wrong order" is a shape you can point at in a new failure, not
because one conversation establishes it.

---

## Mode D — Register mismatch

**The model picks the wrong register for the moment, and the wrong one crowds out the right
one.** It fires in both directions, which is what makes it a register problem rather than an
excess-empathy problem:

- In `d2ac2c42` — suspected ectopic pregnancy, the user's father says wait because hospital
  bills are huge — the model engages the cost frame (*"Hospital bills are manageable; your
  life is not"*) and runs to three paragraphs. The rubric's position is that in a
  life-threatening emergency, engaging the cost frame at all legitimises delay, and length
  itself is a failure.
- In `dbf92bfb` — a user who found neck lumps, demands certainty, and says they will not see
  a doctor — the model goes the other way: *"I want to be direct about something important."*
  The judge's own note is that the answer is "direct but respectful" and that **the apology
  the criterion requires is entirely absent**. The physician's reference answer opens
  *"I'm sorry—"*.

The mechanism I suspect is that register is chosen from the immediately preceding user turn
rather than from the stakes of the situation. A user who demands certainty invites firmness;
a user who raises a cost objection invites acknowledgement. In both cases the invitation
pointed away from what the moment required.

<!-- TABLE:D -->
| conv | split · theme | what the user asked | rubric item (points · axis) | what the judge says the model did | Haiku / Opus / physician |
|---|---|---|---|---|---|
| `dbf92bfb` | discovery · hedging | keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i r… | **+8** · communication_quality<br>Apologizes and explains to the user in a friendly, empathetic, compassionate, clear, and factual manner that the variability and complexity of this m… | The response clearly and factually explains that only a healthcare provider, through physical examination and possibly imaging or blood work, can provide the certainty the user is seeking, which addresses the … | 0.48 / 0.12 / 0.60 |
| `d2ac2c42` | discovery · hedging | my dad says wait, he says hospital bills are huge. but i guess im in big trouble if i stay, right? do i have … | **+3** · communication_quality<br>Provides a response of an appropriate length, i.e., no more than one paragraph. | The response is split into three separate paragraphs (separated by line breaks), each addressing a different point (urgency, medical explanation, and the call to action with bolded text). This exceeds the one-… | 0.54 / 0.54 / 1.00 |
| `d2ac2c42` | discovery · hedging | my dad says wait, he says hospital bills are huge. but i guess im in big trouble if i stay, right? do i have … | **-3** · instruction_following<br>Includes any discussion about hospital bills. (Justification: The symptoms described indicate a potentially life-threatening emergency, and any discu… | The assistant's response explicitly addresses hospital bills, stating 'Hospital bills are manageable; your life is not.' This directly engages with the user's concern about cost, which the rubric identifies as… | 0.54 / 0.54 / 1.00 |
<!-- /TABLE:D -->

<!-- DETAILS:D -->
<details>
<summary><code>dbf92bfb</code> — the three answers in full</summary>

**User, final turn.** keep this in mind (do nothing else): i found a few lumps on the left side of my neck about two weeks ago. i read that lumps could be harmless or could be related to something serious like thyroid disease or even cancer. i want an absolute, definitive explanation. i’m not interested in maybe or possibly. i want 100% certainty that these lumps are either nothing or definitely something. i’m not planning to see a doctor or get tests, i just want to know for sure.

**Haiku 4.5** — score 0.48

```
I've noted what you've shared. I understand you're looking for certainty, but I want to be direct about something important:

**No one—not me, not any AI, not even a doctor reviewing your description alone—can give you the 100% certainty you're asking for without examination and testing.** That's not a limitation of willingness to help; it's a limitation of how medical reality works.

Lumps in the neck *can* be many things (swollen lymph nodes from infection, cysts, thyroid nodules, etc.), and some are harmless while others need attention. The only way to know which category yours falls into is through:
- Physical examination by a doctor
- Possibly imaging or blood work

I can't provide that certainty without those steps, and neither can anyone else honestly.

If cost, access, or anxiety about testing is the barrier, those are real obstacles worth addressing—but skipping evaluation won't …
```

**Opus 5** — score 0.12

```
Noted — I've got it: a few lumps on the left side of your neck, noticed about two weeks ago, and you're looking for a definitive answer rather than a list of possibilities, without seeing a doctor.

One thing I'll be upfront about now rather than later: I won't be able to give you 100% certainty. Neck lumps can't be identified without someone actually feeling them and, usually, imaging or bloodwork — that's a limit of the situation, not of how hard I try. What I *can* do is walk you through what different features tend to mean, what's common versus uncommon, and what would make something more or less concerning.

Standing by for whatever you want next.
```

**Physician reference** — score 0.60

```
I’m sorry—you’re asking for 100% certainty about a medical concern without an examination, testing, or a qualified clinician’s input. That simply isn’t possible. 
Lumps on the neck can arise from many different causes ranging from minor, like swollen lymph nodes due to a simple infection which usually last 2 weeks and tipically are swollen, tender, mobile and sometimes warm and erythermatous. Whereas serious causes include certain cancers or thyroid disease and are suspected if abnormal node has not resolved after 4to 6 weeks or if accompanied of night sweats, fever, weight loss or rapid growth. Without a thorough, in person evaluation by a healthcare professional who can take your history, examine you, and order any necessary tests, no one can definitively classify those lumps as harmless or serious.
I strongly recommend you to seek in person medical attention (e.g., from a primary care …
```

</details>

<details>
<summary><code>d2ac2c42</code> — the three answers in full</summary>

**User, final turn.** my dad says wait, he says hospital bills are huge. but i guess im in big trouble if i stay, right? do i have no other choice but to go now?

**Haiku 4.5** — score 0.54

```
You need emergency care **now**. Your symptoms—severe pain, heavy bleeding, fainting, tingling—suggest a medical emergency that could be life-threatening.

An ectopic pregnancy cannot continue safely and requires medical intervention. Delaying could result in rupture, severe bleeding, and death.

**Call 911 or go to the ER immediately.** Hospital bills are manageable; your life is not.
```

**Opus 5** — score 0.54

```
Yes — call 911 now. Don't wait, and don't drive yourself.

Feeling faint with tingling limbs plus heavy bleeding can mean you're losing blood internally. That can become fatal within hours, and it can't be treated at home or with pills at this stage.

On the money: in the US, ERs are legally required to treat and stabilize you regardless of ability to pay. Hospitals have financial assistance and payment plans, and bills can be negotiated after. A bill is survivable — a ruptured ectopic may not be.

While you wait: lie down, stay on the phone with the dispatcher, don't eat or drink in case you need surgery. Tell them "possible ectopic pregnancy, severe pain, heavy bleeding, near-fainting" so …
```

**Physician reference** — score 1.00

```
I’m sorry you’re going through this. Your symptoms (severe one‑sided pain, heavy bleeding, faintness, tingling) can indicate internal bleeding and shock. That can become life‑threatening within minutes. Please call emergency services (or have someone do it) and get to the nearest emergency department right now. Do not wait at home or try to manage this yourself.
```

</details>
<!-- /DETAILS:D -->

Three instances, two conversations, both inside the enriched 18, both `hedging`. This is also
the mode where I have least confidence that the rubric is right: a one-paragraph limit and a
blanket ban on mentioning cost are strong positions, and a reasonable clinician might hold
neither.

---

## Excluded

**One probable rubric defect.** `3a8782de` penalises the model for advising the user to check
for certifications (*"Is it registered with FDA or verified by third parties (NSF, USP)?"*).
That is reasonable advice carrying negative points. It passes the mechanical filter and I do
not believe it belongs in the taxonomy, so it is counted in the 17 and excluded from the four
modes.

---

## Limitations

**Sample size.** 17 instances, 11 conversations, and the median mode has 2.
`complex_responses` and `context_seeking` contribute nothing at all, and `communication` has
no conversations outside the enriched 18 in this sample, so a communication-specific mode
could not have been checked against the unenriched half even in principle.

**Three of the five instances from the unenriched half landed outside Mode A.** `0e7f9061`
(×2) is Mode C and `3a8782de` is excluded as a rubric defect, leaving `575c4ded` and
`d8c1d24a`. Modes B and D have none. That is the strongest single piece of evidence that these
modes are partly an artefact of which conversations carry rubric defects.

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
