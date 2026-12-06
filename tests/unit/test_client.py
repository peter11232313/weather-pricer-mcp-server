"""Spec 001 AC1 (client happy path), AC2 (client errors), AC3 (drift caught by the client)."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import BaseModel
from support import ERROR_FIXTURES, OK_FIXTURES, Fixture, load_fixture

from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.errors import PricerError, PricerResponseInvalid, PricerUnavailable
from weather_pricer_mcp.schemas import BacktestRequest, PriceRequest

BASE_URL = "http://pricer.test:8080"

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler, settings: Settings | None = None) -> HttpPricerClient:
    return HttpPricerClient(
        settings or Settings(pricer_url=BASE_URL), transport=httpx.MockTransport(handler)
    )


def _price_request() -> PriceRequest:
    return PriceRequest.model_validate(load_fixture("price_london_jan_k400_no_target").request)


def _backtest_request() -> BacktestRequest:
    return BacktestRequest.model_validate(load_fixture("backtest_london_jan_2020_2024").request)


async def _call_endpoint(client: HttpPricerClient, endpoint: str) -> BaseModel:
    if endpoint == "GET /cities":
        return await client.list_cities()
    if endpoint == "POST /price":
        return await client.price(_price_request())
    if endpoint == "POST /backtest":
        return await client.backtest(_backtest_request())
    raise AssertionError(f"unknown endpoint {endpoint}")


async def _call_for_fixture(client: HttpPricerClient, fx: Fixture) -> BaseModel:
    if fx.path == "/cities":
        return await client.list_cities()
    if fx.path == "/price":
        return await client.price(PriceRequest.model_validate(fx.request))
    if fx.path == "/backtest":
        return await client.backtest(BacktestRequest.model_validate(fx.request))
    raise AssertionError(f"unknown path {fx.path}")


ENDPOINTS = ["GET /cities", "POST /price", "POST /backtest"]


# --- AC1 -------------------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("name", OK_FIXTURES)
async def test_client_recorded_200_body_returns_model_equal_to_body(name: str) -> None:
    fx = load_fixture(name)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(fx.status, json=fx.body)

    result = await _call_for_fixture(_client(handler), fx)

    assert result.model_dump(mode="json") == fx.body
    assert json.loads(result.model_dump_json()) == fx.body


@pytest.mark.anyio
@pytest.mark.parametrize("name", OK_FIXTURES)
async def test_client_recorded_request_sends_same_method_path_and_json(name: str) -> None:
    fx = load_fixture(name)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(fx.status, json=fx.body)

    await _call_for_fixture(_client(handler), fx)

    assert len(seen) == 1
    sent = seen[0]
    assert sent.method == fx.method
    assert str(sent.url) == f"{BASE_URL}{fx.path}"
    if fx.request is None:
        assert sent.content == b""
    else:
        assert json.loads(sent.content) == fx.request


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("endpoint", "timeout_s"),
    [("GET /cities", 10.0), ("POST /price", 60.0), ("POST /backtest", 120.0)],
)
async def test_client_each_endpoint_sends_its_timeout(endpoint: str, timeout_s: float) -> None:
    timeouts: list[Any] = []
    name = {"GET /cities": "cities", "POST /price": "price_london_jan_k400_no_target"}.get(
        endpoint, "backtest_london_jan_2020_2024"
    )
    fx = load_fixture(name)

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"])
        return httpx.Response(200, json=fx.body)

    await _call_endpoint(_client(handler), endpoint)

    assert timeouts[0]["read"] == timeout_s


# --- AC2 -------------------------------------------------------------------------------------


def _error_cases() -> list[tuple[int, dict[str, str]]]:
    cases = []
    for name in ERROR_FIXTURES:
        fx = load_fixture(name)
        cases.append((fx.status, fx.body))
    cases.append((500, {"error": "internal_error", "message": "internal error"}))
    return cases


@pytest.mark.anyio
@pytest.mark.parametrize(("status", "body"), _error_cases())
async def test_client_error_body_raises_pricer_error_keeping_message(
    status: int, body: dict[str, str]
) -> None:
    client = _client(lambda _: httpx.Response(status, json=body))

    with pytest.raises(PricerError) as caught:
        await client.price(_price_request())

    assert caught.value.status == status
    assert caught.value.error == body["error"]
    assert caught.value.message == body["message"]
    assert str(caught.value) == f"{status} {body['error']}: {body['message']}"


@pytest.mark.anyio
@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_client_400_on_any_endpoint_raises_pricer_error(endpoint: str) -> None:
    body = {"error": "invalid_request", "message": "missing required field: city"}
    client = _client(lambda _: httpx.Response(400, json=body))

    with pytest.raises(PricerError, match="400 invalid_request: missing required field: city"):
        await _call_endpoint(client, endpoint)


@pytest.mark.anyio
async def test_client_non_json_502_raises_unexpected_response_with_text() -> None:
    client = _client(lambda _: httpx.Response(502, text="<html>Bad Gateway</html>"))

    with pytest.raises(PricerError) as caught:
        await client.price(_price_request())

    assert caught.value.status == 502
    assert caught.value.error == "unexpected_response"
    assert "Bad Gateway" in caught.value.message


@pytest.mark.anyio
@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_client_connection_refused_raises_unavailable_naming_url_and_endpoint(
    endpoint: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[Errno 111] Connection refused", request=request)

    with pytest.raises(PricerUnavailable) as caught:
        await _call_endpoint(_client(handler), endpoint)

    assert caught.value.url == BASE_URL
    assert caught.value.endpoint == endpoint
    assert BASE_URL in str(caught.value)
    assert endpoint in str(caught.value)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("endpoint", "settings", "reason"),
    [
        ("POST /backtest", Settings(pricer_url=BASE_URL), "timed out after 120 s"),
        ("POST /price", Settings(pricer_url=BASE_URL), "timed out after 60 s"),
        ("GET /cities", Settings(pricer_url=BASE_URL), "timed out after 10 s"),
        ("POST /price", Settings(pricer_url=BASE_URL, price_timeout_s=5.0), "timed out after 5 s"),
    ],
)
async def test_client_timeout_raises_unavailable_naming_timeout(
    endpoint: str, settings: Settings, reason: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    with pytest.raises(PricerUnavailable) as caught:
        await _call_endpoint(_client(handler, settings), endpoint)

    assert caught.value.reason == reason
    assert reason in str(caught.value)
    assert endpoint in str(caught.value)
    assert BASE_URL in str(caught.value)


# --- AC3 (client half) -----------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("fixture", "endpoint", "where", "field_name"),
    [
        ("price_london_jan_k400_target_ou", "POST /price", (), "surpriseField"),
        ("price_london_jan_k400_target_ou", "POST /price", ("ou", "model"), "newModelField"),
        ("backtest_london_jan_2020_2024", "POST /backtest", ("summaries", 0), "newSummaryField"),
        ("cities", "GET /cities", ("cities", 0), "newCityField"),
    ],
)
async def test_client_unknown_response_field_raises_response_invalid_naming_endpoint_and_field(
    fixture: str, endpoint: str, where: tuple[str | int, ...], field_name: str
) -> None:
    body = load_fixture(fixture).body
    target = body
    for key in where:
        target = target[key]
    target[field_name] = 1.0

    client = _client(lambda _: httpx.Response(200, json=body))

    with pytest.raises(PricerResponseInvalid) as caught:
        await _call_endpoint(client, endpoint)

    assert endpoint in str(caught.value)
    assert field_name in str(caught.value)


@pytest.mark.anyio
async def test_client_missing_required_response_field_raises_response_invalid() -> None:
    body = load_fixture("price_london_jan_k400_no_target").body
    del body["burn"]
    client = _client(lambda _: httpx.Response(200, json=body))

    with pytest.raises(PricerResponseInvalid) as caught:
        await client.price(_price_request())

    assert "POST /price" in str(caught.value)
    assert "burn" in str(caught.value)


@pytest.mark.anyio
async def test_client_other_http_error_raises_unavailable_with_reason() -> None:
    # Code review round 2: any other httpx error (here a decoding error) still names a reason.
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("bad gzip stream", request=request)

    with pytest.raises(PricerUnavailable, match="request failed") as caught:
        await _client(handler).list_cities()

    assert "GET /cities" in str(caught.value)
