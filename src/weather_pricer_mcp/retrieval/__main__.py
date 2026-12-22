"""``python -m weather_pricer_mcp.retrieval build|check`` (spec 005).

``build`` embeds the pricer's documents with a local Ollama model and writes the index and its
manifest; ``check`` runs each ``docs`` case's question through the retriever alone and reports
whether an expected source is in the top k. Both need the ``[retrieval]`` extra.
"""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import anyio

from weather_pricer_mcp.errors import PricerMcpError
from weather_pricer_mcp.evals.cases import Case, load_cases
from weather_pricer_mcp.ollama_url import ollama_url
from weather_pricer_mcp.retrieval.ollama_embed import (
    DEFAULT_EMBED_MODEL,
    embedding_model_digest,
    make_embedder,
)
from weather_pricer_mcp.retrieval.passages import DocsSearch
from weather_pricer_mcp.telemetry import with_telemetry

DEFAULT_CASES = Path("evals/docs-cases.jsonl")
DEFAULT_TOP_K = 4
EXTRA_HINT = "install the [retrieval] extra: pip install -e '.[retrieval]'"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses the command line.

    Args:
        argv: The arguments (None: ``sys.argv[1:]``).

    Returns:
        The parsed arguments.
    """
    parser = argparse.ArgumentParser(prog="python -m weather_pricer_mcp.retrieval")
    sub = parser.add_subparsers(dest="command", required=True)
    model_help = (
        f"Ollama embedding model (default: WEATHER_PRICER_EMBED_MODEL, else {DEFAULT_EMBED_MODEL})"
    )
    url_help = "Ollama server URL (default: OLLAMA_HOST, else http://localhost:11434)"
    build = sub.add_parser("build", help="build the docs index from the pricer repository")
    build.add_argument("--pricer-repo", type=Path, required=True, help="the pricer repository")
    build.add_argument("--out", type=Path, required=True, help="the index directory to write")
    build.add_argument("--embed-model", help=model_help)
    build.add_argument("--ollama-url", help=url_help)
    check = sub.add_parser("check", help="retriever-only hit rate over the docs cases")
    check.add_argument("--index", type=Path, required=True, help="the index directory")
    check.add_argument("--cases", type=Path, default=DEFAULT_CASES, help="the docs case file")
    check.add_argument("--top-k", type=int, default=DEFAULT_TOP_K, help="passages per question")
    check.add_argument("--embed-model", help=model_help)
    check.add_argument("--ollama-url", help=url_help)
    return parser.parse_args(argv)


def _model(args: argparse.Namespace) -> str:
    return str(
        args.embed_model or os.environ.get("WEATHER_PRICER_EMBED_MODEL") or DEFAULT_EMBED_MODEL
    )


def _build(args: argparse.Namespace) -> int:
    from weather_pricer_mcp.retrieval.index import build_index

    url, model = ollama_url(args.ollama_url, os.environ), _model(args)
    digest = embedding_model_digest(url, model)
    manifest = build_index(
        args.pricer_repo,
        args.out,
        embedder=make_embedder(url, model),
        embed_model=model,
        embed_digest=digest,
    )
    print(
        f"built {args.out}: {len(manifest.files)} files, pricer commit {manifest.pricer_commit}, "
        f"embedding model {model} ({digest})"
    )
    return 0


async def _ranks(docs: DocsSearch, cases: Sequence[Case], top_k: int) -> list[int | None]:
    ranks: list[int | None] = []
    for case in cases:
        sources = [p.source for p in await docs.search(case.question, top_k)]
        ranks.append(next((i for i, s in enumerate(sources, 1) if s in case.expect_sources), None))
    return ranks


def _check(args: argparse.Namespace) -> int:
    from weather_pricer_mcp.retrieval.index import open_docs_index

    if not 1 <= args.top_k <= 8:
        raise PricerMcpError(f"--top-k must be 1..8, got {args.top_k}")
    cases = [c for c in load_cases(args.cases) if c.expect_sources]
    url, model = ollama_url(args.ollama_url, os.environ), _model(args)
    docs = open_docs_index(args.index, embedder=make_embedder(url, model), expected_model=model)
    ranks = anyio.run(_ranks, docs, cases, args.top_k)
    lines = [
        f"Retrieval check: {args.index}, pricer commit {docs.manifest.pricer_commit}, "
        f"embedding model {model}, top {args.top_k}",
        "",
        "| Case | Result | Rank | Expected sources |",
        "| --- | --- | --- | --- |",
    ]
    for case, rank in zip(cases, ranks, strict=True):
        result = "miss" if rank is None else "hit"
        lines.append(f"| {case.id} | {result} | {rank or '-'} | {', '.join(case.expect_sources)} |")
    hits = sum(r is not None for r in ranks)
    lines += ["", f"hits: {hits}/{len(cases)} in top {args.top_k}"]
    print("\n".join(lines))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Runs ``build`` or ``check``.

    Args:
        argv: The arguments (None: ``sys.argv[1:]``).

    Returns:
        0 on success; 1 with ``error: ...`` on stderr when the extra is missing, or the repository,
        the index, the cases or Ollama are not usable; 2 when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is
        set without the ``[observability]`` extra.
    """
    args = parse_args(argv)
    return with_telemetry(os.environ, lambda: _command(args))


def _command(args: argparse.Namespace) -> int:
    try:
        return _build(args) if args.command == "build" else _check(args)
    except ImportError as e:
        print(
            f"error: the retrieval commands need the [retrieval] extra ({e}); {EXTRA_HINT}",
            file=sys.stderr,
        )
    except PricerMcpError as e:
        print(f"error: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
