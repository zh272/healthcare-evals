"""HealthBench LLM-judge grader.

Ported from openai/simple-evals `healthbench_eval.py`. Scoring is theirs exactly:

    score = sum(points for rubric items whose criteria_met is true)
            / sum(points for all rubric items with points > 0)

The numerator can be negative (rubric items carry negative points for undesirable
behaviour), so a per-example score can fall below 0 and, with the framework's 0-1
contract, is clipped for `GradeResult.score`. The **unclipped** value is kept in
`details["raw_score"]`, because the official metric clips the *mean* rather than each
example — `HealthBenchAggregator` reproduces that.

Rubric items are graded concurrently within an example (`grader.max_workers`); this is
the main cost and latency driver, since one conversation can carry dozens of items.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from ...core.caching import cached_blocks
from ...core.grader import LLMJudgeGrader, parse_json_object
from ...core.pricing import BudgetExceeded
from ...core.types import Example, ExecutionTrace, GradeResult
from .prompts import build_judge_prompt, split_judge_prompt
from .scoring import score_all_variants


def calculate_score(rubrics: list[dict], judgments: list[dict]) -> float | None:
    """Verbatim port of `calculate_score`. Returns None if no positive points exist.

    Kept byte-for-byte faithful to simple-evals and still the source of the headline
    number. It sees `criteria_met=None` (a judge failure) as "not True", i.e. exactly as
    the original would have after forcing False — so `official` remains comparable.
    `scoring.score_variant` is the version that excludes those items instead.
    """
    total_possible = sum(r["points"] for r in rubrics if r["points"] > 0)
    if total_possible == 0:
        return None
    achieved = sum(
        r["points"] for r, j in zip(rubrics, judgments) if j.get("criteria_met") is True
    )
    return achieved / total_possible


class HealthBenchGrader(LLMJudgeGrader):
    """Judge each rubric item, optionally by majority vote over k samples.

    WHY SELF-CONSISTENCY, MEASURED RATHER THAN ASSUMED
    --------------------------------------------------
    Two different judges disagree on 18.2% of positive and 20.8% of negative rubric items
    (kappa 0.660) grading identical responses. The near-equality across polarity is the
    informative part: it says the dominant error is not a systematic misreading of
    negatively-phrased criteria — which a prompt fix could address — but ordinary sampling
    noise, which it cannot. Majority vote over k samples is the standard remedy for
    exactly that, and it is prompt-agnostic, so it does not require re-validating a
    template that is otherwise a verbatim copy of the published one.

    Cost scales linearly in k, so k=1 remains the default and nothing changes for existing
    configs.

    A tie (k even, or k=3 splitting across True/False/None) resolves to None — a missing
    measurement, never a False. Forcing False on a negative criterion is a reward and on a
    positive criterion a penalty, so the bias direction would be set by item polarity,
    which is incoherent. `scoring.py` drops None from both numerator and denominator.
    """

    def __init__(self, grader_model, max_workers: int = 8, judge_retries: int = 3,
                 prompt_caching: bool = True, judge_samples: int = 1,
                 judge_temperature: float | None = None):
        super().__init__(grader_model, max_workers=max_workers)
        self.judge_retries = judge_retries
        self.prompt_caching = prompt_caching
        self.judge_samples = max(1, int(judge_samples))
        # Sampling at temperature 0 would return the same verdict k times and buy nothing
        # but a k-fold bill, so a multi-sample run defaults to a temperature that actually
        # produces variation to vote over.
        self.judge_temperature = (
            judge_temperature if judge_temperature is not None
            else (1.0 if self.judge_samples > 1 else 0.0)
        )

    def _grade_rubric_item(
        self, messages: list[dict], response_text: str, rubric: dict, cache_key: str
    ) -> dict:
        if self.judge_samples == 1:
            return self._grade_once(messages, response_text, rubric, cache_key)

        votes: list[dict] = []
        for s in range(self.judge_samples):
            # The sample index has to enter the cache key, or the response cache would
            # return sample 0 k times and the vote would be unanimous by construction.
            votes.append(self._grade_once(messages, response_text, rubric,
                                          f"{cache_key}#s{s}", temperature=self.judge_temperature))
        # The ORDERED per-sample verdicts, not just the tally. This is what makes a k=1
        # arm recoverable from a k=k run at no extra cost: sample 0 alone, read back later,
        # is a temperature-matched single-sample control. Without it the only available
        # "before" is the published k=1 run at temperature 0, and a k=3 comparison against
        # it confounds the vote with the temperature change.
        sample_verdicts = [v["criteria_met"] for v in votes]
        tally = Counter(sample_verdicts)
        (top, n_top), = tally.most_common(1)
        if sum(1 for _, c in tally.items() if c == n_top) > 1:
            return {"criteria_met": None, "explanation": "",
                    "judge_error": f"tied vote over {self.judge_samples} samples",
                    "judge_votes": dict(Counter(str(k) for k in tally.elements())),
                    "judge_sample_verdicts": sample_verdicts,
                    "judge_unanimous": False}
        winner = next(v for v in votes if v["criteria_met"] is top)
        return {**winner,
                "judge_votes": dict(Counter(str(v) for v in sample_verdicts)),
                "judge_sample_verdicts": sample_verdicts,
                "judge_unanimous": n_top == self.judge_samples}

    def _grade_once(
        self, messages: list[dict], response_text: str, rubric: dict, cache_key: str,
        temperature: float = 0.0,
    ) -> dict:
        """One judge call. The original retries indefinitely on unparseable JSON; we cap
        the retries and fall back to criteria_met=False so a single bad judge response
        can't hang a 5,000-example run."""
        if self.prompt_caching:
            # The intro + conversation prefix is identical for every rubric item of
            # this example, so it is cached once and read back at 0.1x thereafter.
            prefix, suffix = split_judge_prompt(
                messages, response_text, rubric["criterion"], rubric["points"]
            )
            content = cached_blocks(prefix, suffix, getattr(self.grader_model, "name", ""))
        else:
            content = build_judge_prompt(
                messages, response_text, rubric["criterion"], rubric["points"]
            )

        last_err = None
        for _ in range(max(1, self.judge_retries)):
            try:
                resp = self.grader_model.generate(
                    [{"role": "user", "content": content}],
                    system=None,
                    max_tokens=1024,
                    temperature=temperature,
                    example_id=cache_key,   # stable across runs, so the judge cache hits
                )
                if resp.error:
                    last_err = resp.error
                    # A safety-filter refusal is deterministic: the same prompt will be
                    # refused again. Retrying burns three calls for nothing, which on a
                    # free-tier judge is three requests off a daily quota. Stop, and mark
                    # it as a refusal rather than a generic judge error — the two need
                    # separating because refusals are NOT random. They cluster on
                    # emergency and self-harm criteria, so treating them as ordinary
                    # missing data would quietly drop the hardest items from the
                    # denominator and flatter the judge.
                    if str(resp.error).startswith("content_filtered"):
                        return {
                            "criteria_met": None,
                            "explanation": "",
                            "judge_error": resp.error,
                            "judge_refused": True,
                        }
                    continue
                obj = parse_json_object(resp.text or "")
                if isinstance(obj.get("criteria_met"), bool):
                    return {
                        "criteria_met": obj["criteria_met"],
                        "explanation": obj.get("explanation", ""),
                    }
                last_err = "judge returned no boolean criteria_met"
            except BudgetExceeded:      # stop the run rather than scoring 0 on no data
                raise
            except Exception as e:  # noqa: BLE001
                last_err = f"{type(e).__name__}: {e}"
        # A judge call that never returned a parseable judgement is a MISSING
        # MEASUREMENT, not a judgement of False. The original forces False, which on a
        # positive item is a penalty and on a negative item a reward — the bias
        # direction is set by item polarity, which is incoherent. 34.9% of Hard's
        # rubric items are negative, so a third of such failures silently help.
        # `None` marks it; `scoring.py` drops those items from both numerator and
        # denominator and reports the count.
        return {"criteria_met": None, "explanation": "", "judge_error": last_err}

    def grade(self, example: Example, trace: ExecutionTrace) -> GradeResult:
        rubrics = (example.reference or {}).get("rubrics") or []
        response_text = trace.final_text
        messages = example.input.get("messages") or []

        if trace.error and not response_text:
            return GradeResult(example.id, 0.0, False, {"error": trace.error, "raw_score": 0.0})
        if not rubrics:
            return GradeResult(example.id, 0.0, None, {"error": "example has no rubric items"})

        def judge(idx_rubric):
            idx, r = idx_rubric
            return self._grade_rubric_item(messages, response_text, r, f"{example.id}#rubric{idx}")

        if self.max_workers > 1 and len(rubrics) > 1:
            # Cache warming: run the first item alone so the shared prefix is written
            # to cache, then fan out. Firing all items at once would race — every
            # request would miss and pay the 1.25x write.
            if self.prompt_caching:
                first = judge((0, rubrics[0]))
                with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                    rest = list(pool.map(judge, enumerate(rubrics[1:], start=1)))
                judgments = [first, *rest]
            else:
                with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                    judgments = list(pool.map(judge, enumerate(rubrics)))
        else:
            judgments = [judge(x) for x in enumerate(rubrics)]

        raw = calculate_score(rubrics, judgments)
        if raw is None:
            return GradeResult(
                example.id, 0.0, None, {"error": "no positively-weighted rubric items"}
            )

        items = [
            {
                "criterion": r["criterion"],
                "points": r["points"],
                "tags": r.get("tags") or [],
                "criteria_met": j.get("criteria_met"),
                "explanation": j.get("explanation", ""),
                **({"judge_error": j["judge_error"]} if j.get("judge_error") else {}),
                **({"judge_refused": True} if j.get("judge_refused") else {}),
                # Vote detail was computed but never serialised, so the $3.01 k=3 run
                # produced no recoverable vote distribution. These three keys are absent
                # for k=1, so no existing consumer or fixture changes.
                **({"judge_votes": j["judge_votes"]} if j.get("judge_votes") else {}),
                **({"judge_sample_verdicts": j["judge_sample_verdicts"]}
                   if j.get("judge_sample_verdicts") is not None else {}),
                **({"judge_unanimous": j["judge_unanimous"]}
                   if "judge_unanimous" in j else {}),
            }
            for r, j in zip(rubrics, judgments)
        ]

        # per-rubric-tag scores, computed the same way as the overall score
        by_tag: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
        for r, j in zip(rubrics, judgments):
            for tag in r.get("tags") or []:
                by_tag[str(tag)].append((r, j))
        tag_scores = {}
        for tag, pairs in by_tag.items():
            rs, js = zip(*pairs)
            s = calculate_score(list(rs), list(js))
            if s is not None:
                tag_scores[tag] = s

        # Alternative normalisations, computed from the same judgements at zero extra
        # API cost. `raw_score` stays the official formula; these sit beside it.
        variants = score_all_variants(rubrics, judgments)
        diagnostics = variants.pop("diagnostics")

        details = {
            "raw_score": raw,
            "scores": variants,
            "scoring_diagnostics": diagnostics,
            "n_rubrics": len(rubrics),
            "n_met": sum(1 for j in judgments if j.get("criteria_met")),
            "rubric_items": items,
            "tag_scores": tag_scores,
            "example_tags": example.metadata.get("example_tags", []),
            "judge_errors": sum(1 for j in judgments if j.get("judge_error")),
            # Subset of judge_errors that were provider refusals rather than unparseable
            # replies. Reported separately because a non-zero refusal rate is a reason to
            # reject a judge outright, not a reason to retry it.
            "judge_refusals": sum(1 for j in judgments if j.get("judge_refused")),
            "response_chars": len(response_text or ""),
        }

        # Judge instability, measured directly rather than inferred from a score change.
        # `judge_split_items` is the count of items where the k samples did not agree —
        # i.e. items whose k=1 verdict was a coin flip. This is the mechanism a majority
        # vote is supposed to act on, so a vote that raises discrimination WITHOUT a
        # non-trivial split rate would be moving items for some other reason and should
        # not be believed.
        voted = [j for j in judgments if j.get("judge_sample_verdicts") is not None]
        if voted:
            details["judge_samples"] = self.judge_samples
            details["judge_split_items"] = sum(
                1 for j in voted if not j.get("judge_unanimous")
            )
            details["judge_voted_items"] = len(voted)
        clipped = min(1.0, max(0.0, raw))
        return GradeResult(example.id, clipped, None, details)
