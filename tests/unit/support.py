"""Shared test helpers: the recorded pricer fixtures and a recording fake `PricerApi`."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from weather_pricer_mcp.schemas import (
    BacktestRequest,
    BacktestResponse,
    CitiesResponse,
    PriceRequest,
    PriceResponse,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"

CITIES = "cities"
PRICE_FIXTURES = ["price_london_jan_k400_target_ou", "price_london_jan_k400_no_target"]
BACKTEST_FIXTURES = [
    "backtest_london_jan_2020_2024",
    "backtest_london_jan_2020_2024_ou",
    "backtest_london_jan_2024_single",
]
OK_FIXTURES = [CITIES, *PRICE_FIXTURES, *BACKTEST_FIXTURES]
ERROR_FIXTURES = [
    "error_400_missing_city",
    "error_404_paris",
    "error_405_get_price",
    "error_422_seasons_1985_1995",
]


@dataclass(frozen=True)
class Fixture:
    """One recorded exchange with the real pricer (see scripts/record_fixtures.py)."""

    name: str
    method: str
    path: str
    request: dict[str, Any] | None
    status: int
    body: Any  # parsed JSON, exactly as the pricer sent it


def load_fixture(name: str) -> Fixture:
    """Reads tests/fixtures/<name>.json; returns a fresh copy each call (tests may mutate it)."""
    raw = json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return Fixture(
        name=name,
        method=raw["method"],
        path=raw["path"],
        request=raw["request"],
        status=raw["status"],
        body=raw["body"],
    )


def cities_model(name: str = CITIES) -> CitiesResponse:
    return CitiesResponse.model_validate(load_fixture(name).body)


def price_model(name: str = PRICE_FIXTURES[0]) -> PriceResponse:
    return PriceResponse.model_validate(load_fixture(name).body)


def backtest_model(name: str = BACKTEST_FIXTURES[1]) -> BacktestResponse:
    return BacktestResponse.model_validate(load_fixture(name).body)


@dataclass
class FakePricer:
    """A `PricerApi` that records the requests and returns canned models or raises `error`."""

    cities: CitiesResponse | None = None
    price_response: PriceResponse | None = None
    backtest_response: BacktestResponse | None = None
    error: Exception | None = None
    cities_calls: int = 0
    price_requests: list[PriceRequest] = field(default_factory=list)
    backtest_requests: list[BacktestRequest] = field(default_factory=list)

    @property
    def call_count(self) -> int:
        return self.cities_calls + len(self.price_requests) + len(self.backtest_requests)

    async def list_cities(self) -> CitiesResponse:
        self.cities_calls += 1
        if self.error is not None:
            raise self.error
        assert self.cities is not None, "unexpected GET /cities"
        return self.cities

    async def price(self, request: PriceRequest) -> PriceResponse:
        self.price_requests.append(request)
        if self.error is not None:
            raise self.error
        assert self.price_response is not None, "unexpected POST /price"
        return self.price_response

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        self.backtest_requests.append(request)
        if self.error is not None:
            raise self.error
        assert self.backtest_response is not None, "unexpected POST /backtest"
        return self.backtest_response


def fake_from_fixtures(
    price: str = PRICE_FIXTURES[0], backtest: str = BACKTEST_FIXTURES[1]
) -> FakePricer:
    """A fake pricer answering every endpoint with the recorded bodies."""
    return FakePricer(
        cities=cities_model(),
        price_response=price_model(price),
        backtest_response=backtest_model(backtest),
    )


def failing_fake(error: Exception) -> FakePricer:
    """A fake pricer whose every endpoint raises ``error``."""
    return FakePricer(error=error)
