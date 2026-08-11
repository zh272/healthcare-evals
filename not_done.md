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
