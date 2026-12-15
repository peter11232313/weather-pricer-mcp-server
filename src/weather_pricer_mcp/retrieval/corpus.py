"""The documents the index is built from (spec 005 decision 1)."""

import hashlib
import subprocess
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from weather_pricer_mcp.retrieval.passages import DocsIndexError

CORPUS_GLOBS = ("README.md", "docs/architecture.md", "docs/decisions/*.md", "docs/specs/*.md")
"""The pricer repository's files in the corpus; globs are not recursive."""

EXCLUDED = frozenset({"docs/specs/_template.md"})
"""Matched by a glob, but not a document."""

METHODS_SOURCE = "weather-pricer-mcp-server:methods.md"
"""The ``source`` of this package's ``methods.md`` (what ``describe_methods`` returns)."""


@dataclass(frozen=True)
class CorpusFile:
    """One document of the corpus.

    Attributes:
        source: Its path relative to the repository (``/`` separated), or ``METHODS_SOURCE``.
        text: Its text (UTF-8, line endings normalised to LF).
        sha256: The sha256 of its UTF-8 bytes with line endings normalised to LF: what is
            indexed, and the same for a Windows (CRLF) and a Linux checkout of one commit.
    """

    source: str
    text: str
    sha256: str


def _corpus_file(source: str, raw: bytes) -> CorpusFile:
    lf = raw.replace(b"\r\n", b"\n")
    return CorpusFile(source=source, text=lf.decode("utf-8"), sha256=hashlib.sha256(lf).hexdigest())


def collect_corpus(repo: Path) -> list[CorpusFile]:
    """The corpus: the pricer repository's documents, then this package's ``methods.md``.

    Args:
        repo: The pricer repository's root.

    Returns:
        The files, sorted by source, ``methods.md`` last.

    Raises:
        DocsIndexError: ``repo`` is not a directory or has no ``README.md`` (not the pricer
            repository), so an index of ``methods.md`` alone is never built by mistake.
    """
    if not repo.is_dir():
        raise DocsIndexError(f"pricer repository not found: {repo} is not a directory")
    if not (repo / "README.md").is_file():
        raise DocsIndexError(f"{repo} has no README.md: is it the pricer repository?")
    paths = {p for pattern in CORPUS_GLOBS for p in repo.glob(pattern) if p.is_file()}
    sources = sorted(p.relative_to(repo).as_posix() for p in paths)
    corpus = [_corpus_file(s, (repo / s).read_bytes()) for s in sources if s not in EXCLUDED]
    methods = files("weather_pricer_mcp").joinpath("methods.md").read_bytes()
    corpus.append(_corpus_file(METHODS_SOURCE, methods))
    return corpus


def repo_commit(repo: Path) -> str:
    """The repository's ``HEAD`` commit, or ``"unknown"`` outside git (or without git).

    Args:
        repo: The repository's root.

    Returns:
        The full commit hash, or ``"unknown"``.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--show-toplevel", "HEAD"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError:
        return "unknown"
    lines = done.stdout.split()
    if done.returncode != 0 or len(lines) != 2 or Path(lines[0]).resolve() != repo.resolve():
        return "unknown"
    return lines[1]
