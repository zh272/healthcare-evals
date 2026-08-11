# The k=3 self-consistency run — candidate improvement #11

**Status: ready to run, not yet run.** The sandbox this was prepared in has no
`anthropic` package and no API key, so the paid step has to happen in the repo's macOS
venv. Everything else — the code fixes, the acceptance metric, the mechanism check — is
done and tested offline.

## The one command

```bash
cd ~/Desktop/healthcare-evals
source .venv/bin/activate
export SSL_CERT_FILE=/etc/ssl/cert.pem        # macOS only, if you hit cert errors

bash scripts/run_k3_experiment.sh --estimate  # free, confirm it still says $8.78/tier
bash scripts/run_k3_experiment.sh             # ~$17.6, ~1h
```

It runs two tiers and then prints the before/after on the acceptance metric. If it dies
part-way, re-run it: responses come from disk and the judge cache is keyed per sample, so
completed items are not re-billed.

## What it is

A **grader** change: judge each rubric item 3 times at temperature 1.0 and take the
majority verdict, instead of once at temperature 0. It targets the best-evidenced flaw in
the critique — two judges disagree on identical responses at kappa 0.660, and swapping the
judge moves a score by ~69% of its own magnitude. Majority vote is the textbook remedy for
sampling noise, and it is prompt-agnostic, so the published judge template is untouched.

It is a grader change **on purpose**: `item_discrimination.py`'s own scope limit says D is
valid for grader interventions, where the item set is held fixed, and invalid for rubric
curation that selects items by their discrimination. Candidates 1–10 were mostly curation.
This one is inside the yardstick's warranty.

## Cost

| | calls | cost |
|---|---|---|
| Haiku tier, re-judged by Sonnet 5 at k=3 | 1,794 | $8.78 |
| Opus tier, re-judged by Sonnet 5 at k=3 | 1,794 | $8.78 |
| **total** | **3,588** | **~$17.6** |

Model responses are reused from disk, so this is judge calls only. `--max-spend` is 12 per
tier. The middle tier (`claude-sonnet-4-5`, another $8.78) feeds only the monotonicity
count and is deliberately **not** run until D is known to have moved.

Project spend to date is ~$14.2 of $200, so this takes it to ~$32.

## Three arms, one bill

k=3 changes two things at once — the vote *and* temperature 0 → 1 — so a naive
before/after cannot say which one moved D. The grader now serialises the ordered
per-sample verdicts, which recovers the missing control for free:

| arm | what it is | where it comes from |
|---|---|---|
| **before** | published k=1, temperature 0 | already on disk, free |
| **control** | k=1, temperature 1 | sample 0 of this run, free |
| **after** | k=3 majority vote | this run |

```bash
python3 scripts/item_discrimination.py                          # before
python3 scripts/item_discrimination.py --tiers k3 --arm sample0 # control
python3 scripts/item_discrimination.py --tiers k3               # after
```

## Predictions, registered before the run

Writing these down first so the result cannot be rationalised afterwards. **A prediction
that fails is a finding, not a bug.**

| | prediction | what it means if it fails |
|---|---|---|
| **P1** | split rate ≥ 10% of items | the judge was already stable at temperature 1; a vote cannot be what moved D, and any D change must be thrown out |
| **P2** | ≥ 60% of changed verdicts are split items | the change came from the temperature, not the vote — compare against the `sample0` arm instead |
| **P3** | missing measurements do not grow | 3-way ties resolve to `None`, so k=3 adds a new source of missing data; if ties exceed the 26 judge failures they replace, a D gain is survivorship |
| **P4** | mean D rises above +0.0916 | self-consistency did not reduce grader noise on this rubric — record as candidate 11, a null, alongside the other ten |
| **P5** | ≥ 50% of the 71 cross-judge disagreement items split under k=3 | the disagreement is **systematic judge-family difference, not sampling noise**, and k=3 cannot fix it by construction — the indicated fix is a cross-family judge ensemble (HANDOFF §5.6, currently parked) |

**P5 is the one to watch**, and it came out of building the P3 report first. Full
derivation in `results/healthbench/model_vs_physician.json`:

| item census, 299 items, haiku tier | n | share |
|---|---|---|
| both physician and model fail — rubric unattainable | 103 | 34.4% |
| both pass | 80 | 26.8% |
| **judges disagree — discarded as noise** | **71** | **23.7%** |
| **physician passes, model fails — the informative cell** | **18** | **6.0%** |
| model passes where physician fails | 14 | 4.7% |
| judge call failed | 13 | 4.3% |

**The grader discards 3.9x more items to judge disagreement than it yields as usable
signal.** That ratio, not mean D, is the number with real dynamic range here, so treat it
as a second acceptance property:

    usable-signal yield = informative items / total items      (before: 18/299 = 6.0%)
    noise-to-signal     = disagreement / informative           (before: 71/18 = 3.9x)

P5 decides whether k=3 can move them. Within-judge sampling noise is what a majority vote
repairs; a Haiku-vs-Sonnet disagreement where each judge is internally consistent is a
different disease with a different cure.

Check them with:

```bash
python3 scripts/k3_mechanism_check.py --json results/healthbench/k3_mechanism.json
```

## The before numbers, for comparison

```
mean D                        +0.0916   (SE 0.0309)
95% CI                        [+0.0311, +0.1521]  significant
informative items (D != 0)    73 / 273  (26.7%)
items skipped, judge failure  26
mean D by axis                completeness +0.157, instruction_following +0.111,
                              context_awareness +0.069, accuracy +0.021,
                              communication_quality -0.143
```

## What to do with the result

- **If D rises and P1–P3 hold:** that is the P2 improvement, with a defensible
  instrument-quality delta and a mechanism behind it. Spend the third $8.78 on
  `claude-sonnet-4-5` for the monotonicity count, then write
  `claude_run_eval_improvement.md` per HANDOFF §4's section plan.
- **If D does not move:** record it as candidate 11 in `WORKLOG_session3.md` with its
  numbers, exactly as the other ten were, and write the improvement section around the
  refutations. Eleven honest nulls with a powered yardstick is a real result about
  HealthBench; it is not a failed session.

Either way the run also produces the P3 material: per-item vote splits identify which
failures are stable model behaviour and which were grader coin flips — the caution
HANDOFF §5.5 raises about building a taxonomy on kappa-0.660 verdicts.
