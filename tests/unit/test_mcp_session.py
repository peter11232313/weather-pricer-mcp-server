"""Spec 001 through an in-memory MCP session: AC3 (tool half), AC6, AC7, AC8."""

from typing import Any

import pytest
from mcp.client import Client
from mcp.types import CallToolResult, TextContent
from support import FakePricer, failing_fake, fake_from_fixtures, load_fixture

from weather_pricer_mcp.errors import PricerError, PricerUnavailable
from weather_pricer_mcp.server import build_server

PRICE_ARGS: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "first_season_year": 1991,
    "last_season_year": 2023,
}
BACKTEST_ARGS: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "first_season_year": 1991,
    "first_target_season_year": 2020,
    "last_target_season_year": 2024,
}
# (tool, arguments, endpoint it calls)
PRICER_TOOLS: list[tuple[str, dict[str, Any], str]] = [
    ("list_cities", {}, "GET /cities"),
    ("price_contract", PRICE_ARGS, "POST /price"),
    ("run_backtest", BACKTEST_ARGS, "POST /backtest"),
]
ALL_TOOL_ARGS: list[tuple[str, dict[str, Any]]] = [
    *[(name, args) for name, args, _ in PRICER_TOOLS],
    ("describe_methods", {}),
]

TOOL_NAMES = {"list_cities", "price_contract", "run_backtest", "describe_methods"}
REQUIRED_ARGS: dict[str, set[str]] = {
    "list_cities": set(),
    "describe_methods": set(),
    "price_contract": set(PRICE_ARGS),
    "run_backtest": set(BACKTEST_ARGS),
}
OPTIONAL_ARGS: dict[str, set[str]] = {
    "list_cities": set(),
    "describe_methods": set(),
    "price_contract": {
        "cap_gbp",
        "daily_hdd_decimals",
        "base_c",
        "target_season_year",
        "ou_paths",
        "ou_seed",
    },
    "run_backtest": {
        "cap_gbp",
        "daily_hdd_decimals",
        "base_c",
        "ou_paths",
        "ou_seed",
        "include_targets",
    },
}


def _text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


async def _call(fake: FakePricer, tool: str, args: dict[str, Any]) -> CallToolResult:
    async with Client(build_server(fake)) as client:
        return await client.call_tool(tool, args)


# --- AC8: tool listing -----------------------------------------------------------------------


@pytest.mark.anyio
async def test_server_lists_exactly_the_four_tools() -> None:
    async with Client(build_server(fake_from_fixtures())) as client:
        tools = (await client.list_tools()).tools

    assert {t.name for t in tools} == TOOL_NAMES
    assert len(tools) == len(TOOL_NAMES)


@pytest.mark.anyio
@pytest.mark.parametrize("name", sorted(TOOL_NAMES))
async def test_server_tool_has_description_and_object_schema_with_required_args(
    name: str,
) -> None:
    async with Client(build_server(fake_from_fixtures())) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}

    tool = tools[name]
    assert tool.description and tool.description.strip()
    schema = tool.input_schema
    assert schema["type"] == "object"
    assert set(schema.get("required", [])) == REQUIRED_ARGS[name]
    properties = set(schema.get("properties", {}))
    assert properties == REQUIRED_ARGS[name] | OPTIONAL_ARGS[name]


# --- AC3 (tool half): unknown arguments are rejected ------------------------------------------


@pytest.mark.anyio
async def test_price_contract_unknown_argument_is_tool_error_naming_it() -> None:
    fake = fake_from_fixtures()

    result = await _call(fake, "price_contract", {**PRICE_ARGS, "strikeHdd": 400.0})

    assert result.is_error
    assert "strikeHdd" in _text(result)
    assert fake.call_count == 0


@pytest.mark.anyio
@pytest.mark.parametrize(("tool", "args"), ALL_TOOL_ARGS)
async def test_every_tool_unknown_argument_is_tool_error_naming_it(
    tool: str, args: dict[str, Any]
) -> None:
    fake = fake_from_fixtures()

    result = await _call(fake, tool, {**args, "notAnArgument": 1})

    assert result.is_error
    assert "notAnArgument" in _text(result)
    assert fake.call_count == 0


# --- AC7: errors through MCP -----------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(("tool", "args", "endpoint"), PRICER_TOOLS)
async def test_tool_pricer_400_is_tool_error_keeping_status_code_and_message(
    tool: str, args: dict[str, Any], endpoint: str
) -> None:
    fake = failing_fake(PricerError(400, "invalid_request", "missing required field: city"))

    result = await _call(fake, tool, args)

    assert result.is_error
    text = _text(result)
    assert "400" in text
    assert "invalid_request" in text
    assert "missing required field: city" in text
    assert "400 invalid_request: missing required field: city" in text


@pytest.mark.anyio
@pytest.mark.parametrize(("tool", "args", "endpoint"), PRICER_TOOLS)
async def test_tool_pricer_unreachable_is_tool_error_naming_url(
    tool: str, args: dict[str, Any], endpoint: str
) -> None:
    url = "http://127.0.0.1:9"
    fake = failing_fake(PricerUnavailable(url, endpoint, "connection refused"))

    result = await _call(fake, tool, args)

    assert result.is_error
    assert url in _text(result)
    assert endpoint in _text(result)


@pytest.mark.anyio
async def test_describe_methods_through_mcp_never_errors_and_mentions_measures() -> None:
    fake = failing_fake(PricerUnavailable("http://127.0.0.1:9", "GET /cities", "refused"))

    result = await _call(fake, "describe_methods", {})

    assert not result.is_error
    text = _text(result)
    for term in ("variance ratio", "CRPS", "coverage", "paired"):
        assert term.lower() in text.lower(), term
    assert fake.call_count == 0


@pytest.mark.anyio
async def test_price_contract_ou_paths_without_seed_is_tool_error_naming_both() -> None:
    fake = fake_from_fixtures()

    result = await _call(fake, "price_contract", {**PRICE_ARGS, "ou_paths": 2000})

    assert result.is_error
    assert "ou_paths" in _text(result)
    assert "ou_seed" in _text(result)
    assert fake.call_count == 0


# --- AC1 / AC6 through MCP -------------------------------------------------------------------


@pytest.mark.anyio
async def test_price_contract_structured_content_equals_pricer_body() -> None:
    result = await _call(fake_from_fixtures(), "price_contract", PRICE_ARGS)

    assert not result.is_error, _text(result)
    assert result.structured_content == load_fixture("price_london_jan_k400_target_ou").body


@pytest.mark.anyio
async def test_run_backtest_default_structured_content_has_summaries_and_no_targets() -> None:
    body = load_fixture("backtest_london_jan_2020_2024_ou").body

    result = await _call(fake_from_fixtures(), "run_backtest", BACKTEST_ARGS)

    assert not result.is_error, _text(result)
    assert result.structured_content is not None
    assert "targets" not in result.structured_content
    assert result.structured_content["summaries"] == body["summaries"]


@pytest.mark.anyio
async def test_run_backtest_include_targets_structured_content_has_targets_unchanged() -> None:
    body = load_fixture("backtest_london_jan_2020_2024_ou").body

    result = await _call(
        fake_from_fixtures(), "run_backtest", {**BACKTEST_ARGS, "include_targets": True}
    )

    assert not result.is_error, _text(result)
    assert result.structured_content == body


@pytest.mark.anyio
@pytest.mark.parametrize("tool", ["price_contract", "run_backtest"])
async def test_malformed_month_is_tool_error_naming_the_field(tool: str) -> None:
    # Code review round 1: a bad month must say which argument is wrong, not only that the tool
    # failed, so the model can correct itself.
    args = {**(PRICE_ARGS if tool == "price_contract" else BACKTEST_ARGS), "first_month": "January"}
    fake = fake_from_fixtures()

    result = await _call(fake, tool, args)

    assert result.is_error
    assert "first_month" in _text(result)
    assert fake.call_count == 0
