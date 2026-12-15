"""Spec 005 AC "Cases" (plan step 13): the committed evals/docs-cases.jsonl and
evals/docs-corpus.toml.

The pricer-repository checks read the repository at the recorded commit with ``git show``: the
repository is WEATHER_PRICER_REPO, else the sibling folder named in docs-corpus.toml; they are
skipped when neither is a git checkout. Mentions are matched with the graders' own `term_found`,
on text normalised as `grade_mentions` normalises an answer (NFKC, casefold).
"""

import os
import re
import subprocess
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from mcp.client import Client

from eval_support import REPO_ROOT, FixturePricer
from weather_pricer_mcp.evals.cases import Case, Category, load_cases
from weather_pricer_mcp.evals.graders import term_found
from weather_pricer_mcp.retrieval.corpus import METHODS_SOURCE
from weather_pricer_mcp.retrieval.passages import Passage
from weather_pricer_mcp.server import build_server
from weather_pricer_mcp.tools import read_methods_text

DOCS_CASES = REPO_ROOT / "evals" / "docs-cases.jsonl"
DOCS_CORPUS = REPO_ROOT / "evals" / "docs-corpus.toml"
CASES = REPO_ROOT / "evals" / "cases.jsonl"


@dataclass
class FakeDocs:
    """A `DocsSearch` that finds nothing: only the tool's schema is needed here."""

    async def search(self, query: str, top_k: int) -> list[Passage]:
        return []


def _docs_cases() -> list[Case]:
    return load_cases(DOCS_CASES)


def _corpus() -> dict[str, Any]:
    with DOCS_CORPUS.open("rb") as f:
        return tomllib.load(f)


def _normalised(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _synonyms(term: str | list[str]) -> list[str]:
    return [term] if isinstance(term, str) else list(term)


def _pricer_repo() -> Path:
    configured = os.environ.get("WEATHER_PRICER_REPO")
    repo = Path(configured) if configured else REPO_ROOT.parent / str(_corpus()["pricer_repo"])
    if not (repo / ".git").exists():
        pytest.skip(f"pricer repository not checked out at {repo} (set WEATHER_PRICER_REPO)")
    return repo


def _git_show(repo: Path, commit: str, source: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{source}"],
        capture_output=True,
        timeout=60,
        check=False,
    )


def _source_text(repo: Path, commit: str, source: str) -> str:
    if source == METHODS_SOURCE:
        return read_methods_text()
    done = _git_show(repo, commit, source)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return done.stdout.decode("utf-8")


# --- the case file ---------------------------------------------------------------------------


def test_docs_cases_file_has_eight_docs_cases() -> None:
    cases = _docs_cases()

    assert len(cases) == 8
    assert {c.category for c in cases} == {Category.DOCS}


@pytest.mark.parametrize("case", _docs_cases(), ids=lambda c: c.id)
def test_docs_case_expects_search_docs_with_sources_and_mentions(case: Case) -> None:
    assert "search_docs" in [call.name for call in case.expect_tools]
    assert case.expect_sources
    assert case.must_mention
    assert not case.refuse


def test_docs_cases_ids_do_not_collide_with_the_main_cases() -> None:
    main_ids = {c.id for c in load_cases(CASES)}
    docs_ids = {c.id for c in _docs_cases()}

    assert not main_ids & docs_ids


@pytest.mark.anyio
async def test_docs_cases_expected_call_args_are_in_the_search_docs_schema() -> None:
    async with Client(build_server(FixturePricer(), docs=FakeDocs())) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    properties = set(tools["search_docs"].input_schema.get("properties", {}))

    for case in _docs_cases():
        for call in case.expect_tools:
            assert call.name in tools, case.id
            if call.name == "search_docs":
                assert set(call.args) <= properties, (case.id, sorted(call.args))


def test_docs_corpus_records_the_pricer_repo_and_a_full_commit() -> None:
    corpus = _corpus()

    assert corpus["pricer_repo"] == "weather-derivatives-pricer"
    assert re.fullmatch(r"[0-9a-f]{40}", corpus["pricer_commit"])


# --- against the pricer repository at the recorded commit ------------------------------------


@pytest.mark.parametrize("case", _docs_cases(), ids=lambda c: c.id)
def test_docs_case_expected_sources_exist_at_the_recorded_commit(case: Case) -> None:
    repo = _pricer_repo()
    commit = str(_corpus()["pricer_commit"])

    for source in case.expect_sources:
        if source == METHODS_SOURCE:
            continue
        done = _git_show(repo, commit, source)
        assert done.returncode == 0, f"{case.id}: {source} not in {commit}"


@pytest.mark.parametrize("case", _docs_cases(), ids=lambda c: c.id)
def test_docs_case_each_mention_group_is_in_an_expected_source(case: Case) -> None:
    repo = _pricer_repo()
    commit = str(_corpus()["pricer_commit"])
    texts = [_normalised(_source_text(repo, commit, s)) for s in case.expect_sources]

    missing = [
        " / ".join(_synonyms(term))
        for term in case.must_mention
        if not any(term_found(o, text) for o in _synonyms(term) for text in texts)
    ]

    assert not missing, f"{case.id}: not in {', '.join(case.expect_sources)}: {missing}"
