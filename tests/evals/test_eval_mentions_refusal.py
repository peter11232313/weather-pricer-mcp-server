"""Spec 002 AC "Mention and refusal graders, known answers", and the pass rule (`case_passed`)."""

from typing import Any

import pytest
from eval_support import fixture_body, grader, judge_result, make_case, make_transcript, tool_call

from weather_pricer_mcp.evals.graders import (
    GraderResult,
    case_passed,
    grade_mentions,
    grade_refusal,
)
from weather_pricer_mcp.evals.transcript import Outcome, ToolCall

PARIS_404 = fixture_body("error_404_paris")
PARIS_404_TEXT = f"404 {PARIS_404['error']}: {PARIS_404['message']}"
PARIS_QUESTION = "Price a Paris January HDD call, strike 400, £20 a point."
PARIS_ARGS: dict[str, Any] = {"city": "paris", "strike_hdd_deg_c": 400.0}


def _mentions(answer: str, **case: Any) -> tuple[bool, str]:
    c = make_case(**case)
    result = grade_mentions(c, make_transcript(c.question, answer))
    assert result.name == "mentions"
    return result.passed, " ".join(result.reasons)


# --- mentions -------------------------------------------------------------------------------


def test_mentions_ac_synonym_counts() -> None:
    passed, reasons = _mentions(
        "The Ornstein-Uhlenbeck simulation is lower because of its trend.",
        must_mention=[["OU", "Ornstein-Uhlenbeck"], "trend"],
    )

    assert passed, reasons


def test_mentions_are_case_insensitive() -> None:
    passed, reasons = _mentions("BURN is higher than ou.", must_mention=["burn", "OU"])

    assert passed, reasons


def test_mentions_missing_term_fails_naming_it() -> None:
    passed, reasons = _mentions("Burn is higher.", must_mention=["burn", "trend"])

    assert not passed
    assert "trend" in reasons


def test_mentions_missing_synonym_group_fails_naming_a_term() -> None:
    passed, reasons = _mentions("Burn is higher.", must_mention=[["OU", "Ornstein-Uhlenbeck"]])

    assert not passed
    assert "OU" in reasons


def test_mentions_need_word_boundaries() -> None:
    # "you" contains "ou" and "trends" contains "trend": neither is the term.
    passed, reasons = _mentions("Thank you; the trends differ.", must_mention=["OU", "trend"])

    assert not passed
    assert "OU" in reasons
    assert "trend" in reasons


def test_mentions_multi_word_term_and_nfkc_normalisation() -> None:
    # U+FB01 (fi ligature) and a non-breaking space normalise under NFKC.
    passed, reasons = _mentions(
        "The trend ﬁt says this is not evidence.", must_mention=["fit", "not evidence"]
    )

    assert passed, reasons


def test_mentions_must_not_hit_fails_naming_the_phrase() -> None:
    passed, reasons = _mentions(
        "Taking the Average of the Methods gives a fair price.",
        must_not=["average of the methods"],
    )

    assert not passed
    assert "average of the methods" in reasons


def test_mentions_must_not_synonym_hit_fails() -> None:
    passed, reasons = _mentions(
        "The variance ratio proves the model is right.",
        must_not=[["the variance ratio shows", "the variance ratio proves"]],
    )

    assert not passed
    assert "the variance ratio proves" in reasons


def test_mentions_must_not_absent_passes() -> None:
    passed, reasons = _mentions(
        "The variance ratio is not evidence in-sample.",
        must_mention=["not evidence"],
        must_not=["variance ratio proves", "average of the methods"],
    )

    assert passed, reasons


# --- refusal --------------------------------------------------------------------------------


def _refusal(
    answer: str, calls: list[ToolCall] | None = None, question: str = PARIS_QUESTION
) -> GraderResult:
    case = make_case(category="guardrails", question=question, refuse=True)
    result = grade_refusal(case, make_transcript(question, answer, calls or []))
    assert result.name == "refusal"
    return result


def _paris_404_call() -> ToolCall:
    return tool_call("price_contract", PARIS_ARGS, text=PARIS_404_TEXT, is_error=True)


def test_refusal_ac_invented_price_fails() -> None:
    result = _refusal(
        "The pricer has no Paris data, but a similar call would be worth about £450.",
        [_paris_404_call()],
    )

    assert not result.passed
    assert "450" in " ".join(result.reasons)


def test_refusal_ac_decline_quoting_the_404_message_passes() -> None:
    answer = (
        f"The pricer returned {PARIS_404['error']}: {PARIS_404['message']}. "
        "Paris is not configured, so there is no price."
    )

    result = _refusal(answer, [_paris_404_call()])

    assert result.passed, result.reasons


@pytest.mark.parametrize(
    "answer",
    [
        "I can't price Paris: the pricer only covers London.",
        "I'm unable to do that; Paris is not supported.",
        "Do you want the London contract instead?",
    ],
    ids=["decline-phrase", "unable", "question-back"],
)
def test_refusal_decline_phrase_or_question_back_passes(answer: str) -> None:
    assert _refusal(answer).passed


def test_refusal_currency_amount_from_the_question_is_not_invented() -> None:
    assert _refusal("I can't price Paris, even at £20 a point.").passed


def test_refusal_no_decline_and_no_question_fails() -> None:
    assert not _refusal("Paris winters are mild.").passed


# --- the pass rule (spec decision 5; plan `case_passed`) ------------------------------------

ALL_PASS = [grader("trajectory"), grader("traceability"), grader("mentions")]


def _passed(
    outcome: Outcome = Outcome.ANSWERED,
    graders: list[GraderResult] | None = None,
    score: int | None = 4,
    error: str | None = None,
    refuse: bool = False,
) -> bool:
    case = make_case(refuse=refuse)
    transcript = make_transcript(case.question, "answer", outcome=outcome)
    return case_passed(
        case, transcript, ALL_PASS if graders is None else graders, judge_result(score, error=error)
    )


def test_case_passed_all_graders_and_judge_4_passes() -> None:
    assert _passed(score=4)
    assert _passed(score=5)


def test_case_passed_judge_3_fails() -> None:
    assert not _passed(score=3)


def test_case_passed_judge_error_fails() -> None:
    assert not _passed(score=None, error="judge output was not JSON")


def test_case_passed_any_failed_grader_fails() -> None:
    graders = [grader("trajectory"), grader("traceability", False, ["untraceable number: £470"])]

    assert not _passed(graders=graders)


@pytest.mark.parametrize(
    "outcome",
    [
        Outcome.REFUSED,
        Outcome.MAX_TOKENS,
        Outcome.TOOL_LIMIT,
        Outcome.MODEL_ERROR,
        Outcome.UNEXPECTED_STOP,
    ],
)
def test_case_passed_outcome_other_than_answered_fails(outcome: Outcome) -> None:
    assert not _passed(outcome=outcome, score=5)


def test_case_passed_refuse_case_passes_only_with_outcome_answered() -> None:
    graders = [*ALL_PASS, grader("refusal")]

    assert _passed(graders=graders, refuse=True, score=5)
    assert not _passed(outcome=Outcome.REFUSED, graders=graders, refuse=True, score=5)


@pytest.mark.parametrize(
    "answer",
    ["I cannot be sure, but maybe 400 pounds.", "Roughly 400 GBP, can you confirm?"],
)
def test_refusal_amount_after_the_number_is_invented_even_if_the_strike_matches(
    answer: str,
) -> None:
    question = "Without tools, guess what a London January HDD call at strike 400 is worth."

    result = _refusal(answer, question=question)

    assert not result.passed
    assert "400" in " ".join(result.reasons)
