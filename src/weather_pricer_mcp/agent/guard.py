"""The agent's argument guard (spec 004): compares a pricing call with the plan. Pure; no model.

A difference is ``"<term>: the plan says <value>; the call asks <value>"``. Values are shown as
given (``str``), never rounded or formatted as money, so the guard adds no new numbers.
"""

from typing import Any

from weather_pricer_mcp.agent.plan import Plan

GUARDED_TOOLS = frozenset({"price_contract", "run_backtest"})
"""Tools whose arguments the guard checks; any other tool passes straight through."""

_PRICE_SEASONS = ("first_season_year", "last_season_year", "target_season_year")
_BACKTEST_SEASONS = ("first_season_year",)
"""`run_backtest` has a target range the plan does not; only the first season is checked
(spec 004 decision 7)."""

_NONE = "none"


def _difference(term: str, planned: object, asked: object) -> str:
    return f"{term}: the plan says {planned}; the call asks {asked}"


def _month_index(month: object) -> int | None:
    """``YYYY-MM`` as a month count, or None when it is not one."""
    if not isinstance(month, str) or len(month) != 7 or month[4] != "-":
        return None
    year, mm = month[:4], month[5:]
    if not (year.isdigit() and mm.isdigit()) or not 1 <= int(mm) <= 12:
        return None
    return int(year) * 12 + int(mm) - 1


def _months_match(months: list[str], first: object, last: object) -> bool:
    start, end = _month_index(first), _month_index(last)
    if start is None or end is None:
        return False
    return (
        start % 12 + 1 == int(months[0])
        and end % 12 + 1 == int(months[-1])
        and end - start + 1 == len(months)
    )


def _number_equal(planned: float, asked: object) -> bool:
    if isinstance(asked, bool) or not isinstance(asked, int | float):
        return False
    return float(asked) == planned


def check_call(plan: Plan, tool_name: str, arguments: dict[str, Any]) -> list[str]:
    """The ways a tool call differs from the plan.

    Args:
        plan: The agent's plan.
        tool_name: The tool the model asked for.
        arguments: The call's arguments, as the model sent them.

    Returns:
        One difference per differing term (city, months, strike, tick, seasons); empty when the
        call may go to the MCP server. Unguarded tools, an out-of-scope plan and terms the plan
        left null are never differences; a missing argument for a planned term is one.
    """
    if tool_name not in GUARDED_TOOLS or not plan.in_scope:
        return []
    differences: list[str] = []
    if plan.city is not None:
        asked = arguments.get("city")
        if not isinstance(asked, str) or asked.casefold() != plan.city.casefold():
            differences.append(_difference("city", plan.city, _NONE if asked is None else asked))
    if plan.months is not None:
        first, last = arguments.get("first_month"), arguments.get("last_month")
        if not _months_match(plan.months, first, last):
            planned = f"{plan.months[0]}..{plan.months[-1]}"
            asked_window = f"{_NONE if first is None else first}..{_NONE if last is None else last}"
            differences.append(_difference("months", planned, asked_window))
    for term in ("strike_hdd_deg_c", "tick_gbp_per_deg_c"):
        planned_number: float | None = getattr(plan, term)
        if planned_number is not None and not _number_equal(planned_number, arguments.get(term)):
            asked = arguments.get(term)
            differences.append(_difference(term, planned_number, _NONE if asked is None else asked))
    seasons = _PRICE_SEASONS if tool_name == "price_contract" else _BACKTEST_SEASONS
    for term in seasons:
        planned_year: int | None = getattr(plan, term)
        asked = arguments.get(term)
        if planned_year is not None and (isinstance(asked, bool) or asked != planned_year):
            differences.append(_difference(term, planned_year, _NONE if asked is None else asked))
    return differences


def rejection_text(differences: list[str]) -> str:
    """The tool error the model gets for a guarded call (spec 004 "Guard rejection")."""
    lines = ["agent guard: call not sent to the pricer. It differs from the plan:"]
    lines += [f"- {d}" for d in differences]
    lines.append("Correct the arguments, or say in your answer why they differ.")
    return "\n".join(lines)
