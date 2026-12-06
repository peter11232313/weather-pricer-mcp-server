"""Spec 001 transports: stdio by default, ``--transport http --port 8765``."""

import pytest

from weather_pricer_mcp.__main__ import parse_args


def test_parse_args_no_arguments_defaults_to_stdio_port_8765() -> None:
    args = parse_args([])

    assert args.transport == "stdio"
    assert args.port == 8765


def test_parse_args_http_with_port_parses_both() -> None:
    args = parse_args(["--transport", "http", "--port", "9000"])

    assert args.transport == "http"
    assert args.port == 9000


@pytest.mark.parametrize("argv", [["--transport", "sse"], ["--port", "not-a-number"]])
def test_parse_args_invalid_choice_exits_with_usage_error(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        parse_args(argv)

    assert caught.value.code == 2
