"""Spec 001 AC4 (request mapping), AC6 (run_backtest context) and error propagation."""

import re
from typing import Any

import pytest
from support import (
    BACKTEST_FIXTURES,
    FakePricer,
    backtest_model,
    cities_model,
    failing_fake,
    fake_from_fixtures,
    load_fixture,
)

from weather_pricer_mcp.errors import InvalidToolArguments, PricerError, PricerUnavailable
from weather_pricer_mcp.tools import PricerTools

# Spec 001, "Inputs & outputs": the example call and the exact JSON it sends.
SPEC_EXAMPLE_WIRE = {
    "city": "london",
    "type": "CALL",
    "firstMonth": "2001-01",
    "lastMonth": "2001-01",
    "strikeHddDegC": 400.0,
    "tickGbpPerDegC": 20.0,
    "dailyHddDecimals": 1,
    "firstSeasonYear": 1991,
    "lastSeasonYear": 2023,
    "targetSeasonYear": 2024,
    "ou": {"seed": 42},
}

PRICE_REQUIRED: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "first_season_year": 1991,
    "last_season_year": 2023,
}
PRICE_REQUIRED_WIRE: dict[str, Any] = {
    "city": "london",
    "type": "CALL",
    "firstMonth": "2001-01",
    "lastMonth": "2001-01",
    "strikeHddDegC": 400.0,
    "tickGbpPerDegC": 20.0,
    "firstSeasonYear": 1991,
    "lastSeasonYear": 2023,
}

BACKTEST_REQUIRED: dict[str, Any] = {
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
BACKTEST_REQUIRED_WIRE: dict[str, Any] = {
    "city": "london",
    "type": "CALL",
    "firstMonth": "2001-01",
    "lastMonth": "2001-01",
    "strikeHddDegC": 400.0,
    "tickGbpPerDegC": 20.0,
    "firstSeasonYear": 1991,
    "firstTargetSeasonYear": 2020,
    "lastTargetSeasonYear": 2024,
}


# --- AC4: price_contract ---------------------------------------------------------------------


@pytest.mark.anyio
async def test_price_contract_spec_example_sends_exact_json() -> None:
    fake = fake_from_fixtures()
    tools = PricerTools(fake)

    await tools.price_contract(
        city="london",
        contract_type="call",
        first_month="2001-01",
        last_month="2001-01",
        strike_hdd_deg_c=400,
        tick_gbp_per_deg_c=20,
        daily_hdd_decimals=1,
        first_season_year=1991,
        last_season_year=2023,
        target_season_year=2024,
        ou_seed=42,
    )

    assert len(fake.price_requests) == 1
    assert fake.price_requests[0].model_dump(mode="json", exclude_none=True) == SPEC_EXAMPLE_WIRE


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("extra", "wire_extra"),
    [
        ({}, {}),
        ({"contract_type": "put"}, {"type": "PUT"}),
        ({"contract_type": "swap"}, {"type": "SWAP"}),
        ({"cap_gbp": 5000.0}, {"capGbp": 5000.0}),
        ({"daily_hdd_decimals": 2}, {"dailyHddDecimals": 2}),
        ({"base_c": 15.5}, {"baseC": 15.5}),
        ({"target_season_year": 2024}, {"targetSeasonYear": 2024}),
        ({"ou_seed": 7}, {"ou": {"seed": 7}}),
        ({"ou_seed": 7, "ou_paths": 2000}, {"ou": {"paths": 2000, "seed": 7}}),
    ],
)
async def test_price_contract_arguments_map_to_wire_omitting_unset(
    extra: dict[str, Any], wire_extra: dict[str, Any]
) -> None:
    fake = fake_from_fixtures()

    await PricerTools(fake).price_contract(**{**PRICE_REQUIRED, **extra})

    sent = fake.price_requests[0].model_dump(mode="json", exclude_none=True)
    assert sent == {**PRICE_REQUIRED_WIRE, **wire_extra}


@pytest.mark.anyio
async def test_price_contract_ou_paths_without_seed_raises_naming_both() -> None:
    fake = fake_from_fixtures()

    with pytest.raises(InvalidToolArguments, match="ou_paths") as caught:
        await PricerTools(fake).price_contract(**PRICE_REQUIRED, ou_paths=2000)

    assert "ou_seed" in str(caught.value)
    assert fake.call_count == 0


@pytest.mark.anyio
async def test_price_contract_returns_pricer_response_unchanged() -> None:
    fake = fake_from_fixtures()

    result = await PricerTools(fake).price_contract(**PRICE_REQUIRED)

    assert result.model_dump(mode="json") == load_fixture("price_london_jan_k400_target_ou").body


# --- AC4: run_backtest -----------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("extra", "wire_extra"),
    [
        ({}, {}),
        ({"contract_type": "put"}, {"type": "PUT"}),
        ({"contract_type": "swap"}, {"type": "SWAP"}),
        ({"cap_gbp": 5000.0}, {"capGbp": 5000.0}),
        ({"daily_hdd_decimals": 1}, {"dailyHddDecimals": 1}),
        ({"base_c": 15.5}, {"baseC": 15.5}),
        ({"ou_seed": 42}, {"ou": {"seed": 42}}),
        ({"ou_seed": 42, "ou_paths": 2000}, {"ou": {"paths": 2000, "seed": 42}}),
        ({"include_targets": True}, {}),
    ],
)
async def test_run_backtest_arguments_map_to_wire_omitting_unset(
    extra: dict[str, Any], wire_extra: dict[str, Any]
) -> None:
    fake = fake_from_fixtures()

    await PricerTools(fake).run_backtest(**{**BACKTEST_REQUIRED, **extra})

    sent = fake.backtest_requests[0].model_dump(mode="json", exclude_none=True)
    assert sent == {**BACKTEST_REQUIRED_WIRE, **wire_extra}


@pytest.mark.anyio
async def test_run_backtest_recorded_request_maps_exactly() -> None:
    fake = fake_from_fixtures()

    await PricerTools(fake).run_backtest(
        **BACKTEST_REQUIRED, daily_hdd_decimals=1, ou_paths=2000, ou_seed=42
    )

    sent = fake.backtest_requests[0].model_dump(mode="json", exclude_none=True)
    assert sent == load_fixture("backtest_london_jan_2020_2024_ou").request


@pytest.mark.anyio
async def test_run_backtest_ou_paths_without_seed_raises_naming_both() -> None:
    fake = fake_from_fixtures()

    with pytest.raises(InvalidToolArguments, match="ou_paths") as caught:
        await PricerTools(fake).run_backtest(**BACKTEST_REQUIRED, ou_paths=2000)

    assert "ou_seed" in str(caught.value)
    assert fake.call_count == 0


# --- AC6: run_backtest context ---------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("fixture", BACKTEST_FIXTURES)
async def test_run_backtest_include_targets_false_has_summaries_and_no_targets(
    fixture: str,
) -> None:
    body = load_fixture(fixture).body
    fake = FakePricer(backtest_response=backtest_model(fixture))

    result = await PricerTools(fake).run_backtest(**BACKTEST_REQUIRED)

    dumped = result.model_dump(mode="json")
    assert "targets" not in dumped
    assert dumped["summaries"] == body["summaries"]
    assert dumped == {k: v for k, v in body.items() if k != "targets"}


@pytest.mark.anyio
@pytest.mark.parametrize("fixture", BACKTEST_FIXTURES)
async def test_run_backtest_include_targets_true_has_targets_unchanged(fixture: str) -> None:
    body = load_fixture(fixture).body
    fake = FakePricer(backtest_response=backtest_model(fixture))

    result = await PricerTools(fake).run_backtest(**BACKTEST_REQUIRED, include_targets=True)

    dumped = result.model_dump(mode="json")
    assert dumped["targets"] == body["targets"]
    assert dumped == body


# --- list_cities, describe_methods, errors ----------------------------------------------------


@pytest.mark.anyio
async def test_list_cities_returns_pricer_cities_unchanged() -> None:
    fake = FakePricer(cities=cities_model())

    result = await PricerTools(fake).list_cities()

    assert result.model_dump(mode="json") == load_fixture("cities").body
    assert fake.cities_calls == 1


# Spec 001: the five methods (enum or plain name) and how to read the four measures.
METHOD_PATTERNS = [
    (r"burn", re.IGNORECASE),
    (r"normal", re.IGNORECASE),
    (r"detrended[_ ]burn", re.IGNORECASE),
    (r"detrended[_ ]normal", re.IGNORECASE),
    (r"\bOU\b|Ornstein", 0),
    (r"variance ratio", re.IGNORECASE),
    (r"CRPS", 0),
    (r"coverage", re.IGNORECASE),
    (r"paired", re.IGNORECASE),
]


@pytest.mark.anyio
@pytest.mark.parametrize(("pattern", "flags"), METHOD_PATTERNS)
async def test_describe_methods_mentions_each_method_and_measure(pattern: str, flags: int) -> None:
    fake = failing_fake(PricerUnavailable("http://127.0.0.1:9", "GET /cities", "refused"))

    text = await PricerTools(fake).describe_methods()

    assert re.search(pattern, text, flags), pattern
    assert fake.call_count == 0


@pytest.mark.anyio
@pytest.mark.parametrize("tool", ["list_cities", "price_contract", "run_backtest"])
async def test_tools_pricer_error_propagates_unchanged(tool: str) -> None:
    error = PricerError(400, "invalid_request", "missing required field: city")
    tools = PricerTools(failing_fake(error))

    with pytest.raises(PricerError) as caught:
        if tool == "list_cities":
            await tools.list_cities()
        elif tool == "price_contract":
            await tools.price_contract(**PRICE_REQUIRED)
        else:
            await tools.run_backtest(**BACKTEST_REQUIRED)

    assert caught.value is error
