"""Spec 002 AC "Traceability grader, known answers", plus the plan's exemptions and matches."""

import json
from typing import Any

import pytest

from eval_support import (
    PRICE_TOOL_ARGS,
    SPEC_QUESTION,
    fixture_body,
    make_case,
    make_transcript,
    tool_call,
)
from weather_pricer_mcp.evals.graders import GraderResult, grade_traceability, traceable_values
from weather_pricer_mcp.evals.transcript import ToolCall

# Spec AC: tool results containing 460.55 and 1.58.
AC_RESULT: dict[str, Any] = {"expectedPayoffGbp": 460.55, "stdErrorGbp": 1.58}
AC_ARGS: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "first_season_year": 1991,
    "last_season_year": 2023,
    "target_season_year": 2024,
}
# A question with no numbers in it, so only the rule under test can exempt a number.
PLAIN_QUESTION = "What is the London January HDD call worth?"
# Minimal arguments, so the tool arguments exempt only 400 and the city.
MINIMAL_ARGS: dict[str, Any] = {"city": "london", "strike_hdd_deg_c": 400.0}


def _grade(
    answer: str,
    calls: list[ToolCall] | None = None,
    *,
    question: str = PLAIN_QUESTION,
    methods_text: str = "",
) -> GraderResult:
    if calls is None:
        calls = [tool_call("price_contract", AC_ARGS, structured=AC_RESULT)]
    case = make_case(question=question)
    return grade_traceability(
        case, make_transcript(question, answer, calls), methods_text=methods_text
    )


def _price_call(args: dict[str, Any] | None = None, **values: Any) -> ToolCall:
    return tool_call("price_contract", args or MINIMAL_ARGS, structured={**AC_RESULT, **values})


def _reasons(result: GraderResult) -> str:
    return " ".join(result.reasons)


# --- AC known answers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "The burn price is £460.55.",
        "The burn price is £460.55 with a standard error of £1.58.",
        "The burn price is about £461 (rounded to the pound).",
        "For the call with strike 400, the target season 2024 burn price is £460.55.",
    ],
    ids=["exact", "with-se", "rounded-461", "strike-400-and-2024-exempt"],
)
def test_traceability_ac_traceable_or_exempt_answer_passes(answer: str) -> None:
    result = _grade(answer)

    assert result.passed, _reasons(result)
    assert result.name == "traceability"


def test_traceability_ac_470_fails_naming_470() -> None:
    result = _grade("The burn price is £470.")

    assert not result.passed
    assert "£470" in _reasons(result)
    assert "untraceable" in _reasons(result)


def test_traceability_ac_number_only_in_the_question_is_exempt() -> None:
    question = "I have a budget of £375. What is the London January HDD call worth?"

    result = _grade("Against your £375 budget, the burn price is £460.55.", question=question)

    assert result.passed, _reasons(result)


def test_traceability_ac_same_number_not_in_the_question_fails_naming_it() -> None:
    result = _grade("Against your £375 budget, the burn price is £460.55.")

    assert not result.passed
    assert "375" in _reasons(result)


# --- exemptions (plan "Traceability rule") ---------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "The window uses seasons 1991 to 2023 and the burn price is £460.55.",
        "Over the 1991-2023 window the burn price is £460.55.",
        "Over 1991–2023 the burn price is £460.55.",
        "For winter 2023/24 the burn price is £460.55.",
        "Since 1991 the burn price has averaged £460.55.",
        "In January 2024 the burn price is £460.55.",
        "The target year 2024 gives £460.55.",
        "The accrual month 2001-01 gives £460.55, and the data start 1991-01-01.",
        "All 3 methods agree only roughly; burn is £460.55.",
        "Burn £460.55; see G1, AR(1), coverage90 and Q95.",
        "1. Burn: £460.55\n2. Standard error: £1.58",
        "With strike 400 the burn price is £460.55.",
    ],
    ids=[
        "seasons-to",
        "year-range-hyphen",
        "year-range-en-dash",
        "yyyy-yy",
        "since",
        "month-name",
        "target-year",
        "dates",
        "bare-0-10",
        "labels",
        "list-markers",
        "tool-argument",
    ],
)
def test_traceability_exempt_numbers_pass(answer: str) -> None:
    result = _grade(answer, [_price_call()])

    assert result.passed, _reasons(result)


@pytest.mark.parametrize(
    ("answer", "token"),
    [
        ("The index total is 1999 points; burn is £460.55.", "1999"),
        ("Burn is £460.55, below £2024.", "2024"),
        ("All 11 methods agree; burn is £460.55.", "11"),
        ("Burn is £460.55, and 2024% of nothing.", "2024"),
    ],
    ids=["year-shaped-no-context", "year-with-currency", "integer-above-10", "year-with-percent"],
)
def test_traceability_non_exempt_numbers_fail_naming_the_token(answer: str, token: str) -> None:
    result = _grade(answer, [_price_call()])

    assert not result.passed
    assert token in _reasons(result)


def test_traceability_numeric_tool_arguments_are_exempt() -> None:
    args = {**MINIMAL_ARGS, "ou_paths": 2000, "ou_seed": 42}

    result = _grade("OU with seed 42 and 2,000 paths: burn £460.55.", [_price_call(args)])

    assert result.passed, _reasons(result)


# --- also traceable ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    ["The paired CRPS difference is 0.98 lower.", "The paired CRPS difference is −0.98."],
)
def test_traceability_sign_free_match_passes(answer: str) -> None:
    call = tool_call("run_backtest", MINIMAL_ARGS, structured={"pairedCrpsDiffHddDegC": -0.977})

    result = _grade(answer, [call])

    assert result.passed, _reasons(result)


def test_traceability_fraction_shown_as_percent_passes_and_wrong_percent_fails() -> None:
    call = tool_call("run_backtest", MINIMAL_ARGS, structured={"coverage90": 0.8})

    assert _grade("Coverage was 80%.", [call]).passed
    wrong = _grade("Coverage was 85%.", [call])
    assert not wrong.passed
    assert "85" in _reasons(wrong)


def test_traceability_numbers_nested_in_structured_content_count() -> None:
    call = tool_call(
        "run_backtest",
        MINIMAL_ARGS,
        structured={"summaries": [{"method": "BURN", "stats": {"payoffRmseGbp": 380.48}}]},
    )

    result = _grade("The burn RMSE is £380.48.", [call])

    assert result.passed, _reasons(result)


def test_traceability_numbers_in_result_text_count() -> None:
    call = tool_call("price_contract", MINIMAL_ARGS, structured=None, text="mean index 413.06 HDD")

    result = _grade("The mean index is 413.1 HDD.", [call])

    assert result.passed, _reasons(result)


def test_traceability_numbers_in_tool_error_messages_count() -> None:
    error = tool_call(
        "run_backtest",
        MINIMAL_ARGS,
        text="400 invalid_request: paths times targets exceeds the cap of 200000",
        is_error=True,
    )

    result = _grade("The pricer caps paths times targets at 200,000.", [error])

    assert result.passed, _reasons(result)


def test_traceability_methods_text_counts_for_non_currency_numbers() -> None:
    methods = "Example: a burn price of £512.30; a variance ratio band of 0.85 to 1.15."

    result = _grade("The band runs from 0.85 to 1.15.", [_price_call()], methods_text=methods)

    assert result.passed, _reasons(result)


def test_traceability_methods_text_currency_examples_are_not_prices() -> None:
    methods = "Example: a burn price of £512.30; a variance ratio band of 0.85 to 1.15."

    result = _grade("The burn price is £512.30.", [_price_call()], methods_text=methods)

    assert not result.passed
    assert "512.30" in _reasons(result)


def test_traceability_booleans_are_not_tool_values() -> None:
    call = tool_call("price_contract", MINIMAL_ARGS, structured={"slopeSignificant": True})

    result = _grade("Burn is £1.00.", [call])

    assert not result.passed
    assert "1.00" in _reasons(result)


def test_traceability_every_untraceable_token_is_named() -> None:
    result = _grade("Burn is £470 and normal is £480.25.")

    assert not result.passed
    assert "£470" in _reasons(result)
    assert "480.25" in _reasons(result)


def test_traceability_answer_without_numbers_passes() -> None:
    result = _grade("OU is lower because its all-year trend warms the target season.")

    assert result.passed


# --- a realistic transcript from the recorded pricer response --------------------------------

FIXTURE_ANSWER = (
    "Using seasons 1991–2023 and target season 2024 (strike 400 HDD, £20 per point):\n"
    "- Burn: £460.55 (standard error £100.85)\n"
    "- Normal: £464.90 (index mean 413.1 HDD, sd 39.8)\n"
    "- Detrended burn: £463.76; detrended normal: £468.59\n"
    "- OU simulation (2,000 paths, seed 42): £361.76 with Monte Carlo standard error £11.49; "
    "index quantiles Q05 333.3, Q50 402.4, Q95 470.8 HDD.\n"
    "OU is lower because its all-year trend of 0.030 °C per year warms 2024. The variance "
    "ratio is 1.13, within the band. 33 seasons were used."
)


def _fixture_calls() -> list[ToolCall]:
    cities = fixture_body("cities")
    price = fixture_body("price_london_jan_k400_target_ou")
    return [
        tool_call("list_cities", {}, structured=cities, text=json.dumps(cities)),
        tool_call(
            "price_contract",
            PRICE_TOOL_ARGS,
            structured=price,
            text=json.dumps(price),
            call_id="t2",
        ),
    ]


def test_traceability_recorded_price_fixture_faithful_answer_passes() -> None:
    result = _grade(FIXTURE_ANSWER, _fixture_calls(), question=SPEC_QUESTION)

    assert result.passed, _reasons(result)


def test_traceability_recorded_price_fixture_altered_ou_price_fails_naming_it() -> None:
    answer = FIXTURE_ANSWER.replace("£361.76", "£371.76")

    result = _grade(answer, _fixture_calls(), question=SPEC_QUESTION)

    assert not result.passed
    assert "371.76" in _reasons(result)
    assert "361.76" not in _reasons(result)


# --- quant review round 1 (B1, SHOULDs): signs of £ amounts, narrower exemptions -------------

SWAP_RESULT: dict[str, Any] = {"expectedPayoffGbp": -369.66}


def test_traceability_negative_swap_price_quoted_as_positive_fails() -> None:
    call = tool_call("price_contract", MINIMAL_ARGS, structured=SWAP_RESULT)

    result = _grade("The long receives £370 by burn.", [call])

    assert not result.passed
    assert "£370" in _reasons(result)


@pytest.mark.parametrize(
    "answer",
    [
        "The burn expected payoff is -£369.66.",
        "The burn expected payoff is £−370.",
        "The expected payoff is negative: £369.66 by burn.",
        "By burn the long has an expected loss of £370.",
    ],
)
def test_traceability_negative_swap_price_with_sign_or_cue_passes(answer: str) -> None:
    call = tool_call("price_contract", MINIMAL_ARGS, structured=SWAP_RESULT)

    result = _grade(answer, [call])

    assert result.passed, _reasons(result)


@pytest.mark.parametrize(
    "answer",
    [
        "By burn the long pays £370 on average.",
        "The swap is worth £369.66, and the long pays out when the index is above 1,900.",
        "Burn gives £369.66, with the index below the strike.",
    ],
)
def test_traceability_ambiguous_words_do_not_excuse_a_wrong_sign(answer: str) -> None:
    # Quant review round 2: "pays" and "below" also appear in sentences about positive payoffs.
    call = tool_call("price_contract", MINIMAL_ARGS, structured=SWAP_RESULT)

    result = _grade(answer, [call], question="Price the London Nov-Mar swap at strike 1,900.")

    assert not result.passed


def test_traceability_strike_does_not_excuse_a_currency_amount() -> None:
    result = _grade("The call is worth £400.", [_price_call()])

    assert not result.passed
    assert "£400" in _reasons(result)


def test_traceability_tick_and_cap_arguments_excuse_currency_amounts() -> None:
    args = {**MINIMAL_ARGS, "tick_gbp_per_deg_c": 20.0, "cap_gbp": 5000.0}

    result = _grade("At £20 a point, capped at £5,000, burn is £460.55.", [_price_call(args)])

    assert result.passed, _reasons(result)


@pytest.mark.parametrize(
    "answer", ["sigma U is 0 here, burn £460.55.", "0 of the seasons; burn £460.55."]
)
def test_traceability_small_integer_without_counting_noun_is_checked(answer: str) -> None:
    result = _grade(answer, [_price_call()])

    assert not result.passed
    assert "0" in _reasons(result)


def test_traceability_methods_currency_example_only_in_a_sigma_u_sentence() -> None:
    # Quant review round 2: methods-text £ figures illustrate σ_U's effect; elsewhere they would
    # let an example pass as a price.
    methods = "That range of σ_U moves the price to roughly £450 to £680."

    ok = _grade(
        "Burn is £460.55. Within sigma U's uncertainty the price could be £450 to £680.",
        methods_text=methods,
    )
    bad = _grade("Burn is £460.55; another price is £680.", methods_text=methods)

    assert ok.passed, _reasons(ok)
    assert not bad.passed


# --- code review round 1 and quant review round 3 ---------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "The expected payoff is not negative: £369.66 by burn.",
        "Unlike a call, which is never negative, burn gives £369.66.",
    ],
)
def test_traceability_negated_cue_does_not_excuse_a_wrong_sign(answer: str) -> None:
    call = tool_call("price_contract", MINIMAL_ARGS, structured=SWAP_RESULT)

    assert not _grade(answer, [call]).passed


def test_traceability_lose_is_a_negative_cue() -> None:
    call = tool_call("price_contract", MINIMAL_ARGS, structured=SWAP_RESULT)

    result = _grade("The long expects to lose £369.66 by burn and by normal.", [call])

    assert result.passed, _reasons(result)


def test_traceability_amount_written_in_pounds_is_currency_not_the_strike() -> None:
    result = _grade("The call is worth about 400 pounds.", [_price_call()])

    assert not result.passed
    assert "400 pounds" in _reasons(result)


@pytest.mark.parametrize(
    "answer",
    [
        "It isn't negative: £369.66 by burn.",
        "It is not a loss: £369.66 by burn.",
        "No, never a loss: £369.66 by burn.",
    ],
)
def test_traceability_negation_up_to_two_words_before_the_cue_counts(answer: str) -> None:
    call = tool_call("price_contract", MINIMAL_ARGS, structured=SWAP_RESULT)

    assert not _grade(answer, [call]).passed


# --- spec 005: search_docs results count like describe_methods ---------------------------------

DOCS_PASSAGE_TEXT = (
    "ERA5 is on a 0.25° grid (~28 km N-S). In the worked example the call pays £470 at a "
    "strike of 400."
)
SIGMA_U_PASSAGE_TEXT = "That range of σ_U moves the price to roughly £450 to £680."


def _docs_call(text: str) -> ToolCall:
    # The MCP text content carries £ as is (not JSON-escaped), as a real search_docs result does.
    structured = {"passages": [{"source": "README.md", "heading": "Example", "text": text}]}
    return tool_call(
        "search_docs",
        {"query": "grid"},
        structured=structured,
        text=json.dumps(structured, ensure_ascii=False),
    )


def test_traceability_search_docs_currency_is_untraceable_and_plain_number_traceable() -> None:
    result = _grade(
        "ERA5 cells are 28 km apart; the example call pays £470.",
        [_price_call(), _docs_call(DOCS_PASSAGE_TEXT)],
    )

    assert not result.passed
    assert result.reasons == ["untraceable number: £470"]


def test_traceable_values_search_docs_keeps_plain_numbers_and_drops_currency() -> None:
    transcript = make_transcript(PLAIN_QUESTION, "answer", [_docs_call(DOCS_PASSAGE_TEXT)])

    values = traceable_values(transcript)

    assert any(float(v) == 28 for v in values)
    assert not any(float(v) == 470 for v in values)


def test_traceability_search_docs_currency_does_not_join_the_sigma_u_exemption() -> None:
    result = _grade(
        "Burn is £460.55. Within sigma U's uncertainty the price could be £450 to £680.",
        [_price_call(), _docs_call(SIGMA_U_PASSAGE_TEXT)],
    )

    assert not result.passed
    assert "£450" in _reasons(result)
    assert "£680" in _reasons(result)
