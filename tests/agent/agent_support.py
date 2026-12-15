"""Shared helpers for the spec 004 agent tests: the spec's example plan, scripted plan turns and
the tool-call arguments the guard tests vary. Offline: no model, no network, no langgraph.
"""

import json
from typing import Any

from eval_support import PRICE_TOOL_ARGS, text_response
from weather_pricer_mcp.evals.model import ModelResponse

# The spec 004 example plan (for num-jan-2024-ou), as the model would write it.
EXAMPLE_PLAN: dict[str, Any] = {
    "in_scope": True,
    "city": "london",
    "contract_type": "call",
    "months": ["01"],
    "strike_hdd_deg_c": 400,
    "tick_gbp_per_deg_c": 20,
    "first_season_year": 1991,
    "last_season_year": 2023,
    "target_season_year": 2024,
    "needs_ou": True,
    "needs_backtest": False,
}

# A plan with no terms: the question is out of scope (spec 004 "plan").
OUT_OF_SCOPE_PLAN: dict[str, Any] = {
    **{k: None for k in EXAMPLE_PLAN},
    "in_scope": False,
    "needs_ou": False,
    "needs_backtest": False,
}

# The example price_contract call, but for a January to March window: the guard must reject it.
JAN_MAR_ARGS: dict[str, Any] = {
    **PRICE_TOOL_ARGS,
    "first_month": "2024-01",
    "last_month": "2024-03",
}

# The example price_contract call for 2024-01..2024-01: matches the example plan.
JAN_ONLY_ARGS: dict[str, Any] = {
    **PRICE_TOOL_ARGS,
    "first_month": "2024-01",
    "last_month": "2024-01",
}

# A run_backtest call matching the example plan's city, months, price terms and first season.
BACKTEST_ARGS: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400,
    "tick_gbp_per_deg_c": 20,
    "first_season_year": 1991,
    "first_target_season_year": 2020,
    "last_target_season_year": 2024,
}

# The spec's example rejection line for JAN_MAR_ARGS against EXAMPLE_PLAN.
JAN_MAR_DIFFERENCE = "months: the plan says 01..01; the call asks 2024-01..2024-03"


def plan_response(plan: dict[str, Any] | str = EXAMPLE_PLAN) -> ModelResponse:
    """The plan turn: a final text turn holding the plan as JSON (or ``plan`` as raw text)."""
    return text_response(plan if isinstance(plan, str) else json.dumps(plan))


def result_text(content: Any) -> str:
    """A tool_result's content as text: the string itself, or its text blocks joined."""
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if b.get("type") == "text")


def tool_result_for(messages: list[dict[str, Any]], tool_use_id: str) -> dict[str, Any]:
    """The tool_result block answering ``tool_use_id`` in a request's messages."""
    for message in messages:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, list):
            continue
        for block in content:
            if block.get("type") == "tool_result" and block.get("tool_use_id") == tool_use_id:
                return dict(block)
    raise AssertionError(f"no tool_result for {tool_use_id!r} in the request")
