"""Spec 001 AC3: the wire models mirror the pricer's JSON exactly and reject drift."""

from datetime import date

import pytest
from pydantic import BaseModel, ValidationError
from support import BACKTEST_FIXTURES, PRICE_FIXTURES, load_fixture

from weather_pricer_mcp import schemas
from weather_pricer_mcp.schemas import (
    BacktestRequest,
    BacktestResponse,
    CitiesResponse,
    PriceRequest,
    PriceResponse,
)

MINIMAL_PRICE_WIRE = {
    "city": "london",
    "type": "CALL",
    "firstMonth": "2001-01",
    "lastMonth": "2001-01",
    "strikeHddDegC": 400.0,
    "tickGbpPerDegC": 20.0,
    "firstSeasonYear": 1991,
    "lastSeasonYear": 2023,
}

MINIMAL_BACKTEST_WIRE = {
    "city": "london",
    "type": "PUT",
    "firstMonth": "2001-11",
    "lastMonth": "2002-03",
    "strikeHddDegC": 1500.0,
    "tickGbpPerDegC": 10.0,
    "firstSeasonYear": 1991,
    "firstTargetSeasonYear": 2020,
    "lastTargetSeasonYear": 2024,
}


@pytest.mark.parametrize(
    ("fixture", "model", "where", "field_name"),
    [
        ("price_london_jan_k400_target_ou", PriceResponse, (), "surpriseField"),
        ("price_london_jan_k400_target_ou", PriceResponse, ("ou", "model"), "newModelField"),
        (
            "price_london_jan_k400_target_ou",
            PriceResponse,
            ("ou", "model", "yearlyEffect"),
            "newEffectField",
        ),
        ("price_london_jan_k400_target_ou", PriceResponse, ("detrended",), "newDetrendedField"),
        ("backtest_london_jan_2020_2024", BacktestResponse, ("summaries", 0), "newSummaryField"),
        (
            "backtest_london_jan_2020_2024",
            BacktestResponse,
            ("targets", 0, "forecasts", 0),
            "newForecastField",
        ),
        ("cities", CitiesResponse, ("cities", 0), "newCityField"),
    ],
)
def test_schemas_unknown_response_field_raises_validation_error_naming_field(
    fixture: str, model: type[BaseModel], where: tuple[str | int, ...], field_name: str
) -> None:
    body = load_fixture(fixture).body
    target = body
    for key in where:
        target = target[key]
    target[field_name] = 1.0

    with pytest.raises(ValidationError, match=field_name):
        model.model_validate(body)


@pytest.mark.parametrize(
    ("fixture", "model", "where", "field_name"),
    [
        ("price_london_jan_k400_no_target", PriceResponse, (), "burn"),
        ("price_london_jan_k400_target_ou", PriceResponse, ("ou",), "varianceRatio"),
        ("backtest_london_jan_2020_2024", BacktestResponse, (), "summaries"),
        ("cities", CitiesResponse, ("cities", 0), "city"),
    ],
)
def test_schemas_missing_required_response_field_raises_validation_error_naming_field(
    fixture: str, model: type[BaseModel], where: tuple[str | int, ...], field_name: str
) -> None:
    body = load_fixture(fixture).body
    target = body
    for key in where:
        target = target[key]
    del target[field_name]

    with pytest.raises(ValidationError, match=field_name):
        model.model_validate(body)


def test_schemas_price_response_null_fields_accepted_as_none() -> None:
    body = load_fixture("price_london_jan_k400_no_target").body

    parsed = PriceResponse.model_validate(body)

    assert parsed.detrended is None
    assert parsed.ou is None


def test_schemas_cities_days_parse_as_dates() -> None:
    parsed = CitiesResponse.model_validate(load_fixture("cities").body)

    london = parsed.cities[0]
    assert london.city == "london"
    assert london.first_day == date(1991, 1, 1)
    assert london.last_day == date(2024, 12, 31)
    assert london.unavailable_reason is None


def test_schemas_price_request_by_python_name_omits_unset_optionals() -> None:
    request = PriceRequest(
        city="london",
        contract_type="CALL",
        first_month="2001-01",
        last_month="2001-01",
        strike_hdd_deg_c=400.0,
        tick_gbp_per_deg_c=20.0,
        first_season_year=1991,
        last_season_year=2023,
    )

    assert request.model_dump(mode="json", exclude_none=True) == MINIMAL_PRICE_WIRE


def test_schemas_backtest_request_by_alias_round_trips_omitting_unset_optionals() -> None:
    request = BacktestRequest.model_validate(MINIMAL_BACKTEST_WIRE)

    assert request.model_dump(mode="json", exclude_none=True) == MINIMAL_BACKTEST_WIRE


@pytest.mark.parametrize("fixture", PRICE_FIXTURES)
def test_schemas_recorded_price_request_round_trips_exactly(fixture: str) -> None:
    wire = load_fixture(fixture).request

    assert PriceRequest.model_validate(wire).model_dump(mode="json", exclude_none=True) == wire


@pytest.mark.parametrize("fixture", BACKTEST_FIXTURES)
def test_schemas_recorded_backtest_request_round_trips_exactly(fixture: str) -> None:
    wire = load_fixture(fixture).request

    assert BacktestRequest.model_validate(wire).model_dump(mode="json", exclude_none=True) == wire


@pytest.mark.parametrize(
    ("model", "wire"),
    [
        (PriceRequest, {**MINIMAL_PRICE_WIRE, "strikeHdd": 400.0}),
        (BacktestRequest, {**MINIMAL_BACKTEST_WIRE, "strikeHdd": 400.0}),
    ],
)
def test_schemas_request_unknown_field_raises_validation_error_naming_field(
    model: type[BaseModel], wire: dict[str, object]
) -> None:
    with pytest.raises(ValidationError, match="strikeHdd"):
        model.model_validate(wire)


def test_schemas_models_are_frozen() -> None:
    parsed = PriceResponse.model_validate(load_fixture("price_london_jan_k400_no_target").body)

    with pytest.raises(ValidationError, match="frozen"):
        parsed.city = "paris"  # type: ignore[misc]  # the point: frozen models reject this


@pytest.mark.parametrize(
    "name",
    [
        "CitiesResponse",
        "City",
        "PriceRequest",
        "OuRequest",
        "PriceResponse",
        "Season",
        "Burn",
        "Normal",
        "Detrended",
        "DetrendedSeason",
        "Ou",
        "OuModel",
        "OuYearlyEffect",
        "BacktestRequest",
        "BacktestOuRequest",
        "BacktestResponse",
        "BacktestOu",
        "MethodSummary",
        "TargetOutcome",
        "Forecast",
        "ApiError",
        "BacktestToolResult",
    ],
)
def test_schemas_model_forbids_extra_and_is_frozen(name: str) -> None:
    model = getattr(schemas, name)

    assert issubclass(model, BaseModel)
    assert model.model_config.get("extra") == "forbid"
    assert model.model_config.get("frozen") is True
