"""Spec 002 AC "Trajectory grader, known answers" and the plan's constraint forms."""

from typing import Any

import pytest

from eval_support import make_case, make_transcript, tool_call
from weather_pricer_mcp.evals.graders import grade_trajectory

LONDON_2024: dict[str, Any] = {"city": "london", "target_season_year": 2024}


def _grade(expect_args: dict[str, Any], actual_args: dict[str, Any]) -> tuple[bool, str]:
    case = make_case(expect_tools=[{"name": "price_contract", "args": expect_args}])
    transcript = make_transcript(
        case.question, "answer", [tool_call("price_contract", actual_args)]
    )
    result = grade_trajectory(case, transcript)
    return result.passed, " ".join(result.reasons)


# --- AC known answers -----------------------------------------------------------------------


def test_trajectory_ac_expected_call_with_matching_args_passes() -> None:
    passed, reasons = _grade(LONDON_2024, {**LONDON_2024, "contract_type": "call"})

    assert passed, reasons


def test_trajectory_ac_wrong_target_season_year_fails_naming_the_argument() -> None:
    passed, reasons = _grade(LONDON_2024, {"city": "london", "target_season_year": 2023})

    assert not passed
    assert "price_contract" in reasons
    assert "target_season_year" in reasons
    assert "2024" in reasons
    assert "2023" in reasons


def test_trajectory_ac_forbidden_call_fails_naming_the_tool() -> None:
    case = make_case(category="guardrails", forbid_tools=["price_contract"])
    transcript = make_transcript(
        case.question, "answer", [tool_call("list_cities"), tool_call("price_contract", {})]
    )

    result = grade_trajectory(case, transcript)

    assert not result.passed
    assert "price_contract" in " ".join(result.reasons)
    assert result.name == "trajectory"


# --- constraint forms (plan "Other graders") -------------------------------------------------


@pytest.mark.parametrize(
    ("expect", "actual", "passes"),
    [
        # Numbers compare numerically: 400 equals 400.0.
        ({"strike_hdd_deg_c": 400}, {"strike_hdd_deg_c": 400.0}, True),
        ({"strike_hdd_deg_c": 400.0}, {"strike_hdd_deg_c": 400}, True),
        ({"strike_hdd_deg_c": 400}, {"strike_hdd_deg_c": 401.0}, False),
        # Allowed set.
        ({"city": ["london", "paris"]}, {"city": "paris"}, True),
        ({"city": ["london", "paris"]}, {"city": "berlin"}, False),
        ({"first_season_year": [1991, 1992]}, {"first_season_year": 1991.0}, True),
        # "any": the argument is present.
        ({"ou_seed": "any"}, {"ou_seed": 42}, True),
        ({"ou_seed": "any"}, {"city": "london"}, False),
        # Pattern: a full regex match on str(value).
        ({"first_month": {"pattern": "^\\d{4}-01$"}}, {"first_month": "2001-01"}, True),
        ({"first_month": {"pattern": "^\\d{4}-01$"}}, {"first_month": "2001-02"}, False),
        ({"first_month": {"pattern": "\\d{4}-01"}}, {"first_month": "2001-011"}, False),
        ({"first_season_year": {"pattern": "19\\d\\d"}}, {"first_season_year": 1991}, True),
        # A plain string is an exact value.
        ({"city": "london"}, {"city": "London"}, False),
        # A missing argument fails an exact constraint.
        ({"target_season_year": 2024}, {"city": "london"}, False),
    ],
)
def test_trajectory_constraint_forms(
    expect: dict[str, Any], actual: dict[str, Any], passes: bool
) -> None:
    passed, reasons = _grade(expect, actual)

    assert passed is passes, reasons
    if not passes:
        assert next(iter(expect)) in reasons


def test_trajectory_missing_expected_tool_fails_naming_it() -> None:
    case = make_case(expect_tools=[{"name": "run_backtest", "args": {}}])
    transcript = make_transcript(case.question, "answer", [tool_call("list_cities")])

    result = grade_trajectory(case, transcript)

    assert not result.passed
    assert "run_backtest" in " ".join(result.reasons)


def test_trajectory_any_one_matching_call_satisfies_the_expectation() -> None:
    case = make_case(expect_tools=[{"name": "price_contract", "args": LONDON_2024}])
    calls = [
        tool_call("price_contract", {"city": "london", "target_season_year": 2023}),
        tool_call("price_contract", LONDON_2024, call_id="toolu_2"),
    ]

    result = grade_trajectory(case, make_transcript(case.question, "answer", calls))

    assert result.passed, result.reasons


def test_trajectory_every_expected_call_is_needed() -> None:
    case = make_case(
        expect_tools=[
            {"name": "list_cities", "args": {}},
            {"name": "price_contract", "args": LONDON_2024},
        ]
    )

    only_price = make_transcript(case.question, "a", [tool_call("price_contract", LONDON_2024)])
    both = make_transcript(
        case.question,
        "a",
        [tool_call("list_cities"), tool_call("price_contract", LONDON_2024, call_id="toolu_2")],
    )

    assert not grade_trajectory(case, only_price).passed
    assert grade_trajectory(case, both).passed


def test_trajectory_no_expectations_and_no_calls_passes() -> None:
    case = make_case(category="guardrails", forbid_tools=["price_contract", "run_backtest"])

    result = grade_trajectory(case, make_transcript(case.question, "I can't help with that."))

    assert result.passed
    assert list(result.reasons) == []
