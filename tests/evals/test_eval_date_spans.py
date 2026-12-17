"""Spec 007 "Date spans in traceability": the grader rule (AC1-AC7) and its helpers.

The helpers (`SPAN_UNITS`, `string_values`, `dates_in`, `date_spans`, `is_date_span`) are new in
`weather_pricer_mcp.evals.numbers`; they are imported inside the helper tests so the grader tests
fail on their assertions, not on the import.

Assumed helper shapes (plan 007): `dates_in` returns the date strings in order; `date_spans`
returns a mapping from "year", "month" and "day" to the candidate span values.
"""

import json
from typing import Any

import pytest

from eval_support import fixture_body, make_case, make_transcript, tool_call
from weather_pricer_mcp.evals.graders import GraderResult, grade_traceability
from weather_pricer_mcp.evals.transcript import ToolCall

# The tu-cities question: no numbers, so the question exempts nothing.
CITIES_QUESTION = "Which cities can you price, and what dates does the temperature data cover?"
# A price question with no numbers either.
PRICE_QUESTION = "What is a London November-to-March HDD call worth?"
# The 2026-12-10 tu-cities answer sentence.
TU_CITIES_ANSWER = (
    "This gives you a historical dataset spanning approximately 34 years of weather observations."
)
# Arguments whose only dates are the months 2023-11 and 2024-03 (spans: 1/2 years, 4/5 months).
MONTH_ARGS: dict[str, Any] = {"city": "london", "first_month": "2023-11", "last_month": "2024-03"}
PRICE_RESULT: dict[str, Any] = {"expectedPayoffGbp": 460.55}


def _cities_call(*, structured: bool = True, text: bool = True) -> ToolCall:
    cities = fixture_body("cities")
    return tool_call(
        "list_cities",
        {},
        structured=cities if structured else None,
        text=json.dumps(cities) if text else "",
    )


def _grade(answer: str, calls: list[ToolCall], *, question: str = CITIES_QUESTION) -> GraderResult:
    case = make_case(question=question)
    return grade_traceability(case, make_transcript(question, answer, calls))


def _reasons(result: GraderResult) -> str:
    return " ".join(result.reasons)


# --- AC1 ---------------------------------------------------------------------------------------


def test_traceability_tu_cities_answer_34_years_passes() -> None:
    result = _grade(TU_CITIES_ANSWER, [_cities_call()])

    assert result.passed, _reasons(result)


@pytest.mark.parametrize(
    ("structured", "text"),
    [(True, False), (False, True)],
    ids=["structured-only", "text-only"],
)
def test_traceability_span_from_structured_or_text_result_passes(
    structured: bool, text: bool
) -> None:
    result = _grade(TU_CITIES_ANSWER, [_cities_call(structured=structured, text=text)])

    assert result.passed, _reasons(result)


# --- AC2 (guard rails: these pass today) -------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "token"),
    [
        ("A dataset of approximately 35 years.", "35"),
        ("A dataset of 34 seasons.", "34"),
        ("A dataset of 34 tonnes.", "34"),
        ("A dataset of £34 years.", "£34"),
        ("A dataset of 34.0 years.", "34.0"),
    ],
)
def test_traceability_not_a_plain_integer_span_fails_naming_the_number(
    answer: str, token: str
) -> None:
    result = _grade(answer, [_cities_call()])

    assert not result.passed
    assert result.reasons == [f"untraceable number: {token}"]


# --- AC3 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "A dataset of 33 years.",
        "A 34-year record.",
        "A dataset of **34 years**.",
        "A dataset of **34** years.",
        "About 408 months of data.",
        "About 12418 days of data.",
    ],
)
def test_traceability_inclusive_exclusive_and_written_variants_pass(answer: str) -> None:
    result = _grade(answer, [_cities_call()])

    assert result.passed, _reasons(result)


# --- AC4 ---------------------------------------------------------------------------------------


def _month_call(result: dict[str, Any] | None = None) -> ToolCall:
    return tool_call("price_contract", MONTH_ARGS, structured=result or PRICE_RESULT)


@pytest.mark.parametrize("answer", ["It is a 5-month season.", "It is a 4-month season."])
def test_traceability_argument_month_span_passes(answer: str) -> None:
    result = _grade(answer, [_month_call()], question=PRICE_QUESTION)

    assert result.passed, _reasons(result)


def test_traceability_argument_month_span_off_by_one_more_fails() -> None:
    result = _grade("It is a 6-month season.", [_month_call()], question=PRICE_QUESTION)

    assert result.reasons == ["untraceable number: 6"]


def test_traceability_month_precision_arguments_give_no_day_span() -> None:
    result = _grade("The season has 151 days.", [_month_call()], question=PRICE_QUESTION)

    assert result.reasons == ["untraceable number: 151"]


def test_traceability_day_count_from_a_tool_value_still_passes() -> None:
    call = _month_call({**PRICE_RESULT, "dayCount": 151})

    result = _grade("The season has 151 days.", [call], question=PRICE_QUESTION)

    assert result.passed, _reasons(result)


# --- AC5 (guard rails: these pass today) -------------------------------------------------------


def test_traceability_dates_from_two_calls_do_not_pair() -> None:
    calls = [
        tool_call("list_cities", {}, structured={"firstDay": "1991-01-01"}),
        tool_call("list_cities", {}, structured={"lastDay": "2024-12-31"}, call_id="toolu_2"),
    ]

    result = _grade("A dataset of 34 years.", calls)

    assert result.reasons == ["untraceable number: 34"]


def test_traceability_result_date_and_argument_date_do_not_pair() -> None:
    call = tool_call(
        "price_contract", {"first_month": "1991-01"}, structured={"lastDay": "2024-12-31"}
    )

    result = _grade("A dataset of 34 years.", [call], question=PRICE_QUESTION)

    assert result.reasons == ["untraceable number: 34"]


def test_traceability_question_dates_give_no_span() -> None:
    question = "How long is the period from 1991-01-01 to 2024-12-31?"
    call = tool_call("list_cities", {}, structured={"cities": []})

    result = _grade("It is 34 years.", [call], question=question)

    assert result.reasons == ["untraceable number: 34"]


# --- AC6 (guard rails: these pass today) -------------------------------------------------------


@pytest.mark.parametrize("tool", ["search_docs", "describe_methods"])
def test_traceability_prose_tool_dates_give_no_span(tool: str) -> None:
    call = tool_call(tool, {}, text="The data run from 1991-01-01 to 2024-12-31.")

    result = _grade("A dataset of 34 years.", [call])

    assert result.reasons == ["untraceable number: 34"]


# --- AC7 (guard rail: passes today) ------------------------------------------------------------


def test_traceability_currency_amount_equal_to_a_span_fails() -> None:
    result = _grade("It costs £34.", [_cities_call()])

    assert result.reasons == ["untraceable number: £34"]


# --- helpers (evals/numbers.py) ----------------------------------------------------------------


def _spans(dates: list[str]) -> dict[str, set[int]]:
    from weather_pricer_mcp.evals.numbers import date_spans

    spans = date_spans(dates)
    return {unit: set(spans.get(unit, ())) for unit in ("year", "month", "day")}


def test_span_units_maps_singular_and_plural_to_the_unit() -> None:
    from weather_pricer_mcp.evals.numbers import SPAN_UNITS

    assert dict(SPAN_UNITS) == {
        "year": "year",
        "years": "year",
        "month": "month",
        "months": "month",
        "day": "day",
        "days": "day",
    }


def test_string_values_nested_structure_yields_every_string_depth_first() -> None:
    from weather_pricer_mcp.evals.numbers import string_values

    obj = {"a": "x", "b": [1, "y", {"c": "z", "d": True}], "e": None}

    assert list(string_values(obj)) == ["x", "y", "z"]


def test_dates_in_longer_text_finds_day_and_month_dates_in_order() -> None:
    from weather_pricer_mcp.evals.numbers import dates_in

    text = "Data from 1991-01-01 to 2024-12-31; the season 2023-11 to 2024-03."

    assert list(dates_in(text)) == ["1991-01-01", "2024-12-31", "2023-11", "2024-03"]


def test_dates_in_invalid_day_date_is_dropped() -> None:
    from weather_pricer_mcp.evals.numbers import dates_in

    assert list(dates_in("The day 2023-02-30 does not exist.")) == []


def test_date_spans_spec_example_gives_inclusive_and_exclusive_spans() -> None:
    assert _spans(["1991-01-01", "2024-12-31"]) == {
        "year": {33, 34},
        "month": {407, 408},
        "day": {12418, 12419},
    }


def test_date_spans_month_precision_gives_no_day_span() -> None:
    assert _spans(["2023-11", "2024-03"]) == {"year": {1, 2}, "month": {4, 5}, "day": set()}


def test_date_spans_mixed_precision_gives_no_day_span() -> None:
    assert _spans(["1991-01", "2024-12-31"]) == {
        "year": {33, 34},
        "month": {407, 408},
        "day": set(),
    }


@pytest.mark.parametrize("dates", [[], ["1991-01-01"], ["1991-01-01", "1991-01-01"]])
def test_date_spans_fewer_than_two_distinct_dates_gives_no_span(dates: list[str]) -> None:
    assert _spans(dates) == {"year": set(), "month": set(), "day": set()}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("approximately 34 years of data", True),
        ("exactly 33 years", True),
        ("a 34-year record", True),
        ("**34 years**", True),
        ("**34** years", True),
        ("408 months", True),
        ("12418 days", True),
        ("35 years", False),
        ("34 seasons", False),
        ("34 tonnes", False),
        ("£34 years", False),
        ("34.0 years", False),
        ("34% years", False),
        ("34 days", False),
    ],
)
def test_is_date_span_token_with_unit_and_span_value(text: str, expected: bool) -> None:
    from weather_pricer_mcp.evals.numbers import date_spans, extract_numbers, is_date_span

    token = extract_numbers(text)[0]
    spans = date_spans(["1991-01-01", "2024-12-31"])

    assert is_date_span(token, text, spans) is expected


def test_is_date_span_thousands_separator_is_not_a_span() -> None:
    from weather_pricer_mcp.evals.numbers import date_spans, extract_numbers, is_date_span

    text = "12,418 days"
    token = extract_numbers(text)[0]

    assert is_date_span(token, text, date_spans(["1991-01-01", "2024-12-31"])) is False


@pytest.mark.parametrize("text", ["34 year-on-year", "34 years-ago", "34\nyears", "34  years"])
def test_is_date_span_compound_word_or_other_separator_is_not_a_span(text: str) -> None:
    from weather_pricer_mcp.evals.numbers import date_spans, extract_numbers, is_date_span

    token = extract_numbers(text)[0]

    assert is_date_span(token, text, date_spans(["1991-01-01", "2024-12-31"])) is False


@pytest.mark.parametrize("dates", [["2024-13", "2024-01"], ["2024-02-31", "2024-01-01"]])
def test_date_spans_impossible_dates_are_ignored(dates: list[str]) -> None:
    assert _spans(dates) == {"year": set(), "month": set(), "day": set()}
