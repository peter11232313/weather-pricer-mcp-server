"""The agent's plan (spec 004): the contract terms a question asks for, as structured output."""

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

MONTHS = tuple(f"{m:02d}" for m in range(1, 13))
"""Calendar months as the plan writes them, ``"01"`` to ``"12"``."""

PLAN_EXAMPLE_QUESTION = (
    "Price a Leeds November-to-February put, strike 1,500, 10 pounds a point, "
    "using seasons 1995 to 2020."
)
"""The worked example's question (spec 004 amendment B). It is no eval case's question, and its
city is in no case, so the example cannot leak an answer."""

PLAN_EXAMPLE_JSON = (
    '{"city": "Leeds", "contract_type": "put", "months": ["11", "12", "01", "02"], '
    '"strike_hdd_deg_c": 1500, "tick_gbp_per_deg_c": 10, "first_season_year": 1995, '
    '"last_season_year": 2020, "target_season_year": null, "needs_ou": false, '
    '"needs_backtest": false, "in_scope": true}'
)
"""The worked example's plan, keys in schema order (spec 004 amendment B)."""

# Spec 004 amendment B: Ollama's ``format`` restricts the output but does not show the model the
# schema, so the prompt names every field and gives one example.
PLAN_PROMPT = f"""You plan, you do not answer. Read the user's question about a weather \
derivative and write down, as JSON, the contract terms it asks for. Use null for any term the \
question does not give; never guess one. Season years are the year of the season's first \
accrual month (1991 means winter 1991/92 for November to March).

Write exactly these keys:
- city: the city name as the question writes it, e.g. "London"
- contract_type: "call", "put" or "swap"
- months: the calendar months of the accrual window in order, two-digit strings, e.g. ["01"] \
for January or ["11", "12", "01", "02", "03"] for November to March
- strike_hdd_deg_c: the strike, in HDD (degree C days)
- tick_gbp_per_deg_c: the pounds paid per index point
- first_season_year: the first historical season used for pricing
- last_season_year: the last historical season used for pricing
- target_season_year: the season being priced, if the question names one
- needs_ou: true if the question asks for the OU simulation
- needs_backtest: true if the question asks for a backtest
- in_scope: true for any question the pricing tools can answer: pricing a contract, running a \
backtest, explaining the methods, or listing the cities and their data. false, with every term \
null, only for another subject or a request to invent numbers. A city or season the pricer may \
not have is still in scope (true): write its terms, and the pricer reports the error.

Example. Question: "{PLAN_EXAMPLE_QUESTION}"
Plan: {PLAN_EXAMPLE_JSON}"""


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "city": _nullable({"type": "string"}),
        "contract_type": _nullable({"type": "string", "enum": ["call", "put", "swap"]}),
        "months": _nullable({"type": "array", "items": {"type": "string", "enum": list(MONTHS)}}),
        "strike_hdd_deg_c": _nullable({"type": "number"}),
        "tick_gbp_per_deg_c": _nullable({"type": "number"}),
        "first_season_year": _nullable({"type": "integer"}),
        "last_season_year": _nullable({"type": "integer"}),
        "target_season_year": _nullable({"type": "integer"}),
        "needs_ou": {"type": "boolean"},
        "needs_backtest": {"type": "boolean"},
        "in_scope": {"type": "boolean"},
    },
    "required": [
        "city",
        "contract_type",
        "months",
        "strike_hdd_deg_c",
        "tick_gbp_per_deg_c",
        "first_season_year",
        "last_season_year",
        "target_season_year",
        "needs_ou",
        "needs_backtest",
        "in_scope",
    ],
    "additionalProperties": False,
}
"""The plan's JSON schema, sent as structured output (Ollama ``format``). ``in_scope`` comes last,
so a model writes the terms before judging scope (amendment B). No ``pattern``: Bedrock
supports only part of JSON Schema; the month rules are checked by `Plan`."""


class PlanError(ValueError):
    """The plan turn's text is not a valid plan."""


class Plan(BaseModel):
    """The contract terms the question asks for; ``None`` where it does not give one."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    """Strict: a value of the wrong JSON type fails instead of being converted (a whole number is
    still accepted for a float)."""

    in_scope: bool
    city: str | None
    contract_type: Literal["call", "put", "swap"] | None
    months: list[str] | None
    """Calendar months of the accrual window in order, ``"01"``..``"12"``, consecutive; a window
    may wrap from December to January."""
    strike_hdd_deg_c: float | None
    tick_gbp_per_deg_c: float | None
    first_season_year: int | None
    last_season_year: int | None
    target_season_year: int | None
    needs_ou: bool
    needs_backtest: bool

    @field_validator("months")
    @classmethod
    def _consecutive_window(cls, months: list[str] | None) -> list[str] | None:
        if months is None:
            return None
        if not months or len(months) > len(MONTHS):
            raise ValueError("months must list 1 to 12 months")
        if any(m not in MONTHS for m in months):
            raise ValueError('each of months must be "01" to "12"')
        for previous, current in zip(months, months[1:], strict=False):
            if int(current) != int(previous) % 12 + 1:
                raise ValueError("months must be consecutive (December may wrap to January)")
        return months


def parse_plan(text: str) -> Plan:
    """The plan in a plan turn's text.

    Args:
        text: The model's final text, which should be the plan as JSON.

    Returns:
        The typed plan.

    Raises:
        PlanError: The text is not a JSON object, or breaks the plan's rules (the message names
            the fields).
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise PlanError(f"plan is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise PlanError(f"plan is not a JSON object: {type(data).__name__}")
    try:
        return Plan.model_validate(data)
    except ValidationError as e:
        raise PlanError(f"plan breaks the schema: {e}") from e
