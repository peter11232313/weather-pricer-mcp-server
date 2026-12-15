"""Spec 005 retrieval core without LlamaIndex (plan step 5): the passage models, the corpus and the
manifest, over the fixture repo tests/fixtures/docs_repo/.

The new API is imported inside each test so that, before it exists, each test fails on its own.
"""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from support import FIXTURES_DIR

from weather_pricer_mcp.errors import PricerMcpError
from weather_pricer_mcp.tools import read_methods_text

DOCS_REPO = FIXTURES_DIR / "docs_repo"
# The three fixture files inside the corpus globs (spec 005 decision 1).
CORPUS_SOURCES = {
    "README.md",
    "docs/decisions/0003-city-value-at-settlement-station.md",
    "docs/specs/003-burn-analysis.md",
}
# In the fixture repo but outside the corpus: the development log and the spec template.
EXCLUDED_SOURCES = {"docs/DEVELOPMENT-LOG.md", "docs/specs/_template.md"}
METHODS = "weather-pricer-mcp-server:methods.md"

SPEC_RESULT = {
    "passages": [
        {
            "source": "docs/decisions/0003-city-value-at-settlement-station.md",
            "heading": "Context",
            "text": "ERA5 is on a 0.25° grid (~28 km N–S, ~17 km E–W at 52° N).",
        }
    ]
}


def _copy_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "pricer"
    shutil.copytree(DOCS_REPO, repo)
    return repo


# --- passages -------------------------------------------------------------------------------


def test_search_result_spec_example_validates_and_round_trips() -> None:
    from weather_pricer_mcp.retrieval.passages import Passage, SearchResult

    result = SearchResult.model_validate(SPEC_RESULT)

    assert result.model_dump() == SPEC_RESULT
    assert isinstance(result.passages[0], Passage)


@pytest.mark.parametrize(
    "body",
    [
        {"passages": [{**SPEC_RESULT["passages"][0], "score": 0.91}]},
        {**SPEC_RESULT, "query": "grid"},
        {"passages": [{"source": "README.md", "heading": "Seasons"}]},
    ],
    ids=["passage-score", "result-extra", "passage-missing-text"],
)
def test_search_result_unknown_or_missing_field_is_rejected(body: dict[str, object]) -> None:
    from weather_pricer_mcp.retrieval.passages import SearchResult

    with pytest.raises(ValidationError):
        SearchResult.model_validate(body)


def test_passage_is_frozen() -> None:
    from weather_pricer_mcp.retrieval.passages import Passage

    passage = Passage(source="README.md", heading="Seasons", text="A season is labelled.")

    with pytest.raises(ValidationError):
        passage.__setattr__("text", "changed")


def test_docs_index_error_is_a_package_error() -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    assert issubclass(DocsIndexError, PricerMcpError)


# --- corpus ---------------------------------------------------------------------------------


def test_collect_corpus_takes_the_globbed_files_and_methods_and_excludes_log_and_template() -> None:
    from weather_pricer_mcp.retrieval.corpus import METHODS_SOURCE, collect_corpus

    sources = {f.source for f in collect_corpus(DOCS_REPO)}

    assert METHODS_SOURCE == METHODS
    assert sources == CORPUS_SOURCES | {METHODS}
    assert not sources & EXCLUDED_SOURCES


def test_collect_corpus_sha256_is_of_each_file_s_lf_normalised_bytes() -> None:
    # Owner-approved edit (mid-way review): LF-normalised, so Windows and CI hash alike.
    from weather_pricer_mcp.retrieval.corpus import collect_corpus

    files = {f.source: f for f in collect_corpus(DOCS_REPO)}

    for source in CORPUS_SOURCES:
        raw = (DOCS_REPO / source).read_bytes().replace(b"\r\n", b"\n")
        expected = hashlib.sha256(raw).hexdigest()
        assert files[source].sha256 == expected, source
    assert len(files[METHODS].sha256) == 64


def test_collect_corpus_text_is_the_file_text_and_methods_is_the_packaged_text() -> None:
    from weather_pricer_mcp.retrieval.corpus import collect_corpus

    files = {f.source: f for f in collect_corpus(DOCS_REPO)}

    for source in CORPUS_SOURCES:
        text = (DOCS_REPO / source).read_text(encoding="utf-8")
        assert files[source].text.replace("\r\n", "\n") == text, source
    assert files[METHODS].text == read_methods_text()


def test_collect_corpus_is_deterministic() -> None:
    from weather_pricer_mcp.retrieval.corpus import collect_corpus

    assert collect_corpus(DOCS_REPO) == collect_corpus(DOCS_REPO)


def test_collect_corpus_ignores_files_outside_the_globs(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.corpus import collect_corpus

    repo = _copy_repo(tmp_path)
    (repo / "docs" / "decisions" / "nested").mkdir()
    (repo / "docs" / "decisions" / "nested" / "deep.md").write_text("# Deep\n", encoding="utf-8")
    (repo / "docs" / "notes.md").write_text("# Notes\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "Pricer.java").write_text("class Pricer {}\n", encoding="utf-8")

    sources = {f.source for f in collect_corpus(repo)}

    assert sources == CORPUS_SOURCES | {METHODS}


def test_repo_commit_outside_git_is_unknown(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.corpus import repo_commit

    assert repo_commit(_copy_repo(tmp_path)) == "unknown"


def test_repo_commit_in_a_git_repo_is_its_head(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.corpus import repo_commit

    if shutil.which("git") is None:
        pytest.skip("git is not on PATH")
    repo = _copy_repo(tmp_path)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True)
    head = subprocess.run(
        [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()

    assert repo_commit(repo) == head


# --- manifest -------------------------------------------------------------------------------


def _manifest_json() -> dict[str, object]:
    return {
        "pricer_commit": "0123456789abcdef0123456789abcdef01234567",
        "embedding_model": "nomic-embed-text",
        "embedding_digest": "0a109f422b47",
        "chunking": {"parser": "MarkdownNodeParser"},
        "files": [{"source": "README.md", "sha256": "c" * 64}],
    }


def _write_manifest_json(index_dir: Path, body: object) -> None:
    from weather_pricer_mcp.retrieval.manifest import MANIFEST_FILE

    index_dir.mkdir(parents=True, exist_ok=True)
    (index_dir / MANIFEST_FILE).write_text(json.dumps(body), encoding="utf-8")


def test_manifest_write_then_read_round_trips(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.manifest import Manifest, read_manifest, write_manifest

    manifest = Manifest.model_validate(_manifest_json())

    write_manifest(tmp_path / "index", manifest)

    assert read_manifest(tmp_path / "index") == manifest
    assert manifest.files[0].source == "README.md"


def test_manifest_file_is_manifest_json(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.manifest import MANIFEST_FILE, read_manifest

    _write_manifest_json(tmp_path, _manifest_json())

    assert MANIFEST_FILE == "manifest.json"
    assert read_manifest(tmp_path).embedding_model == "nomic-embed-text"


def test_read_manifest_missing_raises_naming_the_path(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.manifest import read_manifest
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    with pytest.raises(DocsIndexError, match="no-index"):
        read_manifest(tmp_path / "no-index")


def test_read_manifest_not_json_raises_naming_the_file(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.manifest import MANIFEST_FILE, read_manifest
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    (tmp_path / MANIFEST_FILE).write_text("{not json", encoding="utf-8")

    with pytest.raises(DocsIndexError, match="manifest"):
        read_manifest(tmp_path)


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"built_at": "2026-12-15"}, "built_at"),
        ({"embedding_model": None}, "embedding_model"),
    ],
    ids=["unknown-field", "bad-model"],
)
def test_read_manifest_invalid_raises_naming_the_field(
    change: dict[str, object], field: str, tmp_path: Path
) -> None:
    from weather_pricer_mcp.retrieval.manifest import read_manifest
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    _write_manifest_json(tmp_path, {**_manifest_json(), **change})

    with pytest.raises(DocsIndexError, match=field):
        read_manifest(tmp_path)


# --- no LlamaIndex needed -------------------------------------------------------------------


def test_retrieval_core_modules_import_without_llama_index() -> None:
    code = (
        "import sys\n"
        "sys.modules['llama_index'] = None\n"
        "import weather_pricer_mcp.retrieval\n"
        "import weather_pricer_mcp.retrieval.passages\n"
        "import weather_pricer_mcp.retrieval.corpus\n"
        "import weather_pricer_mcp.retrieval.manifest\n"
    )

    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False
    )

    assert done.returncode == 0, done.stderr


# --- review SHOULD: a wrong --pricer-repo fails instead of indexing methods.md alone ------------


def test_collect_corpus_missing_repo_raises_naming_it(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.corpus import collect_corpus
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    with pytest.raises(DocsIndexError, match="no-such-repo"):
        collect_corpus(tmp_path / "no-such-repo")


def test_collect_corpus_repo_without_readme_raises_naming_it(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.corpus import collect_corpus
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    (tmp_path / "docs").mkdir()

    with pytest.raises(DocsIndexError, match="README.md"):
        collect_corpus(tmp_path)


def test_collect_corpus_crlf_and_lf_checkouts_hash_alike(tmp_path: Path) -> None:
    from weather_pricer_mcp.retrieval.corpus import collect_corpus

    lf = _copy_repo(tmp_path / "lf")
    crlf = _copy_repo(tmp_path / "crlf")
    for path in [lf / "README.md", crlf / "README.md"]:
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    (crlf / "README.md").write_bytes((crlf / "README.md").read_bytes().replace(b"\n", b"\r\n"))

    assert collect_corpus(lf) == collect_corpus(crlf)
