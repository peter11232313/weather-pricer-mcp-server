"""HTTP client for the pricer, behind a Protocol so tests can use a fake (spec 001)."""

from typing import Protocol

import httpx

from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.schemas import (
    BacktestRequest,
    BacktestResponse,
    CitiesResponse,
    PriceRequest,
    PriceResponse,
)


class PricerApi(Protocol):
    """The pricer endpoints the tools use."""

    async def list_cities(self) -> CitiesResponse:
        """Calls GET /cities."""
        ...

    async def price(self, request: PriceRequest) -> PriceResponse:
        """Calls POST /price."""
        ...

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        """Calls POST /backtest."""
        ...


class HttpPricerClient:
    """`PricerApi` over HTTP with httpx."""

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        """Creates the client.

        Args:
            settings: Pricer URL and timeouts.
            transport: Optional httpx transport (tests pass a MockTransport).
        """
        raise NotImplementedError

    async def list_cities(self) -> CitiesResponse:
        """Calls GET /cities."""
        raise NotImplementedError

    async def price(self, request: PriceRequest) -> PriceResponse:
        """Calls POST /price."""
        raise NotImplementedError

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        """Calls POST /backtest."""
        raise NotImplementedError
