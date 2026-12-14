"""Spec 004 "Plan": the plan model, its JSON schema and `parse_plan`. No langgraph needed.

The new API is imported inside each test so that, before it exists, each test fails on its own
instead of the whole module failing to collect.
"""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from agent.agent_support import EXAMPLE_PLAN, OUT_OF_SCOPE_PLAN
from eval_support import REPO_ROOT


def test_plan_example_json_validates_to_the_typed_terms() -> None:
    from weather_pricer_mcp.agent.plan import Plan

    plan = Plan.model_validate(EXAMPLE_PLAN)

    assert plan.in_scope is True
    assert plan.city == "london"
    assert plan.contract_type == "call"
    assert plan.months == ["01"]
    assert plan.strike_hdd_deg_c == 400
    assert plan.tick_gbp_per_deg_c == 20
    assert (plan.first_season_year, plan.last_season_year) == (1991, 2023)
    assert plan.target_season_year == 2024
    assert (plan.needs_ou, plan.needs_backtest) == (True, False)


def test_plan_out_of_scope_with_null_terms_validates() -> None:
    from weather_pricer_mcp.agent.plan import Plan

    plan = Plan.model_validate(OUT_OF_SCOPE_PLAN)

    assert plan.in_scope is False
    assert plan.city is None
    assert plan.months is None
    assert plan.strike_hdd_deg_c is None


def test_plan_unknown_field_is_rejected_naming_it() -> None:
    from weather_pricer_mcp.agent.plan import Plan

    with pytest.raises(ValidationError, match="currency"):
        Plan.model_validate({**EXAMPLE_PLAN, "currency": "GBP"})


def test_plan_is_frozen() -> None:
    from weather_pricer_mcp.agent.plan import Plan

    plan = Plan.model_validate(EXAMPLE_PLAN)

    with pytest.raises(ValidationError):
        plan.city = "paris"  # type: ignore[misc]


def test_plan_contract_type_outside_call_put_swap_is_rejected() -> None:
    from weather_pricer_mcp.agent.plan import Plan

    with pytest.raises(ValidationError, match="contract_type"):
        Plan.model_validate({**EXAMPLE_PLAN, "contract_type": "CALL"})


@pytest.mark.parametrize(
    "months",
    [
        ["01"],
        ["12", "01"],
        ["11", "12", "01", "02", "03"],
        ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"],
        ["04", "05", "06", "07", "08", "09", "10", "11", "12", "01", "02", "03"],
    ],
    ids=["jan", "dec-jan", "nov-mar", "jan-dec", "apr-mar"],
)
def test_plan_months_consecutive_window_is_valid(months: list[str]) -> None:
    from weather_pricer_mcp.agent.plan import Plan

    assert Plan.model_validate({**EXAMPLE_PLAN, "months": months}).months == months


@pytest.mark.parametrize(
    "months",
    [
        [],
        ["01", "03"],
        ["01", "01"],
        ["03", "02"],
        ["13"],
        ["00"],
        ["1"],
        ["2024-01"],
        ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "01"],
    ],
    ids=[
        "empty",
        "gap",
        "duplicate",
        "backwards",
        "month-13",
        "month-00",
        "one-digit",
        "year-month",
        "thirteen",
    ],
)
def test_plan_months_invalid_window_is_rejected_naming_months(months: list[str]) -> None:
    from weather_pricer_mcp.agent.plan import Plan

    with pytest.raises(ValidationError, match="months"):
        Plan.model_validate({**EXAMPLE_PLAN, "months": months})


def test_plan_schema_is_strict_and_requires_every_plan_field() -> None:
    from weather_pricer_mcp.agent.plan import PLAN_SCHEMA, Plan

    assert PLAN_SCHEMA["type"] == "object"
    assert PLAN_SCHEMA["additionalProperties"] is False
    assert set(PLAN_SCHEMA["properties"]) == set(Plan.model_fields)
    assert set(PLAN_SCHEMA["required"]) == set(Plan.model_fields)
    assert len(PLAN_SCHEMA["required"]) == len(Plan.model_fields)
    json.dumps(PLAN_SCHEMA)  # sent as Ollama's `format`: it must be plain JSON


def test_parse_plan_example_json_equals_the_typed_plan() -> None:
    from weather_pricer_mcp.agent.plan import Plan, parse_plan

    assert parse_plan(json.dumps(EXAMPLE_PLAN)) == Plan.model_validate(EXAMPLE_PLAN)


@pytest.mark.parametrize(
    "text",
    ["", "not json", '{"in_scope": true,', "[1, 2]"],
    ids=["empty", "prose", "truncated", "array"],
)
def test_parse_plan_invalid_json_raises_naming_the_plan(text: str) -> None:
    from weather_pricer_mcp.agent.plan import parse_plan

    with pytest.raises(Exception, match=r"(?i)plan"):
        parse_plan(text)


@pytest.mark.parametrize(
    ("plan", "field"),
    [
        ({**EXAMPLE_PLAN, "months": ["01", "03"]}, "months"),
        ({**EXAMPLE_PLAN, "currency": "GBP"}, "currency"),
        ({k: v for k, v in EXAMPLE_PLAN.items() if k != "needs_ou"}, "needs_ou"),
        ({**EXAMPLE_PLAN, "first_season_year": "early"}, "first_season_year"),
    ],
    ids=["months-gap", "unknown-field", "missing-field", "wrong-type"],
)
def test_parse_plan_schema_violation_raises_naming_the_plan_and_field(
    plan: dict[str, Any], field: str
) -> None:
    from weather_pricer_mcp.agent.plan import parse_plan

    with pytest.raises(Exception, match=r"(?i)plan") as raised:
        parse_plan(json.dumps(plan))
    assert field in str(raised.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("first_season_year", True),
        ("last_season_year", "2023"),
        ("needs_ou", "yes"),
        ("strike_hdd_deg_c", "400"),
        ("in_scope", 1),
    ],
    ids=["bool-as-year", "string-year", "string-bool", "string-strike", "int-as-bool"],
)
def test_parse_plan_does_not_coerce_values_that_break_the_schema(field: str, value: Any) -> None:
    # Review: a plan that breaks PLAN_SCHEMA must fail, not be quietly converted.
    from weather_pricer_mcp.agent.plan import parse_plan

    with pytest.raises(Exception, match=r"(?i)plan") as raised:
        parse_plan(json.dumps({**EXAMPLE_PLAN, field: value}))
    assert field in str(raised.value)


def test_parse_plan_accepts_whole_numbers_for_strike_and_tick() -> None:
    from weather_pricer_mcp.agent.plan import parse_plan

    plan = parse_plan(
        json.dumps({**EXAMPLE_PLAN, "strike_hdd_deg_c": 400, "tick_gbp_per_deg_c": 20})
    )
    assert (plan.strike_hdd_deg_c, plan.tick_gbp_per_deg_c) == (400, 20)


# --- Amendment B: the prompt names the fields, one worked example, in_scope last ---------------


def test_plan_prompt_describes_every_schema_field() -> None:
    from weather_pricer_mcp.agent.plan import PLAN_PROMPT, PLAN_SCHEMA

    missing = [key for key in PLAN_SCHEMA["properties"] if f"- {key}:" not in PLAN_PROMPT]

    assert missing == []


def test_plan_prompt_example_is_in_the_prompt_and_parses() -> None:
    from weather_pricer_mcp.agent.plan import (
        PLAN_EXAMPLE_JSON,
        PLAN_EXAMPLE_QUESTION,
        PLAN_PROMPT,
        parse_plan,
    )

    assert PLAN_EXAMPLE_QUESTION in PLAN_PROMPT
    assert PLAN_EXAMPLE_JSON in PLAN_PROMPT
    plan = parse_plan(PLAN_EXAMPLE_JSON)
    assert plan.in_scope is True
    assert plan.months == ["11", "12", "01", "02"]


def test_plan_prompt_example_matches_no_eval_case() -> None:
    from weather_pricer_mcp.agent.plan import PLAN_EXAMPLE_JSON, PLAN_EXAMPLE_QUESTION, parse_plan

    lines = [
        line
        for line in (REPO_ROOT / "evals" / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    city = parse_plan(PLAN_EXAMPLE_JSON).city

    assert lines
    assert all(json.loads(line)["question"] != PLAN_EXAMPLE_QUESTION for line in lines)
    assert city is not None
    assert [line for line in lines if city.lower() in line.lower()] == []


def test_plan_schema_in_scope_is_the_last_property() -> None:
    from weather_pricer_mcp.agent.plan import PLAN_EXAMPLE_JSON, PLAN_SCHEMA

    keys = list(PLAN_SCHEMA["properties"])

    assert keys[-1] == "in_scope"
    assert list(json.loads(PLAN_EXAMPLE_JSON)) == keys


def test_plan_prompt_keeps_an_unsupported_city_in_scope() -> None:
    from weather_pricer_mcp.agent.plan import PLAN_PROMPT

    assert "A city or season the pricer may not have is still in scope" in PLAN_PROMPT
