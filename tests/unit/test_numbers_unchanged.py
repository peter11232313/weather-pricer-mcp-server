"""Spec 001 AC5: every number a tool returns is the pricer's number, bit for bit."""

from collections.abc import Iterator
from typing import Any

import pytest
from mcp.client import Client
from pydantic import BaseModel
from support import (
    BACKTEST_FIXTURES,
    CITIES,
    PRICE_FIXTURES,
    FakePricer,
    backtest_model,
    cities_model,
    load_fixture,
    price_model,
)

from weather_pricer_mcp.server import build_server
from weather_pricer_mcp.tools import PricerTools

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


def iter_numbers(obj: object, path: str = "$") -> Iterator[tuple[str, int | float]]:
    """Yields ``(path, value)`` for every int or float (not bool) in parsed JSON."""
    if isinstance(obj, bool):
        return
    if isinstance(obj, int | float):
        yield path, obj
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield from iter_numbers(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from iter_numbers(value, f"{path}[{index}]")


def _assert_numbers_identical(actual: object, expected: object) -> None:
    actual_numbers = dict(iter_numbers(actual))
    expected_numbers = dict(iter_numbers(expected))
    assert expected_numbers, "fixture has no numbers: the walk is broken"
    assert actual_numbers.keys() == expected_numbers.keys()
    for path, want in expected_numbers.items():
        got = actual_numbers[path]
        assert type(got) is type(want), path
        assert float(got).hex() == float(want).hex(), path


def test_iter_numbers_walks_nested_json_skipping_bools() -> None:
    walked = list(iter_numbers({"a": [1, 2.5, True], "b": {"c": None, "d": -0.0}, "e": "x"}))

    assert walked == [("$.a[0]", 1), ("$.a[1]", 2.5), ("$.b.d", -0.0)]


# (tool, fixture, include_targets): every tool, every recorded 200 body.
def _cases() -> list[tuple[str, str, bool]]:
    cases = [("list_cities", CITIES, False)]
    cases += [("price_contract", name, False) for name in PRICE_FIXTURES]
    cases += [("run_backtest", name, flag) for name in BACKTEST_FIXTURES for flag in (False, True)]
    return cases


def _fake_for(tool: str, fixture: str) -> FakePricer:
    if tool == "list_cities":
        return FakePricer(cities=cities_model(fixture))
    if tool == "price_contract":
        return FakePricer(price_response=price_model(fixture))
    return FakePricer(backtest_response=backtest_model(fixture))


def _expected_body(tool: str, fixture: str, include_targets: bool) -> Any:
    body = load_fixture(fixture).body
    if tool == "run_backtest" and not include_targets:
        return {k: v for k, v in body.items() if k != "targets"}
    return body


def _mcp_args(tool: str, include_targets: bool) -> dict[str, Any]:
    if tool == "list_cities":
        return {}
    if tool == "price_contract":
        return dict(PRICE_ARGS)
    return {**BACKTEST_ARGS, "include_targets": include_targets}


async def _call_tool_directly(tools: PricerTools, tool: str, include_targets: bool) -> BaseModel:
    if tool == "list_cities":
        return await tools.list_cities()
    if tool == "price_contract":
        return await tools.price_contract(**PRICE_ARGS)
    return await tools.run_backtest(**BACKTEST_ARGS, include_targets=include_targets)


@pytest.mark.anyio
@pytest.mark.parametrize(("tool", "fixture", "include_targets"), _cases())
async def test_tool_result_numbers_equal_pricer_numbers_bit_for_bit(
    tool: str, fixture: str, include_targets: bool
) -> None:
    tools = PricerTools(_fake_for(tool, fixture))

    result = await _call_tool_directly(tools, tool, include_targets)

    _assert_numbers_identical(
        result.model_dump(mode="json"), _expected_body(tool, fixture, include_targets)
    )


@pytest.mark.anyio
@pytest.mark.parametrize(("tool", "fixture", "include_targets"), _cases())
async def test_mcp_structured_content_numbers_equal_pricer_numbers_bit_for_bit(
    tool: str, fixture: str, include_targets: bool
) -> None:
    server = build_server(_fake_for(tool, fixture))

    async with Client(server) as client:
        result = await client.call_tool(tool, _mcp_args(tool, include_targets))

    assert not result.is_error, result.content
    assert result.structured_content is not None
    _assert_numbers_identical(
        result.structured_content, _expected_body(tool, fixture, include_targets)
    )
