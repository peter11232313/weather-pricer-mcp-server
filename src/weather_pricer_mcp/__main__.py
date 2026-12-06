"""Console entry point: ``weather-pricer-mcp [--transport stdio|http] [--port N]``."""

import argparse
import logging
import os
import sys
from collections.abc import Sequence

from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.server import build_server

HTTP_HOST = "127.0.0.1"  # localhost only until authentication exists (spec 001 Out)
DEFAULT_PORT = 8765


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses the command line.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The parsed arguments (``transport``, ``port``).
    """
    parser = argparse.ArgumentParser(
        prog="weather-pricer-mcp",
        description="MCP server exposing the weather-derivatives pricer (PRICER_URL) as tools.",
    )
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the server until the client disconnects (stdio) or the process is stopped (http).

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The exit code: 0, or 1 when ``PRICER_URL`` is invalid.
    """
    args = parse_args(argv)
    # stdout carries the stdio protocol: everything else goes to stderr.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    try:
        settings = Settings.from_env(os.environ)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    server = build_server(HttpPricerClient(settings))
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=HTTP_HOST, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
