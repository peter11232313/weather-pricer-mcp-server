"""Console entry point: ``weather-pricer-mcp`` (stdio or http transport, optional docs index).

Without a docs index the server has the four pricer tools; with one, also ``search_docs``.
"""

import argparse
import logging
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.ollama_url import ollama_url
from weather_pricer_mcp.retrieval.ollama_embed import DEFAULT_EMBED_MODEL, make_embedder
from weather_pricer_mcp.retrieval.passages import DocsIndexError, DocsSearch
from weather_pricer_mcp.server import build_server
from weather_pricer_mcp.telemetry import with_telemetry

HTTP_HOST = "127.0.0.1"  # localhost only until authentication exists (spec 001 Out)
DEFAULT_PORT = 8765


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses the command line.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The parsed arguments (``transport``, ``port``, ``docs_index``).
    """
    parser = argparse.ArgumentParser(
        prog="weather-pricer-mcp",
        description="MCP server exposing the weather-derivatives pricer (PRICER_URL) as tools.",
    )
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--docs-index",
        type=Path,
        help="serve search_docs from this docs index (default: WEATHER_PRICER_DOCS_INDEX; none: "
        "the four pricer tools only). Needs the [retrieval] extra.",
    )
    return parser.parse_args(argv)


def open_configured_docs(index_dir: Path, env: Mapping[str, str]) -> DocsSearch:
    """Opens the docs index with the configured embedding model; contacts no Ollama (plan D3).

    The model is ``WEATHER_PRICER_EMBED_MODEL``, else ``nomic-embed-text``; Ollama is at
    ``OLLAMA_HOST``, else the default.

    Args:
        index_dir: The index directory.
        env: The environment.

    Returns:
        The index.

    Raises:
        ImportError: The ``[retrieval]`` extra is not installed.
        DocsIndexError: The index is missing or unreadable, or was built with another model.
    """
    from weather_pricer_mcp.retrieval.index import open_docs_index

    model = env.get("WEATHER_PRICER_EMBED_MODEL") or DEFAULT_EMBED_MODEL
    embedder = make_embedder(ollama_url(None, env), model)
    return open_docs_index(index_dir, embedder=embedder, expected_model=model)


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the server until the client disconnects (stdio) or the process is stopped (http).

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The exit code: 0, or 1 when ``PRICER_URL`` is invalid or the docs index cannot be
        opened (checked before the server starts), or 2 when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is
        set without the ``[observability]`` extra.
    """
    args = parse_args(argv)
    return with_telemetry(os.environ, lambda: _serve(args))


def _serve(args: argparse.Namespace) -> int:
    # stdout carries the stdio protocol: everything else goes to stderr.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    try:
        settings = Settings.from_env(os.environ)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    docs: DocsSearch | None = None
    index_dir = args.docs_index or os.environ.get("WEATHER_PRICER_DOCS_INDEX")
    if index_dir:
        try:
            docs = open_configured_docs(Path(index_dir), os.environ)
        except ImportError as e:
            print(
                f"error: --docs-index needs the [retrieval] extra ({e}); "
                "pip install -e '.[retrieval]'",
                file=sys.stderr,
            )
            return 1
        except DocsIndexError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    server = build_server(HttpPricerClient(settings), docs)
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=HTTP_HOST, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
