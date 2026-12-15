"""Spec 005 "Tool only with an index" at start-up (plan step 10): ``weather-pricer-mcp
--docs-index <dir>`` or ``WEATHER_PRICER_DOCS_INDEX``; the embedding model from
``WEATHER_PRICER_EMBED_MODEL`` (default ``nomic-embed-text``) on the Ollama URL the evals use
(``OLLAMA_HOST``, else the default).

``MCPServer.run`` is replaced by a recorder, so a test sees the server `main` would have run, or
that it never got that far. ``make_embedder`` is replaced in `weather_pricer_mcp.__main__` (where
the entry point binds it) by `FakeOllamaEmbed`. Every httpx client is routed to a fake Ollama that
records requests: start-up must make none (plan D3). The new API is imported inside each test so
that, before it exists, each test fails on its own.
"""

import shutil
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer

pytest.importorskip("llama_index.core")

from ollama_support import PRICER_URL, FakeOllama  # noqa: E402
from retrieval.index_support import FakeOllamaEmbed, build_fixture_index  # noqa: E402
from retrieval.retrieval_support import DECISION, HASH_MODEL  # noqa: E402
from test_eval_ollama_cli import Router, _route_httpx  # noqa: E402

FOUR_TOOLS = {"list_cities", "price_contract", "run_backtest", "describe_methods"}
FIVE_TOOLS = FOUR_TOOLS | {"search_docs"}
DEFAULT_EMBED_MODEL = "nomic-embed-text"


@pytest.fixture(scope="module")
def index_dir(tmp_path_factory: pytest.TempPathFactory, no_network: None) -> Path:
    """The fixture index, built once."""
    return build_fixture_index(tmp_path_factory.mktemp("server"))


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake pricer's URL; no index, model or Ollama host from the environment."""
    monkeypatch.setenv("PRICER_URL", PRICER_URL)
    for name in ("WEATHER_PRICER_DOCS_INDEX", "WEATHER_PRICER_EMBED_MODEL", "OLLAMA_HOST"):
        monkeypatch.delenv(name, raising=False)


class Started:
    """What `main` did: the servers it ran, the embedders it made, the requests it sent."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, patch_embedder: bool = True) -> None:
        import weather_pricer_mcp.__main__ as entry

        self.runs: list[tuple[MCPServer, tuple[Any, ...], dict[str, Any]]] = []
        self.embed = FakeOllamaEmbed()
        self.router = Router(FakeOllama(), pricer_up=True)
        _route_httpx(monkeypatch, self.router)

        def run(server: MCPServer, *args: Any, **kwargs: Any) -> None:
            self.runs.append((server, args, kwargs))

        monkeypatch.setattr(MCPServer, "run", run)
        if patch_embedder:
            monkeypatch.setattr(entry, "make_embedder", self.embed.make_embedder)
        self.main = entry.main

    @property
    def server(self) -> MCPServer:
        ((server, _, _),) = self.runs
        return server

    @property
    def ollama_requests(self) -> list[str]:
        return [r.url.path for r in self.router.requests if r.url.path.startswith("/api/")]


def _tool_names(server: MCPServer) -> set[str]:
    async def names() -> set[str]:
        async with Client(server) as client:
            return {t.name for t in (await client.list_tools()).tools}

    return anyio.run(names)


def _search_sources(server: MCPServer, query: str) -> list[str]:
    async def search() -> list[str]:
        async with Client(server) as client:
            result = await client.call_tool("search_docs", {"query": query})
        assert not result.is_error, result.content
        assert isinstance(result.structured_content, dict)
        return [p["source"] for p in result.structured_content["passages"]]

    return anyio.run(search)


def _assert_failed_before_run(started: Started, code: int, err: str, *named: str) -> None:
    assert code == 1
    assert started.runs == []
    assert err.startswith("error: "), err
    for name in named:
        assert name in err, err
    assert "Traceback" not in err


# --- with a valid index -----------------------------------------------------------------------


@pytest.mark.usefixtures("env")
def test_main_docs_index_flag_serves_five_tools_with_the_configured_embedder(
    index_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    monkeypatch.setenv("OLLAMA_HOST", "ollama.test")
    started = Started(monkeypatch)

    code = started.main(["--docs-index", str(index_dir)])

    assert code == 0
    assert _tool_names(started.server) == FIVE_TOOLS
    assert started.embed.embedder_calls == [("http://ollama.test:11434", HASH_MODEL)]
    assert _search_sources(started.server, "settlement station")[0] == DECISION
    assert started.ollama_requests == []  # D3: no Ollama contact at start-up


@pytest.mark.usefixtures("env")
def test_main_docs_index_from_env_serves_five_tools(
    index_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    monkeypatch.setenv("WEATHER_PRICER_DOCS_INDEX", str(index_dir))
    started = Started(monkeypatch)

    code = started.main([])

    assert code == 0
    assert _tool_names(started.server) == FIVE_TOOLS
    assert started.ollama_requests == []


@pytest.mark.usefixtures("env")
def test_main_docs_index_flag_wins_over_env(
    index_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    monkeypatch.setenv("WEATHER_PRICER_DOCS_INDEX", str(tmp_path / "no-such-index"))
    started = Started(monkeypatch)

    code = started.main(["--docs-index", str(index_dir)])

    assert code == 0
    assert _tool_names(started.server) == FIVE_TOOLS


@pytest.mark.usefixtures("env")
def test_main_docs_index_with_real_ollama_embedder_starts_without_contacting_ollama(
    index_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real make_embedder: creating the Ollama embedder must not reach Ollama (D3).
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    monkeypatch.setenv("OLLAMA_HOST", "ollama.test")
    started = Started(monkeypatch, patch_embedder=False)

    code = started.main(["--docs-index", str(index_dir)])

    assert code == 0
    assert _tool_names(started.server) == FIVE_TOOLS
    assert started.ollama_requests == []


@pytest.mark.usefixtures("env")
def test_main_without_docs_index_serves_the_four_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    started = Started(monkeypatch, patch_embedder=False)

    code = started.main([])

    assert code == 0
    assert _tool_names(started.server) == FOUR_TOOLS


def test_parse_args_docs_index_flag_is_a_path_default_none() -> None:
    from weather_pricer_mcp.__main__ import parse_args

    assert parse_args([]).docs_index is None
    assert parse_args(["--docs-index", "idx"]).docs_index == Path("idx")


# --- start-up failures: exit 1 before the server runs ----------------------------------------


@pytest.mark.usefixtures("env")
def test_main_missing_docs_index_exits_1_naming_it_before_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    started = Started(monkeypatch)

    code = started.main(["--docs-index", str(tmp_path / "no-such-index")])

    _assert_failed_before_run(started, code, capsys.readouterr().err, "no-such-index")


@pytest.mark.usefixtures("env")
def test_main_docs_index_from_env_missing_exits_1_naming_it_before_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    monkeypatch.setenv("WEATHER_PRICER_DOCS_INDEX", str(tmp_path / "env-index-gone"))
    started = Started(monkeypatch)

    code = started.main([])

    _assert_failed_before_run(started, code, capsys.readouterr().err, "env-index-gone")


@pytest.mark.usefixtures("env")
def test_main_corrupt_manifest_exits_1_naming_the_manifest_before_run(
    index_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    broken = tmp_path / "broken-index"
    shutil.copytree(index_dir, broken)
    (broken / "manifest.json").write_text("{not json", encoding="utf-8")
    started = Started(monkeypatch)

    code = started.main(["--docs-index", str(broken)])

    _assert_failed_before_run(started, code, capsys.readouterr().err, "manifest")


@pytest.mark.usefixtures("env")
def test_main_index_of_another_embedding_model_exits_1_naming_both_before_run(
    index_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # WEATHER_PRICER_EMBED_MODEL unset: the default, nomic-embed-text, is configured.
    started = Started(monkeypatch)

    code = started.main(["--docs-index", str(index_dir)])

    _assert_failed_before_run(
        started, code, capsys.readouterr().err, DEFAULT_EMBED_MODEL, HASH_MODEL
    )
    assert started.ollama_requests == []
