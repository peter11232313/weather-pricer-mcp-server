"""Spec 001 AC2 / AC7: our errors keep the pricer's status, code and message, or name the URL."""

from weather_pricer_mcp.errors import PricerError, PricerMcpError, PricerUnavailable


def test_pricer_error_fields_and_text_keep_pricer_message() -> None:
    err = PricerError(400, "invalid_request", "missing required field: city")

    assert isinstance(err, PricerMcpError)
    assert (err.status, err.error, err.message) == (
        400,
        "invalid_request",
        "missing required field: city",
    )
    assert str(err) == "400 invalid_request: missing required field: city"


def test_pricer_unavailable_text_names_url_endpoint_and_reason() -> None:
    err = PricerUnavailable("http://127.0.0.1:8080", "POST /price", "timed out after 60 s")

    assert isinstance(err, PricerMcpError)
    assert (err.url, err.endpoint, err.reason) == (
        "http://127.0.0.1:8080",
        "POST /price",
        "timed out after 60 s",
    )
    text = str(err)
    assert "http://127.0.0.1:8080" in text
    assert "POST /price" in text
    assert "timed out after 60 s" in text
