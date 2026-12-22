"""Spec 009 AC4 (HTTP half): one ``{METHOD} {path}`` client span per pricer request, with the
HTTP attributes, and ``error.type`` for error responses, unreachable pricers and bad bodies.

`HttpPricerClient` on an `httpx.MockTransport`; spans go to the conftest's in-memory exporter.
"""

import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from support import load_fixture

from otel_support import attrs, finished, one
from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.errors import PricerError, PricerResponseInvalid, PricerUnavailable
from weather_pricer_mcp.schemas import PriceRequest

BASE_URL = "http://pricer.test:8080"

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> HttpPricerClient:
    return HttpPricerClient(Settings(pricer_url=BASE_URL), transport=httpx.MockTransport(handler))


def _price_request() -> PriceRequest:
    return PriceRequest.model_validate(load_fixture("price_london_jan_k400_no_target").request)


@pytest.mark.anyio
async def test_client_span_get_cities_200_has_http_attributes_and_no_error(
    otel_spans: Any,
) -> None:
    from opentelemetry.trace import SpanKind, StatusCode

    body = load_fixture("cities").body

    await _client(lambda _: httpx.Response(200, json=body)).list_cities()

    span = one(finished(otel_spans), "GET /cities")
    assert span.kind == SpanKind.CLIENT
    expected = {
        "http.request.method": "GET",
        "url.path": "/cities",
        "server.address": "pricer.test",
        "server.port": 8080,
        "http.response.status_code": 200,
    }
    assert {k: attrs(span).get(k) for k in expected} == expected
    assert "error.type" not in attrs(span)
    assert span.status.status_code != StatusCode.ERROR


@pytest.mark.parametrize(
    ("status", "fixture"),
    [
        (400, "error_400_missing_city"),
        (404, "error_404_paris"),
        (422, "error_422_seasons_1985_1995"),
        (500, None),
    ],
)
@pytest.mark.anyio
async def test_client_span_error_response_sets_status_code_and_error_type(
    status: int, fixture: str | None, otel_spans: Any
) -> None:
    from opentelemetry.trace import StatusCode

    body = (
        load_fixture(fixture).body
        if fixture
        else {"error": "internal_error", "message": "pricer exploded on season 1999"}
    )

    with pytest.raises(PricerError, match=re.escape(body["message"])):
        await _client(lambda _: httpx.Response(status, json=body)).price(_price_request())

    span = one(finished(otel_spans), "POST /price")
    assert attrs(span)["http.request.method"] == "POST"
    assert attrs(span)["url.path"] == "/price"
    assert attrs(span)["http.response.status_code"] == status
    assert attrs(span)["error.type"] == str(status)
    assert span.status.status_code == StatusCode.ERROR
    assert not span.status.description  # no pricer message in telemetry
    assert list(span.events) == []  # no recorded exception either


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
@pytest.mark.anyio
async def test_client_span_unreachable_pricer_sets_error_type_without_status_code(
    error: type[httpx.TransportError], otel_spans: Any
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("fake failure", request=request)

    with pytest.raises(PricerUnavailable, match="GET /cities"):
        await _client(handler).list_cities()

    span = one(finished(otel_spans), "GET /cities")
    assert attrs(span)["error.type"] == error.__name__
    assert "http.response.status_code" not in attrs(span)
    assert not span.status.description


@pytest.mark.anyio
async def test_client_span_invalid_body_sets_error_type_pricer_response_invalid(
    otel_spans: Any,
) -> None:
    with pytest.raises(PricerResponseInvalid, match="GET /cities"):
        await _client(lambda _: httpx.Response(200, json={"towns": []})).list_cities()

    span = one(finished(otel_spans), "GET /cities")
    assert attrs(span)["http.response.status_code"] == 200
    assert attrs(span)["error.type"] == "PricerResponseInvalid"
    assert not span.status.description
