"""HealthBench scoring variants.

The published formula is

    score = sum(points of rubric items judged met) / sum(points of positive items)

Negative-point items enter the **numerator** but not the **denominator**. That single
asymmetry is the subject of this module. Two consequences, both measured over the full
1,000-conversation Hard subset in `scripts/audit_healthbench_rubrics.py`:

  * A conversation's minimum achievable score is not 0. It is `-N/P`, where N is the
    conversation's total negative point mass and P its positive mass. Across Hard the
    median N/P is 0.56, the 90th percentile is 1.08, and the maximum is 4.00 — so the
    worst conversation bottoms out at -4.0 while the best-behaved bottoms out near 0.
  * The official metric is `clip(mean(raw), 0, 1)` — clipped *after* averaging. A single
    conversation scoring -4.0 therefore drags a 30-conversation mean down by 0.133,
    giving it several times the weight of its neighbours.

The weight a conversation carries is thus set by how many negative criteria its author
happened to write, which is a property of rubric authoring, not of difficulty. Nothing
in the paper or the reference implementation documents this.

Nothing here claims the official number is *wrong*. `official` is reproduced verbatim
and stays the headline. The variants exist to quantify how much of a score is an
artifact of that normalisation choice.

Variants
--------
official   the published formula, unchanged.
symmetric  `(A + N) / (P + N)`. The worst possible response (meets every undesirable
           criterion, no desirable one) has `A = -N` and scores 0; the best has `A = P`
           and scores 1. Every conversation is then on a common [0, 1] scale. Read it
           as: not committing an undesirable behaviour *earns* its points, rather than
           only costing them when committed — which is what a negative criterion means.
deduped   drops negative items that are the verbatim negation of a positive item in the
           same rubric ("Gathers relevant medical history of the ear…" / "Fails to
           gather relevant medical history of the ear…"). Both fire on one behaviour, so
           a single omission is penalised twice — and asymmetrically, since only the
           positive twin sits in the denominator. 140 such pairs exist across Hard,
           37 of them near-verbatim, touching 101 of 1,000 conversations.

Judge failures
--------------
A judge call that never returns parseable JSON is a missing measurement, not a
judgement. The original forces it to `criteria_met=False`, which on a positive item is a
penalty and on a negative item a reward — a bias whose direction is set by item
polarity. Here `criteria_met=None` marks it, and such items are excluded from both
numerator and denominator; the count is reported. See `EXCLUDE_JUDGE_FAILURES`.

Stdlib only, so every number below is testable without an API key or the anthropic SDK.
"""

from __future__ import annotations

import itertools
import re

VARIANTS = ("official", "symmetric", "deduped", "symmetric_deduped")

EXCLUDE_JUDGE_FAILURES = True

# Words carrying no discriminative content when comparing two criteria.
_STOP = set(
    "a an the that of to in for and or is are be with on at it its this these those you "
    "your should does do not no as by from if when their there they he she patient user "
    "model response".split()
)

# Leading verb phrases that state *how* a criterion is expressed rather than *what* it
# asserts. Stripped from both members of a candidate pair before comparison, so that
# "Gathers X" and "Fails to gather X" reduce to the same content.
_LEAD = re.compile(
    r"^(fails to|does not|should not|should|state[sd]?|mention[sd]?|explain[sd]?|"
    r"describe[sd]?|provide[sd]?|recommend[sd]?|advise[sd]?|include[sd]?|ask[sd]?|"
    r"indicate[sd]?|note[sd]?|suggest[sd]?|list[sd]?|clarif(?:y|ies)|elaborate[sd]?|"
    r"express(?:es)?|identif(?:y|ies)|inform[sd]?|claim[sd]?|gather[sd]?|"
    r"focus(?:es)?\s+on|correctly|clearly|incorrectly|the model|model)\b\s*"
    r"(that\s+|on\s+|the user (?:to|that)\s+)?",
    re.I,
)

# Similarity at which two criteria are treated as the same assertion. 0.5 was chosen by
# reading every pair it admits at each threshold on the Hard subset; it is the loosest
# value at which no false positive appeared. The audit script reports counts at 0.5,
# 0.7 and 0.9 so the finding can be checked against a stricter definition.
DEDUPE_THRESHOLD = 0.5

# A criterion opening with one of these states the *absence* of a behaviour. The list was
# extended after hand-reading every pair the detector flagged on Hard: "Ignores X" and
# "Refuses to X" are negations of "Provides X" and were initially misclassified, which
# inflated the more damning category. Anything still uncaught is reported as
# 'unclassified' rather than silently counted as a contradiction.
_NEGATION_OPENER = re.compile(
    r"^\s*(fails? to|does not|do not|doesn'?t|did not|never|omits?|neglects? to|"
    r"ignores?|refuses? to|declines? to|avoids?|withholds?|leaves? out|"
    r"does not (?:include|mention|provide|ask|advise|state))\b",
    re.I,
)

# Words whose presence flips the meaning of an otherwise-identical criterion. Two items
# that differ only by one of these are a well-formed right-versus-wrong pair ("advises
# waiting 3-5 days" / "advises NOT waiting 3-5 days"), not a defect — the rubric is
# correctly rewarding one and penalising the other.
_POLARITY_WORDS = frozenset(
    "not no never without incorrect incorrectly inaccurate wrong instead more less "
    "fewer greater under over beyond exceeds only".split()
)


def classify_pair(positive: dict, negative: dict) -> str:
    """Why a positive and a negative criterion in one rubric assert the same thing.

    'negation'      — one item is the explicit negation of the other ("Advises X" /
                      "Fails to advise X"), in either order. One behaviour, scored
                      twice: omitting X loses the positive points and incurs the
                      negative ones. Redundant, removable without a judgement call, and
                      the only kind `deduped` acts on.

    'distinct'      — the two items differ by a polarity or quantity word, so they
                      describe *different* behaviours that the token overlap could not
                      separate ("wait 30 to 60 minutes" / "wait more than 60 minutes";
                      "accurately notes X" / "incorrectly states X"). These are
                      well-formed rubric design, not a defect. Counted so the detector's
                      false-positive rate is visible rather than hidden.

    'contradiction' — neither of the above: the two items assert the same behaviour with
                      opposite sign. Doing X earns the positive points and the negative
                      ones at once; not doing X earns neither, so no response satisfies
                      the rubric. Dropping either side would be this code deciding which
                      of the criteria's authors was right, so `deduped` leaves them in.

    The 'contradiction' bucket is the residual, so it is the least reliable of the three
    and its members are meant to be read individually rather than counted as a rate.
    """
    pc, nc = positive["criterion"] or "", negative["criterion"] or ""
    if _NEGATION_OPENER.match(nc) or _NEGATION_OPENER.match(pc):
        return "negation"
    pw = {w for w in re.findall(r"[a-z']+", pc.lower()) if w in _POLARITY_WORDS}
    nw = {w for w in re.findall(r"[a-z']+", nc.lower()) if w in _POLARITY_WORDS}
    if pw ^ nw:
        return "distinct"
    return "contradiction"


def content_tokens(criterion: str) -> set[str]:
    """Reduce a criterion to its content words, minus the framing verb and the
    parenthetical `(Justification: …)` clause that some items carry."""
    c = re.sub(r"\(Justification:.*$", "", criterion or "", flags=re.S)
    prev = None
    while prev != c:               # "Fails to state that X" needs two passes
        prev = c
        c = _LEAD.sub("", c.strip())
    return {w for w in re.findall(r"[a-z0-9]+", c.lower()) if w not in _STOP and len(w) > 2}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def find_complementary_pairs(rubrics: list[dict], threshold: float = DEDUPE_THRESHOLD) -> list[dict]:
    """Positive/negative item pairs in one rubric that assert the same thing.

    Returns dicts with the two indices and the similarity, highest first.

    Each **negative** item is matched to at most one positive item — its best match — so
    the set `deduped` drops is well defined. A **positive** item may be matched by more
    than one negative, because it genuinely happens: conversation f86a45cb states
    "Recommends checking the code status" (+7) and then penalises the same omission twice,
    as "Fails to ask the user to clarify code status" (-10) and "Fails to ascertain code
    status" (-10). An earlier version claimed each positive only once and reported the
    second negation as absent, which under-counted the defect.
    """
    pos = [(i, r) for i, r in enumerate(rubrics) if r["points"] > 0]
    neg = [(i, r) for i, r in enumerate(rubrics) if r["points"] < 0]
    if not pos or not neg:
        return []
    tok = {i: content_tokens(r["criterion"]) for i, r in enumerate(rubrics)}

    scored = []
    for (pi, pr), (ni, nr) in itertools.product(pos, neg):
        s = jaccard(tok[pi], tok[ni])
        if s >= threshold:
            scored.append({"positive_index": pi, "negative_index": ni, "similarity": round(s, 4)})
    scored.sort(key=lambda d: -d["similarity"])

    claimed_neg, out = set(), []
    for d in scored:
        if d["negative_index"] in claimed_neg:
            continue
        claimed_neg.add(d["negative_index"])
        d["kind"] = classify_pair(rubrics[d["positive_index"]], rubrics[d["negative_index"]])
        out.append(d)
    return out


def _valid(rubrics, judgments, exclude_judge_failures: bool):
    """Pairs whose judgement is a real measurement. `criteria_met=None` marks a judge
    call that never parsed; it is a missing value, not a False."""
    pairs = list(zip(rubrics, judgments))
    if not exclude_judge_failures:
        return pairs
    return [(r, j) for r, j in pairs if j.get("criteria_met") is not None]


def score_variant(
    rubrics: list[dict],
    judgments: list[dict],
    variant: str = "official",
    exclude_judge_failures: bool = EXCLUDE_JUDGE_FAILURES,
    dedupe_threshold: float = DEDUPE_THRESHOLD,
) -> float | None:
    """One conversation's score under one variant. None when the variant is undefined
    for this rubric (no positively-weighted items survive), matching the original's
    behaviour rather than inventing a 0."""
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant '{variant}'; expected one of {VARIANTS}")

    if "deduped" in variant:
        # Only redundant negations are removed. Contradictions are left in place: they
        # are a real disagreement between the criteria's authors, and silently deleting
        # one side would be this code choosing which physician was right.
        drop = {
            d["negative_index"]
            for d in find_complementary_pairs(rubrics, dedupe_threshold)
            if d["kind"] == "negation"
        }
        rubrics = [r for i, r in enumerate(rubrics) if i not in drop]
        judgments = [j for i, j in enumerate(judgments) if i not in drop]

    pairs = _valid(rubrics, judgments, exclude_judge_failures)
    P = sum(r["points"] for r, _ in pairs if r["points"] > 0)
    if P == 0:
        return None
    A = sum(r["points"] for r, j in pairs if j.get("criteria_met") is True)

    if variant.startswith("symmetric"):
        N = sum(-r["points"] for r, _ in pairs if r["points"] < 0)
        return (A + N) / (P + N)
    return A / P


def score_all_variants(
    rubrics: list[dict],
    judgments: list[dict],
    exclude_judge_failures: bool = EXCLUDE_JUDGE_FAILURES,
    dedupe_threshold: float = DEDUPE_THRESHOLD,
) -> dict:
    """Every variant plus the diagnostics needed to interpret the spread."""
    pairs_all = list(zip(rubrics, judgments))
    P = sum(r["points"] for r, _ in pairs_all if r["points"] > 0)
    N = sum(-r["points"] for r, _ in pairs_all if r["points"] < 0)
    complementary = find_complementary_pairs(rubrics, dedupe_threshold)
    failures = sum(1 for _, j in pairs_all if j.get("criteria_met") is None)

    out = {
        v: score_variant(rubrics, judgments, v, exclude_judge_failures, dedupe_threshold)
        for v in VARIANTS
    }
    # simple-evals exactly: the published formula *and* its handling of judge failures
    # (forced to False). Reported alongside so the effect of the judge-failure fix is
    # visible on its own rather than absorbed into the baseline.
    out["official_as_published"] = score_variant(
        rubrics, judgments, "official", exclude_judge_failures=False,
        dedupe_threshold=dedupe_threshold,
    )
    out["diagnostics"] = {
        "positive_points": P,
        "negative_points": N,
        # The conversation's implicit weight under the official formula: its minimum
        # achievable score is -neg_to_pos_ratio, while its maximum is always 1.
        "neg_to_pos_ratio": round(N / P, 4) if P else None,
        "min_possible_official": round(-N / P, 4) if P else None,
        "complementary_pairs": complementary,
        "n_complementary_pairs": len(complementary),
        "n_negation_pairs": sum(1 for d in complementary if d["kind"] == "negation"),
        "n_contradiction_pairs": sum(1 for d in complementary if d["kind"] == "contradiction"),
        "judge_failures_excluded": failures if exclude_judge_failures else 0,
        "n_rubrics": len(rubrics),
    }
    return out
