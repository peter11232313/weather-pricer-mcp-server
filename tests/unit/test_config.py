"""Spec 001: the pricer URL comes from PRICER_URL; timeouts 10 / 60 / 120 s."""

import pytest

from weather_pricer_mcp.config import DEFAULT_PRICER_URL, Settings


def test_settings_from_empty_env_uses_defaults() -> None:
    settings = Settings.from_env({})

    assert settings.pricer_url == "http://127.0.0.1:8080"
    assert settings.pricer_url == DEFAULT_PRICER_URL
    assert settings.cities_timeout_s == 10.0
    assert settings.price_timeout_s == 60.0
    assert settings.backtest_timeout_s == 120.0


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://localhost:9000", "http://localhost:9000"),
        ("http://localhost:9000/", "http://localhost:9000"),
        ("https://pricer.example.org/", "https://pricer.example.org"),
    ],
)
def test_settings_from_env_reads_pricer_url_stripping_trailing_slash(
    raw: str, expected: str
) -> None:
    assert Settings.from_env({"PRICER_URL": raw}).pricer_url == expected


@pytest.mark.parametrize("raw", ["ftp://pricer.example.org", "localhost:8080"])
def test_settings_from_env_non_http_url_raises_naming_variable_and_value(raw: str) -> None:
    with pytest.raises(ValueError, match="PRICER_URL") as caught:
        Settings.from_env({"PRICER_URL": raw})

    assert raw in str(caught.value)
