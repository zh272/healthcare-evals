# One thing I chose not to do

## The cross-family judge run

**What it is.** `evalkit/models/openai_compat.py` speaks the `/chat/completions` dialect, so
one adapter covers a Gemini judge and a GPT judge. `build_model` dispatches on a `provider`
field that defaults to `anthropic`, so every existing config is unchanged. The config is
written (`configs/healthbench.hard40.gemini_judge.yaml`), the adapter has 29 tests, and a
trial run completed 2 conversations successfully. **The code is done. I chose not to run
it.**

## Why not

The strongest claim in this submission is §2.5 of `claude_run_eval_improvement.md`: **73% of
judge disagreement is systematic rather than sampling noise**, which relocates the defect
from the grader to the criteria. Both judges behind that number are Claude models. The
obvious objection is that this is a Claude-family artefact, and a Gemini judge is the
obvious answer to it.

I decided the objection is better answered a different way, and that the run was the weaker
buy:

**It does not isolate what it appears to isolate.** A Gemini judge disagreeing with Sonnet
tells you the two models differ — on instruction-following, on verbosity handling, on
calibration — and criterion ambiguity is only one candidate explanation among several. The
comparison confounds *judge family* with *judge capability* with *criterion ambiguity*, and
with n=18 conversations there is no way to separate them. I would have bought a number I
could not interpret.

**A same-family third judge tests the actual claim more cleanly.** The claim is that
ambiguity is a stable property of *specific items*, not of a judge. The sharp test is
whether a third judge disagrees **disproportionately on the same items** where the first two
disagreed. That holds judge family fixed and varies only the judge, so a positive result is
attributable to the items. I ran that instead (Sonnet-4-5 as third judge, **$3.64**), and it
came back informative: the third judge is **at chance** on contested items (49 vs 43,
binomial p = 0.60), which refutes the strongest alternative explanation — that Haiku is
simply the weaker judge and usually the wrong one (`scripts/third_judge_validation.py`).
It is the better experiment for less money.

I first wrote this up as an "8.13x enrichment" against the 5.7% rate on uncontested items.
**That ratio is withdrawn**: a third judge choosing between two verdicts the first pair
split on disagrees 50% of the time by construction, so the two rates have different ceilings
and their ratio is meaningless. The corrected reading is in
`claude_run_eval_improvement.md` §2.5.

**The free-tier rate limit made the cost unpredictable.** A trial stalled at ~48s/example,
almost certainly requests-per-minute throttling rather than a slow model. On free tier the
binding constraint is requests *per day*, so a full run is a multi-day crawl unless the key
is paid. With a fixed budget and a deadline, an experiment whose completion time I could not
predict was the wrong thing to start.

## What I would do with another day

Run it — but as a **three-way** comparison, not a swap, and on the full 40 rather than 18.
The interesting quantity is not pairwise agreement but whether the *same items* are
contentious across three judges from two families. If Gemini's disagreements concentrate on
the items Haiku and Sonnet already fight over, criterion ambiguity is established about as
firmly as this design allows. If Gemini disagrees on a largely *different* set of items,
then a meaningful share of what I have called ambiguity is judge-specific idiosyncrasy, and
§2.5 needs softening.

I would also spend the second half of that day on the repair the finding points at —
identifying ambiguous criteria on the discovery 18 and testing a rewrite on the holdout 22.
That is the one candidate improvement in this project that has not been tested, and it is
the only one whose mechanism is supported rather than refuted by the evidence in hand.

## Smaller things also skipped, with less agonising

- **MedAgentBench** remains blocked on Docker plus a manual `refsol.py` download from a
  Stanford Box link. Its `builtin` fallback grader awards 1.0 for any POST with the right
  `resourceType`, values unchecked — a hackable-grader finding for anyone who wants it.
- **The third tier (Sonnet-4-5) of the k=3 run**, ~$8.78. It feeds only the
  strictly-monotone item count, a secondary statistic. Once the vote came back a null there
  was nothing for it to inform.
- **Widening past 40 conversations.** The brief says 20–40 items is fine and not to spend the
  budget on scale. Power was never the binding constraint here — at the item level, SE(D) is
  0.0309 across 273 items, and the interventions that failed did so by margins far too large
  for sample size to be the explanation.


## Where I underinvested, and why

The brief asks that P2 and P3 get the weight and that P1 and P5 not balloon. Word counts came
out P2 4.2k, P3 5.5k, P1 2.6k, P4 2.2k, P5 2.5k — so the two that matter are the two longest,
which is what I wanted. Three deliberate under-investments:

**P1 is a survey, not an evaluation.** Three benchmarks are described from their papers,
repos and current leaderboards; only HealthBench was actually run at any scale, and
MedAgentBench was never run at all. The comparison axes are argued, but the claims about
MedAgentBench and MedCalc-Bench are second-hand. If P1 were the deliverable that mattered I
would have run a 20-item smoke test of each rather than trusting the literature.

**P5 is a one-page brief with attachments, not one page.** §0 is the page a vendor PM can act
on. The rest — full field spec, annotator rubric, QA thresholds, three worked gold examples,
qualification bar — is what the brief also asks for by name, and it does not fit on a page.
I chose completeness over the page limit and am flagging the trade rather than hiding it.

**P4 costs a plan, not a pilot.** The RL environment in §3b is designed and costed; nothing
was built. The fast path in §3a is a prompt clause I could have tested for a few dollars on
the two artefact instances, and did not, because n=2 could not have distinguished a working
clause from luck. That is the cheapest next experiment after the criterion-ambiguity repair.
