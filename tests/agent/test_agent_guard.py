"""Spec 004 "guard": `check_call` compares a tool call's arguments with the plan; pure, no model,
no langgraph. A difference is ``"<term>: <both values>"``.

The new API is imported inside each test so that, before it exists, each test fails on its own.
"""

from typing import Any

import pytest

from agent.agent_support import (
    BACKTEST_ARGS,
    EXAMPLE_PLAN,
    JAN_MAR_ARGS,
    JAN_MAR_DIFFERENCE,
    JAN_ONLY_ARGS,
    OUT_OF_SCOPE_PLAN,
)
from eval_support import PRICE_TOOL_ARGS

NOV_MAR_PLAN: dict[str, Any] = {**EXAMPLE_PLAN, "months": ["11", "12", "01", "02", "03"]}


def _check(plan: dict[str, Any], tool: str, arguments: dict[str, Any]) -> list[str]:
    from weather_pricer_mcp.agent.guard import check_call
    from weather_pricer_mcp.agent.plan import Plan

    return check_call(Plan.model_validate(plan), tool, arguments)


def _without(arguments: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in arguments.items() if k != key}


@pytest.mark.parametrize(
    ("plan", "tool", "arguments"),
    [
        (EXAMPLE_PLAN, "price_contract", PRICE_TOOL_ARGS),
        (EXAMPLE_PLAN, "price_contract", JAN_ONLY_ARGS),
        (EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "city": "London"}),
        (EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "city": "LONDON"}),
        (EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "strike_hdd_deg_c": 400}),
        (EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "tick_gbp_per_deg_c": 20}),
        (
            {**EXAMPLE_PLAN, "strike_hdd_deg_c": 400.0, "tick_gbp_per_deg_c": 20.0},
            "price_contract",
            {**PRICE_TOOL_ARGS, "strike_hdd_deg_c": 400, "tick_gbp_per_deg_c": 20},
        ),
        (
            NOV_MAR_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "first_month": "2023-11", "last_month": "2024-03"},
        ),
        (
            {**EXAMPLE_PLAN, "months": ["12", "01"]},
            "price_contract",
            {**PRICE_TOOL_ARGS, "first_month": "2023-12", "last_month": "2024-01"},
        ),
        (EXAMPLE_PLAN, "run_backtest", BACKTEST_ARGS),
        # run_backtest: only first_season_year is checked among the seasons (decision 7).
        (
            {**EXAMPLE_PLAN, "last_season_year": 2010, "target_season_year": 2011},
            "run_backtest",
            BACKTEST_ARGS,
        ),
        # Extra arguments the plan has no term for are not checked.
        (EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "cap_gbp": 1000.0, "ou_seed": 7}),
    ],
    ids=[
        "example-args",
        "jan-2024",
        "city-title-case",
        "city-upper-case",
        "strike-int-equals-float",
        "tick-int-equals-float",
        "plan-floats-call-ints",
        "nov-mar-2023-11..2024-03",
        "dec-jan-wrapping",
        "backtest-match",
        "backtest-ignores-last-and-target-season",
        "unplanned-arguments",
    ],
)
def test_check_call_matching_arguments_pass(
    plan: dict[str, Any], tool: str, arguments: dict[str, Any]
) -> None:
    assert _check(plan, tool, arguments) == []


@pytest.mark.parametrize(
    ("term", "plan_overrides"),
    [
        ("city", {"city": None}),
        ("contract_type", {"contract_type": None}),
        ("months", {"months": None}),
        ("strike_hdd_deg_c", {"strike_hdd_deg_c": None}),
        ("tick_gbp_per_deg_c", {"tick_gbp_per_deg_c": None}),
        ("first_season_year", {"first_season_year": None}),
        ("last_season_year", {"last_season_year": None}),
        ("target_season_year", {"target_season_year": None}),
    ],
)
def test_check_call_null_plan_term_is_never_a_difference(
    term: str, plan_overrides: dict[str, Any]
) -> None:
    # The call differs from the example plan in every term; only the null one may pass.
    arguments = {
        **PRICE_TOOL_ARGS,
        "city": "paris",
        "contract_type": "put",
        "first_month": "2024-02",
        "last_month": "2024-04",
        "strike_hdd_deg_c": 999.0,
        "tick_gbp_per_deg_c": 1.0,
        "first_season_year": 1980,
        "last_season_year": 2000,
        "target_season_year": 2001,
    }

    differences = _check({**EXAMPLE_PLAN, **plan_overrides}, "price_contract", arguments)

    assert all(not d.startswith(f"{term}:") for d in differences), differences


def test_check_call_null_target_season_passes_a_call_without_one() -> None:
    plan = {**EXAMPLE_PLAN, "target_season_year": None}

    assert _check(plan, "price_contract", _without(JAN_ONLY_ARGS, "target_season_year")) == []


def test_check_call_out_of_scope_plan_checks_nothing() -> None:
    plan = {**EXAMPLE_PLAN, "in_scope": False}

    assert _check(plan, "price_contract", {**JAN_MAR_ARGS, "city": "paris"}) == []
    assert _check(OUT_OF_SCOPE_PLAN, "price_contract", {**JAN_MAR_ARGS, "city": "paris"}) == []


@pytest.mark.parametrize("tool", ["list_cities", "describe_methods"])
def test_check_call_list_cities_and_describe_methods_are_never_guarded(tool: str) -> None:
    assert _check(EXAMPLE_PLAN, tool, {}) == []
    assert _check(EXAMPLE_PLAN, tool, {"city": "paris", "first_month": "2024-03"}) == []


def test_check_call_jan_plan_jan_mar_call_names_months_with_both_values() -> None:
    assert _check(EXAMPLE_PLAN, "price_contract", JAN_MAR_ARGS) == [JAN_MAR_DIFFERENCE]


@pytest.mark.parametrize(
    ("plan", "tool", "arguments", "terms"),
    [
        (
            NOV_MAR_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "first_month": "2023-11", "last_month": "2025-03"},
            ["months"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "first_month": "2024-02", "last_month": "2024-02"},
            ["months"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "first_month": "2023-12", "last_month": "2024-01"},
            ["months"],
        ),
        (EXAMPLE_PLAN, "price_contract", _without(PRICE_TOOL_ARGS, "first_month"), ["months"]),
        (EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "city": "paris"}, ["city"]),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "strike_hdd_deg_c": 450.0},
            ["strike_hdd_deg_c"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "tick_gbp_per_deg_c": 10.0},
            ["tick_gbp_per_deg_c"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "first_season_year": 1990},
            ["first_season_year"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "last_season_year": 2022},
            ["last_season_year"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**PRICE_TOOL_ARGS, "target_season_year": 2025},
            ["target_season_year"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            _without(PRICE_TOOL_ARGS, "target_season_year"),
            ["target_season_year"],
        ),
        (
            EXAMPLE_PLAN,
            "price_contract",
            {**JAN_MAR_ARGS, "city": "paris", "strike_hdd_deg_c": 450.0},
            ["city", "months", "strike_hdd_deg_c"],
        ),
        (EXAMPLE_PLAN, "run_backtest", {**BACKTEST_ARGS, "city": "paris"}, ["city"]),
        (
            EXAMPLE_PLAN,
            "run_backtest",
            {**BACKTEST_ARGS, "first_month": "2023-11", "last_month": "2024-03"},
            ["months"],
        ),
        (
            EXAMPLE_PLAN,
            "run_backtest",
            {**BACKTEST_ARGS, "strike_hdd_deg_c": 450},
            ["strike_hdd_deg_c"],
        ),
        (
            EXAMPLE_PLAN,
            "run_backtest",
            {**BACKTEST_ARGS, "tick_gbp_per_deg_c": 10},
            ["tick_gbp_per_deg_c"],
        ),
        (
            EXAMPLE_PLAN,
            "run_backtest",
            {**BACKTEST_ARGS, "first_season_year": 1995},
            ["first_season_year"],
        ),
    ],
    ids=[
        "nov-mar-2023-11..2025-03",
        "feb-instead-of-jan",
        "dec-jan-instead-of-jan",
        "first-month-missing",
        "city",
        "strike",
        "tick",
        "first-season",
        "last-season",
        "target-season",
        "target-season-missing",
        "three-terms",
        "backtest-city",
        "backtest-months",
        "backtest-strike",
        "backtest-tick",
        "backtest-first-season",
    ],
)
def test_check_call_mismatch_names_each_differing_term(
    plan: dict[str, Any], tool: str, arguments: dict[str, Any], terms: list[str]
) -> None:
    differences = _check(plan, tool, arguments)

    assert sorted(d.split(":", 1)[0] for d in differences) == sorted(terms), differences


def test_check_call_nov_mar_window_too_long_names_both_values() -> None:
    arguments = {**PRICE_TOOL_ARGS, "first_month": "2023-11", "last_month": "2025-03"}

    (difference,) = _check(NOV_MAR_PLAN, "price_contract", arguments)

    assert "11..03" in difference
    assert "2023-11..2025-03" in difference


@pytest.mark.parametrize(
    ("arguments", "plan_value", "call_value"),
    [
        ({**PRICE_TOOL_ARGS, "city": "paris"}, "london", "paris"),
        ({**PRICE_TOOL_ARGS, "strike_hdd_deg_c": 450.0}, "400", "450"),
        ({**PRICE_TOOL_ARGS, "first_season_year": 1990}, "1991", "1990"),
    ],
    ids=["city", "strike", "first-season"],
)
def test_check_call_difference_shows_the_plan_and_call_values(
    arguments: dict[str, Any], plan_value: str, call_value: str
) -> None:
    (difference,) = _check(EXAMPLE_PLAN, "price_contract", arguments)

    assert plan_value in difference
    assert call_value in difference


def test_rejection_text_is_the_spec_message_with_one_line_per_difference() -> None:
    from weather_pricer_mcp.agent.guard import rejection_text

    text = rejection_text([JAN_MAR_DIFFERENCE, "city: the plan says london; the call asks paris"])

    assert text.splitlines() == [
        "agent guard: call not sent to the pricer. It differs from the plan:",
        f"- {JAN_MAR_DIFFERENCE}",
        "- city: the plan says london; the call asks paris",
        "Correct the arguments, or say in your answer why they differ.",
    ]


@pytest.mark.parametrize(
    ("term", "value", "shown"),
    [
        ("strike_hdd_deg_c", "400", 'the plan says 400; the call asks "400"'),
        ("tick_gbp_per_deg_c", "20", 'the plan says 20; the call asks "20"'),
        ("first_season_year", "1991", 'the plan says 1991; the call asks "1991"'),
    ],
    ids=["strike", "tick", "season"],
)
def test_check_call_string_number_is_shown_quoted_so_the_difference_is_visible(
    term: str, value: str, shown: str
) -> None:
    # Review: "400" and 400 must not look the same in the message the model reads.
    (difference,) = _check(EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, term: value})
    assert difference == f"{term}: {shown}"


def test_check_call_fractional_strike_is_shown_exactly() -> None:
    plan = {**EXAMPLE_PLAN, "strike_hdd_deg_c": 400.25}
    (difference,) = _check(plan, "price_contract", {**PRICE_TOOL_ARGS, "strike_hdd_deg_c": 400.5})
    assert difference == "strike_hdd_deg_c: the plan says 400.25; the call asks 400.5"


@pytest.mark.parametrize(
    "month", ["2024-0²", "２０２４-01", "2024-1", "2024/01", "", 202401, None], ids=repr
)
def test_check_call_malformed_month_is_a_difference_never_an_exception(month: Any) -> None:
    # Review: the guard runs on the model's raw arguments and must never raise.
    differences = _check(EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "first_month": month})
    assert [d.split(":", 1)[0] for d in differences] == ["months"]


@pytest.mark.parametrize("plan", [EXAMPLE_PLAN, OUT_OF_SCOPE_PLAN])
def test_check_call_search_docs_is_never_checked(plan: dict[str, Any]) -> None:
    # Spec 005: the agent's guard never checks search_docs, whatever its arguments.
    arguments = {"query": "London January 2024 strike 400", "top_k": 4, "city": "paris"}
    assert _check(plan, "search_docs", arguments) == []


# Spec 006 "month hint": a month that is not YYYY-MM gets a hint with no digits in it.
MONTH_FORMAT_HINT = "; first_month and last_month must be YYYY-MM"


def test_check_call_month_not_yyyy_mm_adds_the_format_hint() -> None:
    arguments = {**PRICE_TOOL_ARGS, "first_month": "01", "last_month": "01"}

    assert _check(EXAMPLE_PLAN, "price_contract", arguments) == [
        "months: the plan says 01..01; the call asks 01..01; "
        "first_month and last_month must be YYYY-MM"
    ]


@pytest.mark.parametrize(
    ("first_month", "last_month"),
    [(None, "2024-01"), ("2024-01", 202401)],
    ids=["first-month-none", "last-month-int"],
)
def test_check_call_missing_or_int_month_ends_with_the_format_hint(
    first_month: Any, last_month: Any
) -> None:
    arguments = {**PRICE_TOOL_ARGS, "first_month": first_month, "last_month": last_month}

    (difference,) = _check(EXAMPLE_PLAN, "price_contract", arguments)

    assert difference.startswith("months:")
    assert difference.endswith(MONTH_FORMAT_HINT)


def test_check_call_yyyy_mm_wrong_window_keeps_message_without_hint() -> None:
    # Guard rail: a well-formed but wrong window keeps today's message exactly.
    assert _check(EXAMPLE_PLAN, "price_contract", JAN_MAR_ARGS) == [JAN_MAR_DIFFERENCE]
    assert "YYYY-MM" not in JAN_MAR_DIFFERENCE


def test_check_call_month_format_hint_has_no_digit() -> None:
    # Spec 004: the guard adds no new numbers; the hint is what follows today's message.
    arguments = {**PRICE_TOOL_ARGS, "first_month": "01", "last_month": "01"}
    today = "months: the plan says 01..01; the call asks 01..01"

    (difference,) = _check(EXAMPLE_PLAN, "price_contract", arguments)

    assert difference.startswith(today)
    hint = difference.removeprefix(today)
    assert hint != ""
    assert not any(c.isdigit() for c in hint), hint


@pytest.mark.parametrize(
    "month", ["2024-0²", "２０２４-01", "2024-1", "2024/01", "", 202401, None], ids=repr
)
def test_check_call_malformed_month_gets_the_format_hint_never_an_exception(month: Any) -> None:
    differences = _check(EXAMPLE_PLAN, "price_contract", {**PRICE_TOOL_ARGS, "first_month": month})

    assert len(differences) == 1, differences
    assert differences[0].startswith("months:")
    assert differences[0].endswith(MONTH_FORMAT_HINT)
