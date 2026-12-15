"""Spec 005 AC "Build" and "Search" over the LlamaIndex index (plan step 7), and the start-up
errors of `open_docs_index`.

The fixture repo is tests/fixtures/docs_repo/, copied to a temporary folder (outside git, so its
commit is "unknown"); embeddings come from `HashEmbedding`, offline. The new API is imported
inside each helper so that, before it exists, each test fails on its own.
"""

import hashlib
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mcp.client import Client

from eval_support import FixturePricer
from weather_pricer_mcp.server import build_server

pytest.importorskip("llama_index.core")

from retrieval.retrieval_support import (  # noqa: E402
    CONTEXT_BODY,
    CONTEXT_HEADING,
    CORPUS_SOURCES,
    DECISION,
    DOCS_REPO,
    EXCLUDED_SOURCES,
    HASH_MODEL,
    METHODS,
    HashEmbedding,
)

if TYPE_CHECKING:
    from weather_pricer_mcp.retrieval.manifest import Manifest
    from weather_pricer_mcp.retrieval.passages import DocsSearch, Passage

QUERY = "settlement station"


def _build(repo: Path, out: Path) -> "Manifest":
    from weather_pricer_mcp.retrieval.index import build_index

    return build_index(repo, out, embedder=HashEmbedding(), embed_model=HASH_MODEL)


def _open(index_dir: Path, expected_model: str = HASH_MODEL) -> "DocsSearch":
    from weather_pricer_mcp.retrieval.index import open_docs_index

    return open_docs_index(index_dir, embedder=HashEmbedding(), expected_model=expected_model)


async def _search(index_dir: Path, query: str = QUERY, top_k: int = 4) -> list["Passage"]:
    return await _open(index_dir).search(query, top_k)


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory, no_network: None) -> Path:
    """The fixture docs repo, copied outside git."""
    path = tmp_path_factory.mktemp("pricer") / "repo"
    shutil.copytree(DOCS_REPO, path)
    return path


@pytest.fixture(scope="module")
def built(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, no_network: None
) -> tuple[Path, "Manifest"]:
    """An index built once from the fixture repo, and the manifest `build_index` returned."""
    out = tmp_path_factory.mktemp("index") / "docs-index"
    return out, _build(repo, out)


# --- build ----------------------------------------------------------------------------------


def test_build_index_manifest_names_every_corpus_file_with_its_sha256(
    built: tuple[Path, "Manifest"],
) -> None:
    _, manifest = built

    files = {f.source: f.sha256 for f in manifest.files}

    assert set(files) == CORPUS_SOURCES | {METHODS}
    for source in CORPUS_SOURCES:
        # Owner-approved edit (mid-way review): the hash is of the LF-normalised bytes.
        raw = (DOCS_REPO / source).read_bytes().replace(b"\r\n", b"\n")
        assert files[source] == hashlib.sha256(raw).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", files[METHODS])


def test_build_index_manifest_records_model_chunking_and_commit(
    built: tuple[Path, "Manifest"],
) -> None:
    _, manifest = built

    assert manifest.embedding_model == HASH_MODEL
    assert manifest.chunking
    assert manifest.pricer_commit == "unknown"


def test_build_index_writes_the_manifest_it_returns(built: tuple[Path, "Manifest"]) -> None:
    from weather_pricer_mcp.retrieval.manifest import read_manifest

    out, manifest = built

    assert read_manifest(out) == manifest


@pytest.mark.anyio
async def test_build_index_files_outside_the_corpus_are_not_indexed(
    built: tuple[Path, "Manifest"],
) -> None:
    out, manifest = built

    passages = await _search(out, top_k=8)

    assert not {f.source for f in manifest.files} & EXCLUDED_SOURCES
    assert not {p.source for p in passages} & EXCLUDED_SOURCES


def test_build_index_twice_from_the_same_files_gives_the_same_manifest(
    repo: Path, tmp_path: Path
) -> None:
    from weather_pricer_mcp.retrieval.manifest import MANIFEST_FILE

    first = _build(repo, tmp_path / "one")
    second = _build(repo, tmp_path / "two")

    assert first == second
    assert (tmp_path / "one" / MANIFEST_FILE).read_bytes() == (
        tmp_path / "two" / MANIFEST_FILE
    ).read_bytes()


# --- search ---------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_search_settlement_station_best_first_is_the_decision_context(
    built: tuple[Path, "Manifest"],
) -> None:
    out, _ = built

    passages = await _search(out)

    assert passages, "no passages"
    best = passages[0]
    assert (best.source, best.heading) == (DECISION, CONTEXT_HEADING)


@pytest.mark.anyio
@pytest.mark.parametrize("top_k", [1, 2, 4, 8])
async def test_search_returns_at_most_top_k_passages(
    top_k: int, built: tuple[Path, "Manifest"]
) -> None:
    out, _ = built

    passages = await _search(out, top_k=top_k)

    assert 1 <= len(passages) <= top_k
    assert passages[0].source == DECISION


@pytest.mark.anyio
async def test_search_passage_text_is_the_section_body_without_its_heading_line(
    built: tuple[Path, "Manifest"],
) -> None:
    out, _ = built

    best = (await _search(out))[0]

    # Owner-approved edit (mid-way review): exactly the stored passage, no normalising.
    assert best.text == CONTEXT_BODY


@pytest.mark.anyio
async def test_search_passages_have_source_heading_and_text_and_no_markdown_heading_marks(
    built: tuple[Path, "Manifest"],
) -> None:
    out, _ = built

    passages = await _search(out, top_k=8)

    for p in passages:
        assert p.source in CORPUS_SOURCES | {METHODS}, p.source
        assert p.heading and not p.heading.startswith("#"), p.heading
        assert not p.text.lstrip().startswith("#"), p.text


@pytest.mark.anyio
async def test_search_docs_tool_over_the_index_returns_the_stored_passages_verbatim(
    built: tuple[Path, "Manifest"],
) -> None:
    out, _ = built
    docs = _open(out)
    stored = await docs.search(QUERY, 3)

    async with Client(build_server(FixturePricer(), docs=docs)) as client:
        result = await client.call_tool("search_docs", {"query": QUERY, "top_k": 3})

    assert not result.is_error
    assert result.structured_content == {"passages": [p.model_dump() for p in stored]}


# --- open_docs_index: start-up errors ---------------------------------------------------------


def test_open_docs_index_missing_dir_raises_naming_it(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    with pytest.raises(DocsIndexError, match="no-such-index"):
        _open(tmp_path / "no-such-index")


def test_open_docs_index_without_manifest_raises_naming_the_manifest(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    (tmp_path / "empty-index").mkdir()

    with pytest.raises(DocsIndexError, match="manifest"):
        _open(tmp_path / "empty-index")


def test_open_docs_index_invalid_manifest_raises_naming_the_manifest(
    built: tuple[Path, "Manifest"], tmp_path: Path
) -> None:
    from weather_pricer_mcp.retrieval.manifest import MANIFEST_FILE
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    out, _ = built
    broken = tmp_path / "bad-manifest"
    shutil.copytree(out, broken)
    (broken / MANIFEST_FILE).write_text("{not json", encoding="utf-8")

    with pytest.raises(DocsIndexError, match="manifest"):
        _open(broken)


def test_open_docs_index_unreadable_store_raises_naming_the_index(
    built: tuple[Path, "Manifest"], tmp_path: Path
) -> None:
    from weather_pricer_mcp.retrieval.manifest import MANIFEST_FILE
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    out, _ = built
    broken = tmp_path / "store-gone"
    broken.mkdir()
    shutil.copy2(out / MANIFEST_FILE, broken / MANIFEST_FILE)

    with pytest.raises(DocsIndexError, match="store-gone"):
        _open(broken)


def test_open_docs_index_other_embedding_model_raises_naming_both(
    built: tuple[Path, "Manifest"],
) -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    out, _ = built

    with pytest.raises(DocsIndexError) as info:
        _open(out, expected_model="nomic-embed-text")

    assert "nomic-embed-text" in str(info.value)
    assert HASH_MODEL in str(info.value)


# --- review SHOULD: the manifest records the embedding model's digest -------------------------


def test_build_index_records_the_embedding_digest_it_is_given(repo: Path, tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.index import build_index
    from weather_pricer_mcp.retrieval.manifest import read_manifest

    manifest = build_index(
        repo,
        tmp_path / "idx",
        embedder=HashEmbedding(),
        embed_model=HASH_MODEL,
        embed_digest="abc123",
    )

    assert manifest.embedding_digest == "abc123"
    assert read_manifest(tmp_path / "idx").embedding_digest == "abc123"


def test_build_index_over_an_old_index_replaces_its_manifest(repo: Path, tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.manifest import read_manifest

    out = tmp_path / "idx"
    _build(repo, out)
    (out / "manifest.json").write_text("{stale", encoding="utf-8")

    manifest = _build(repo, out)

    assert read_manifest(out) == manifest
