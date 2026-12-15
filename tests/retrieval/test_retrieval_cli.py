"""Spec 005 "Index build command" and "Retrieval check" (plan step 9):
``python -m weather_pricer_mcp.retrieval build|check``, as `main(argv) -> int`.

The CLI module binds ``make_embedder`` and ``embedding_model_digest`` at module level (imported
from `weather_pricer_mcp.retrieval.ollama_embed`); the tests replace both there with
`FakeOllamaEmbed` (a `HashEmbedding` and a fixed digest), so nothing reaches Ollama. The new API is
imported inside each test so that, before it exists, each test fails on its own.
"""

import json
import re
import shutil
from pathlib import Path
from typing import Any

import anyio
import pytest

pytest.importorskip("llama_index.core")

from retrieval.index_support import (  # noqa: E402
    FIXTURE_DIGEST,
    FakeOllamaEmbed,
    build_fixture_index,
)
from retrieval.retrieval_support import (  # noqa: E402
    CORPUS_SOURCES,
    DECISION,
    DOCS_REPO,
    HASH_MODEL,
    METHODS,
    HashEmbedding,
)

OLLAMA_URL = "http://ollama.test:11434"
DEFAULT_EMBED_MODEL = "nomic-embed-text"
MISSING_SOURCE = "docs/decisions/9999-not-in-the-corpus.md"

HIT_QUESTION = "Why is the value taken at the settlement station and not the nearest grid cell?"
MISS_QUESTION = "Which season is the winter 1991/92?"


def _case(case_id: str, question: str, sources: list[str]) -> dict[str, Any]:
    return {
        "id": case_id,
        "category": "docs",
        "question": question,
        "expect_tools": [{"name": "search_docs", "args": {"query": "any"}}],
        "expect_sources": sources,
        "must_mention": ["station"],
        "rubric": "Answers from the documents.",
    }


CHECK_CASES = [
    _case("doc-hit", HIT_QUESTION, [DECISION]),
    _case("doc-miss", MISS_QUESTION, [MISSING_SOURCE]),
]


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OLLAMA_HOST", "WEATHER_PRICER_EMBED_MODEL", "WEATHER_PRICER_DOCS_INDEX"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="module")
def index_dir(tmp_path_factory: pytest.TempPathFactory, no_network: None) -> Path:
    """The fixture index, built once."""
    return build_fixture_index(tmp_path_factory.mktemp("cli"))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "pricer"
    shutil.copytree(DOCS_REPO, path)
    return path


@pytest.fixture
def cases_file(tmp_path: Path) -> Path:
    path = tmp_path / "docs-cases.jsonl"
    path.write_text("".join(json.dumps(c) + "\n" for c in CHECK_CASES), encoding="utf-8")
    return path


def _patched_main(monkeypatch: pytest.MonkeyPatch, fake: FakeOllamaEmbed) -> Any:
    import weather_pricer_mcp.retrieval.__main__ as cli

    monkeypatch.setattr(cli, "make_embedder", fake.make_embedder)
    monkeypatch.setattr(cli, "embedding_model_digest", fake.embedding_model_digest)
    return cli.main


def _sources_found(index_dir: Path, question: str, top_k: int) -> list[str]:
    """What the index itself returns for ``question`` (the oracle for the check's ranks)."""
    from weather_pricer_mcp.retrieval.index import open_docs_index

    docs = open_docs_index(index_dir, embedder=HashEmbedding(), expected_model=HASH_MODEL)

    async def search() -> list[str]:
        return [p.source for p in await docs.search(question, top_k)]

    return anyio.run(search)


def _rank(sources: list[str], expected: list[str]) -> int | None:
    return next((i for i, s in enumerate(sources, start=1) if s in expected), None)


def _row(stdout: str, case_id: str) -> list[str]:
    """The cells of the Markdown table row naming ``case_id``."""
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in stdout.splitlines()
        if line.lstrip().startswith("|")
    ]
    (row,) = [r for r in rows if case_id in r]
    return row


def _assert_clean_error(code: int, err: str, *named: str) -> None:
    assert code == 1
    assert err.startswith("error: "), err
    for name in named:
        assert name in err, err
    assert "Traceback" not in err


# --- build ----------------------------------------------------------------------------------


@pytest.mark.usefixtures("clean_env")
def test_retrieval_build_writes_index_and_manifest_with_the_model_and_its_digest(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from weather_pricer_mcp.retrieval.manifest import read_manifest

    fake = FakeOllamaEmbed()
    main = _patched_main(monkeypatch, fake)
    out = tmp_path / "docs-index"

    code = main(
        ["build", "--pricer-repo", str(repo), "--out", str(out)]
        + ["--embed-model", HASH_MODEL, "--ollama-url", OLLAMA_URL]
    )

    assert code == 0
    manifest = read_manifest(out)
    assert manifest.embedding_model == HASH_MODEL
    assert manifest.embedding_digest == FIXTURE_DIGEST
    assert {f.source for f in manifest.files} == CORPUS_SOURCES | {METHODS}
    assert fake.digest_calls == [(OLLAMA_URL, HASH_MODEL)]
    assert fake.embedder_calls == [(OLLAMA_URL, HASH_MODEL)]
    assert len(list(out.iterdir())) > 1  # the store beside the manifest


@pytest.mark.parametrize(
    ("ollama_host", "url"),
    [(None, "http://localhost:11434"), ("ollama.test", "http://ollama.test:11434")],
)
@pytest.mark.usefixtures("clean_env")
def test_retrieval_build_defaults_to_nomic_embed_text_on_the_evals_ollama_url(
    ollama_host: str | None,
    url: str,
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from weather_pricer_mcp.retrieval.manifest import read_manifest

    if ollama_host is not None:
        monkeypatch.setenv("OLLAMA_HOST", ollama_host)
    fake = FakeOllamaEmbed()
    main = _patched_main(monkeypatch, fake)
    out = tmp_path / "docs-index"

    code = main(["build", "--pricer-repo", str(repo), "--out", str(out)])

    assert code == 0
    assert fake.digest_calls == [(url, DEFAULT_EMBED_MODEL)]
    assert fake.embedder_calls == [(url, DEFAULT_EMBED_MODEL)]
    assert read_manifest(out).embedding_model == DEFAULT_EMBED_MODEL


@pytest.mark.usefixtures("clean_env")
def test_retrieval_build_bad_repo_exits_1_naming_it_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    main = _patched_main(monkeypatch, FakeOllamaEmbed())
    out = tmp_path / "docs-index"

    code = main(["build", "--pricer-repo", str(tmp_path / "no-such-repo"), "--out", str(out)])

    _assert_clean_error(code, capsys.readouterr().err, "no-such-repo")
    assert not (out / "manifest.json").exists()


@pytest.mark.usefixtures("clean_env")
def test_retrieval_build_model_not_pulled_exits_1_naming_ollama_pull(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    message = (
        f"model {DEFAULT_EMBED_MODEL!r} is not pulled on the Ollama server at {OLLAMA_URL}: "
        f"run `ollama pull {DEFAULT_EMBED_MODEL}`"
    )
    main = _patched_main(monkeypatch, FakeOllamaEmbed(digest_error=DocsIndexError(message)))
    out = tmp_path / "docs-index"

    code = main(["build", "--pricer-repo", str(repo), "--out", str(out)])

    _assert_clean_error(code, capsys.readouterr().err, f"ollama pull {DEFAULT_EMBED_MODEL}")
    assert not (out / "manifest.json").exists()


class _FailingEmbedding(HashEmbedding):
    """Fails on the first document, as Ollama does when it stops part way through a build."""

    def _get_text_embedding(self, text: str) -> list[float]:
        raise ConnectionError("ollama went away")


@pytest.mark.usefixtures("clean_env")
def test_retrieval_build_embedding_failure_exits_1_naming_it_without_traceback(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeOllamaEmbed()
    main = _patched_main(monkeypatch, fake)
    import weather_pricer_mcp.retrieval.__main__ as cli

    monkeypatch.setattr(cli, "make_embedder", lambda url, model: _FailingEmbedding())
    out = tmp_path / "docs-index"

    code = main(["build", "--pricer-repo", str(repo), "--out", str(out)])

    _assert_clean_error(code, capsys.readouterr().err, "ollama went away")
    assert not (out / "manifest.json").exists()


# --- check ----------------------------------------------------------------------------------


@pytest.mark.parametrize("top_k", [4, 1])
@pytest.mark.usefixtures("clean_env")
def test_retrieval_check_prints_per_case_hit_or_miss_rank_and_total(
    top_k: int,
    index_dir: Path,
    cases_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeOllamaEmbed()
    main = _patched_main(monkeypatch, fake)
    hit_rank = _rank(_sources_found(index_dir, HIT_QUESTION, top_k), [DECISION])
    argv = ["check", "--index", str(index_dir), "--cases", str(cases_file)]
    argv += ["--embed-model", HASH_MODEL, "--ollama-url", OLLAMA_URL]
    if top_k != 4:
        argv += ["--top-k", str(top_k)]

    code = main(argv)

    out = capsys.readouterr().out
    assert code == 0
    assert any(re.fullmatch(r"\|(\s*:?-+:?\s*\|)+", line.strip()) for line in out.splitlines())
    hit_row = _row(out, "doc-hit")
    if hit_rank is None:
        assert "miss" in hit_row
    else:
        assert "hit" in hit_row
        assert str(hit_rank) in hit_row
    assert "miss" in _row(out, "doc-miss")
    hits = 1 if hit_rank is not None else 0
    assert f"hits: {hits}/2 in top {top_k}" in out
    assert fake.embedder_calls == [(OLLAMA_URL, HASH_MODEL)]


@pytest.mark.usefixtures("clean_env")
def test_retrieval_check_settlement_question_is_a_hit_in_top_4(
    index_dir: Path,
    cases_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = _patched_main(monkeypatch, FakeOllamaEmbed())

    code = main(
        ["check", "--index", str(index_dir), "--cases", str(cases_file)]
        + ["--embed-model", HASH_MODEL]
    )

    assert code == 0
    assert "hits: 1/2 in top 4" in capsys.readouterr().out


@pytest.mark.usefixtures("clean_env")
def test_retrieval_check_missing_index_exits_1_naming_it(
    tmp_path: Path,
    cases_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = _patched_main(monkeypatch, FakeOllamaEmbed())

    code = main(
        ["check", "--index", str(tmp_path / "no-such-index"), "--cases", str(cases_file)]
        + ["--embed-model", HASH_MODEL]
    )

    _assert_clean_error(code, capsys.readouterr().err, "no-such-index")


@pytest.mark.usefixtures("clean_env")
def test_retrieval_check_index_of_another_model_exits_1_naming_both(
    index_dir: Path,
    cases_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = _patched_main(monkeypatch, FakeOllamaEmbed())

    code = main(["check", "--index", str(index_dir), "--cases", str(cases_file)])

    _assert_clean_error(code, capsys.readouterr().err, DEFAULT_EMBED_MODEL, HASH_MODEL)


@pytest.mark.usefixtures("clean_env")
def test_retrieval_check_missing_cases_file_exits_1_naming_it(
    index_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = _patched_main(monkeypatch, FakeOllamaEmbed())

    code = main(
        ["check", "--index", str(index_dir), "--cases", str(tmp_path / "no-such-cases.jsonl")]
        + ["--embed-model", HASH_MODEL]
    )

    _assert_clean_error(code, capsys.readouterr().err, "no-such-cases.jsonl")
