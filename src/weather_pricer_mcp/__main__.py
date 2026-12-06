"""Console entry point: ``weather-pricer-mcp [--transport stdio|http] [--port N]``."""

import argparse
from collections.abc import Sequence


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses the command line.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The parsed arguments (``transport``, ``port``).
    """
    raise NotImplementedError


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the server.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The exit code.
    """
    raise NotImplementedError
