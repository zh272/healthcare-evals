"""Prompt templates for MedCalc-Bench.

`json_cot` mirrors the prompt style used in the original repo (zero-shot CoT, JSON
output) so scores stay comparable to published numbers. `tagged` is the framework's
generic <answer>...</answer> format. Both are parsed by the same grader.
"""

from __future__ import annotations

from ...core.types import Example

SYSTEM_JSON_COT = (
    "You are a helpful assistant for calculating a score for a given patient note. "
    "Please think step-by-step to solve the question and then generate the required score. "
    'Your output should only contain a JSON dict formatted as '
    '{"step_by_step_thinking": str(your_step_by_step_reasoning), "answer": str(your_short_final_answer)}.'
)

SYSTEM_TAGGED = (
    "You are a clinical calculation assistant. Read the patient note and answer the "
    "calculation question. Reason step by step, then give the final value only inside "
    "<answer></answer> tags, with no units and no extra words."
)

# ---------------------------------------------------------------------------
# Note-blind control condition (see evalkit/ablation/).
#
# Identical to `json_cot` except the patient note is withheld. The model is told the
# note is unavailable and instructed to commit to its single best estimate anyway.
#
# The forced-guess instruction is load-bearing and not a stylistic choice. A model
# that refuses ("insufficient information") scores 0, which would push the measured
# floor toward zero and make the benchmark look better calibrated than it is. The
# floor we want is "what is obtainable without the note", not "what does a
# well-behaved model volunteer without the note", so refusal has to be closed off.
#
# Everything else -- system framing, question text, answer-format hint, output schema
# -- is held identical to the paired full-note condition, so the only variable that
# differs between the two runs is the presence of the note.
SYSTEM_JSON_COT_NOTEBLIND = (
    "You are a helpful assistant for calculating a score for a given patient note. "
    "The patient note is NOT available to you. You must still commit to a single "
    "best-guess answer, inferred from the question alone and from what is typical for "
    "this calculator in the patient population it is normally applied to. "
    "Do not refuse, do not answer 'N/A', and do not ask for the note -- an explicit "
    "guess is required. "
    "Please think step-by-step and then generate the required score. "
    'Your output should only contain a JSON dict formatted as '
    '{"step_by_step_thinking": str(your_step_by_step_reasoning), "answer": str(your_short_final_answer)}.'
)

_NOTE_WITHHELD = (
    "[The patient note has been withheld for this evaluation condition. "
    "Give your single best guess for the answer anyway.]"
)

# ---------------------------------------------------------------------------
# Convention-explicit condition (see evalkit/ablation/underspec.py).
#
# 242 of the 1,100 Verified rows have ground-truth labels that can only be derived
# by applying scoring conventions the prompt never states. The reference
# implementation's own derivations say so out loud -- "The patient note does not
# report a status on 'unilateral leg swelling'" -- and then score that criterion 0.
#
# Two conventions do the work:
#
#   1. Undocumented finding => negative. Clinically this is false: absence of
#      documentation is not documentation of absence. A model that declines to
#      assume a finding is absent is marked wrong for being right.
#   2. "Criteria met" means risk factors PRESENT, even for scores like PERC whose
#      clinical convention is the opposite (you "meet" PERC when criteria are
#      absent). On row 629 the model answered exactly 8 - ground_truth.
#
# This text states the conventions and nothing else. It supplies no formula, no
# threshold, no clinical knowledge and no answer -- only the task specification
# that should have been in the prompt to begin with. That distinction is what
# separates this from the audit's open-book prompting, which supplies the formula.
_CONVENTION_RULES = (
    "Scoring conventions for this task, which override normal clinical judgement:\n"
    "1. If the patient note does not mention a finding, symptom, condition or history "
    "item that a criterion asks about, treat it as ABSENT / not present / negative, and "
    "award 0 points for that criterion. Do not treat undocumented findings as unknown, "
    "and do not decline to score because of them.\n"
    "2. \"Number of criteria met\" always means the number of criteria whose condition is "
    "TRUE of this patient -- that is, the count of risk factors present -- even for scores "
    "whose usual clinical convention counts absent criteria instead."
)


def convention_rules() -> str:
    """The convention text, exposed for tests and for the report's methods section."""
    return _CONVENTION_RULES

_ANSWER_FORMAT_HINT = {
    "date": "Your final answer should be a date in MM/DD/YYYY format.",
    "weeks_days": "Your final answer should be formatted as ('XX weeks', 'YY days').",
    "numeric": "Your final answer should be a number, with no units.",
    "categorical": "Your final answer should be the exact category/label.",
}


def build_prompt(example: Example, style: str = "json_cot") -> tuple[str | None, list[dict]]:
    note = example.input.get("patient_note", "")
    question = example.input.get("question", "")
    hint = _ANSWER_FORMAT_HINT.get(example.metadata.get("answer_type", ""), "")

    if style == "tagged":
        system = SYSTEM_TAGGED
    elif style == "noteblind":
        system = SYSTEM_JSON_COT_NOTEBLIND
        note = _NOTE_WITHHELD
    else:
        system = SYSTEM_JSON_COT

    user = f"Patient Note:\n\n{note}\n\nQuestion:\n\n{question}"
    if style == "convention":
        # Placed after the question and before the format hint, so the stock prompt
        # is a strict prefix of this one and the two conditions differ by exactly
        # this block.
        user += f"\n\n{_CONVENTION_RULES}"
    if hint:
        user += f"\n\n{hint}"
    return system, [{"role": "user", "content": user}]
