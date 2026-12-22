"""HTTP client for the pricer, behind a Protocol so tests can use a fake (spec 001)."""

from typing import Any, Protocol, TypeVar

import httpx
from opentelemetry.trace import SpanKind
from pydantic import BaseModel, ValidationError

from weather_pricer_mcp import telemetry
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.errors import PricerError, PricerResponseInvalid, PricerUnavailable
from weather_pricer_mcp.schemas import (
    ApiError,
    BacktestRequest,
    BacktestResponse,
    CitiesResponse,
    PriceRequest,
    PriceResponse,
)

_M = TypeVar("_M", bound=BaseModel)

_ERROR_TEXT_LIMIT = 200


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
    """`PricerApi` over HTTP with httpx.

    One short-lived ``AsyncClient`` per call, with that endpoint's timeout. Responses are parsed
    into the strict models of ``schemas``; nothing is changed on the way.
    """

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        """Creates the client.

        Args:
            settings: Pricer URL and timeouts.
            transport: Optional httpx transport (tests pass a MockTransport).
        """
        self._settings = settings
        self._transport = transport

    async def list_cities(self) -> CitiesResponse:
        """Calls GET /cities.

        Returns:
            The configured cities.

        Raises:
            PricerError: The pricer answered with an error.
            PricerUnavailable: The pricer could not be reached or timed out.
            PricerResponseInvalid: The response did not match the schema.
        """
        return await self._call(
            "GET", "/cities", None, self._settings.cities_timeout_s, CitiesResponse
        )

    async def price(self, request: PriceRequest) -> PriceResponse:
        """Calls POST /price.

        Args:
            request: The price request.

        Returns:
            The pricer's response, unchanged.

        Raises:
            PricerError: The pricer answered with an error.
            PricerUnavailable: The pricer could not be reached or timed out.
            PricerResponseInvalid: The response did not match the schema.
        """
        return await self._call(
            "POST", "/price", _body(request), self._settings.price_timeout_s, PriceResponse
        )

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        """Calls POST /backtest.

        Args:
            request: The backtest request.

        Returns:
            The pricer's response, unchanged.

        Raises:
            PricerError: The pricer answered with an error.
            PricerUnavailable: The pricer could not be reached or timed out.
            PricerResponseInvalid: The response did not match the schema.
        """
        return await self._call(
            "POST",
            "/backtest",
            _body(request),
            self._settings.backtest_timeout_s,
            BacktestResponse,
        )

    async def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        timeout_s: float,
        model: type[_M],
    ) -> _M:
        endpoint = f"{method} {path}"
        url = self._settings.pricer_url
        with telemetry.span(
            endpoint, kind=SpanKind.CLIENT, attributes=_span_attributes(method, path, url)
        ) as span:
            try:
                async with httpx.AsyncClient(
                    base_url=url, transport=self._transport, timeout=httpx.Timeout(timeout_s)
                ) as client:
                    response = await client.request(method, path, json=body)
            except httpx.HTTPError as e:
                telemetry.mark_error(span, type(e).__name__)
                if isinstance(e, httpx.TimeoutException):
                    reason = f"timed out after {timeout_s:g} s"
                elif isinstance(e, httpx.TransportError):
                    reason = f"connection failed: {e}"
                else:  # decoding, redirects: still a failed call, with a reason
                    reason = f"request failed: {e}"
                raise PricerUnavailable(url, endpoint, reason) from e
            span.set_attribute(telemetry.HTTP_RESPONSE_STATUS_CODE, response.status_code)
            if response.status_code != 200:
                telemetry.mark_error(span, str(response.status_code))
                raise _error_from(response)
            try:
                return model.model_validate(response.json())
            except (ValidationError, ValueError) as e:
                telemetry.mark_error(span, PricerResponseInvalid.__name__)
                raise PricerResponseInvalid(
                    f"{endpoint}: response does not match the expected schema: {e}"
                ) from e


def _span_attributes(method: str, path: str, url: str) -> dict[str, Any]:
    """The HTTP client span's attributes known before the request (spec 009)."""
    parsed = httpx.URL(url)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return {
        telemetry.HTTP_REQUEST_METHOD: method,
        telemetry.URL_PATH: path,
        telemetry.SERVER_ADDRESS: parsed.host,
        telemetry.SERVER_PORT: port,
    }


def _body(request: BaseModel) -> dict[str, Any]:
    """The wire JSON of a request: camelCase, optional fields omitted rather than null."""
    return request.model_dump(mode="json", exclude_none=True)


def _error_from(response: httpx.Response) -> PricerError:
    """Maps a non-200 response to `PricerError`, keeping the pricer's code and message."""
    try:
        api_error = ApiError.model_validate(response.json())
    except (ValidationError, ValueError):
        return PricerError(
            response.status_code, "unexpected_response", response.text[:_ERROR_TEXT_LIMIT]
        )
    return PricerError(response.status_code, api_error.error, api_error.message)
