"""Spec 009 AC4 (tool half) and AC6 (tool duration): a failing tool sets ``error.type`` on the
mcp SDK's ``tools/call {tool}`` span, and ``_StrictMCPServer.call_tool`` records
``mcp.server.operation.duration`` (seconds) per call, with ``error.type`` when it fails.

The ``tools/call`` span is written by the mcp SDK's built-in middleware (plan, main finding): the
span tests guard that it keeps doing so. The in-memory MCP server runs over the fake pricer.
"""

from typing import Any

import pytest
from mcp.client import Client
from support import failing_fake, fake_from_fixtures

from otel_support import attrs, collect, finished, metric_names, one, points_named
from weather_pricer_mcp.errors import PricerError
from weather_pricer_mcp.server import build_server

PRICE_ARGS: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "first_season_year": 1985,
    "last_season_year": 1995,
}
PRICER_MESSAGE = "season 1985 (1985-01-01..1985-01-31): missing temperature for 1985-01-01"


@pytest.mark.anyio
async def test_tools_call_span_pricer_error_sets_tool_error_without_message(
    otel_spans: Any,
) -> None:
    pricer = failing_fake(PricerError(422, "data_error", PRICER_MESSAGE))
    async with Client(build_server(pricer)) as mcp:
        result = await mcp.call_tool("price_contract", PRICE_ARGS)

    assert result.is_error
    span = one(finished(otel_spans), "tools/call price_contract")
    assert attrs(span)["mcp.method.name"] == "tools/call"
    assert attrs(span)["gen_ai.tool.name"] == "price_contract"
    assert attrs(span)["error.type"] == "tool_error"
    assert not span.status.description


@pytest.mark.anyio
async def test_tools_call_span_unknown_argument_sets_tool_error(otel_spans: Any) -> None:
    async with Client(build_server(fake_from_fixtures())) as mcp:
        result = await mcp.call_tool("list_cities", {"bogus": 1})

    assert result.is_error
    span = one(finished(otel_spans), "tools/call list_cities")
    assert attrs(span)["error.type"] == "tool_error"


@pytest.mark.anyio
async def test_server_tool_duration_metric_per_tool_in_seconds_with_error_type_on_failure(
    otel_metrics: Any,
) -> None:
    async with Client(build_server(fake_from_fixtures())) as mcp:
        await mcp.call_tool("list_cities", {})
        await mcp.call_tool("list_cities", {"bogus": 1})

    collected = collect(otel_metrics)
    points = points_named(collected, "mcp.server.operation.duration")
    assert points, metric_names(collected)
    assert {p.unit for p in points} == {"s"}
    ok = [p for p in points if "error.type" not in p.attributes]
    failed = [p for p in points if "error.type" in p.attributes]
    assert [p.attributes["gen_ai.tool.name"] for p in ok] == ["list_cities"]
    assert [p.attributes["gen_ai.tool.name"] for p in failed] == ["list_cities"]
    assert sum(p.point.count for p in points) == 2
