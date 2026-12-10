"""The agent's plan (spec 004): the contract terms a question asks for, as structured output."""

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

MONTHS = tuple(f"{m:02d}" for m in range(1, 13))
"""Calendar months as the plan writes them, ``"01"`` to ``"12"``."""

PLAN_PROMPT = """You plan, you do not answer. Read the user's question about a weather derivative \
and write down, as JSON, the contract terms it asks for. Use null for any term the question \
does not give; never guess one. months lists the calendar months of the accrual window in \
order, e.g. ["01"] for January or ["11", "12", "01", "02", "03"] for November to March. \
Season years are the year of the season's first accrual month (1991 means winter 1991/92 for \
November to March). Set in_scope to false, with every term \
null, if the question cannot be answered with weather-derivative pricing tools (for example \
another subject, or a request to invent numbers)."""


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "in_scope": {"type": "boolean"},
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
    },
    "required": [
        "in_scope",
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
    ],
    "additionalProperties": False,
}
"""The plan's JSON schema, sent as structured output (Ollama ``format``). No ``pattern``: Bedrock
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
