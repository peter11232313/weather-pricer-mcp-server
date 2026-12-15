"""Spec 005 "Runner" (plan step 11): ``evals run --docs-index <dir> [--embed-model M]`` offline end
to end, under ``--system plain`` and ``--system agent``, with the fake Ollama chat model scripted
to call ``search_docs`` and then answer, the fixture pricer and the fixture index.

Seams as in the spec 003/004 CLI tests: every httpx client gets the `Router`'s MockTransport
(Ollama's /api/* to `FakeOllama`, GET /cities to the fixture). ``make_embedder`` is replaced in
`weather_pricer_mcp.evals.__main__` (where the evals CLI binds it) by a `HashEmbedding` factory.
The new API is imported inside each test so that, before it exists, each test fails on its own.
"""

import json
import shutil
from pathlib import Path
from typing import Any

import anyio
import pytest

pytest.importorskip("llama_index.core")

from ollama_support import (  # noqa: E402
    MODEL,
    OLLAMA_URL,
    PRICER_URL,
    FakeOllama,
    chat_reply,
    tool_call_reply,
)
from retrieval.index_support import (  # noqa: E402
    FIXTURE_COMMIT,
    FIXTURE_DIGEST,
    FakeOllamaEmbed,
    build_fixture_index,
)
from retrieval.retrieval_support import DECISION, HASH_MODEL, HashEmbedding  # noqa: E402
from test_eval_ollama_cli import AWS_VARS, Router, _route_httpx  # noqa: E402

QUERY = "settlement station nearest grid cell"
ANSWER = (
    "The four cells around Heathrow are interpolated to the station, because the nearest cell "
    "near the coast mixes land and sea."
)
DOCS_CASE: dict[str, Any] = {
    "id": "doc-settlement-station",
    "category": "docs",
    "question": "Why is the London value interpolated to the settlement station?",
    "expect_tools": [{"name": "search_docs", "args": {"query": "any"}}],
    "expect_sources": [DECISION],
    "must_mention": [["interpolat*"], ["sea", "coast*"]],
    "rubric": "Explains the settlement station from the decision record.",
}
# Spec 004: an out-of-scope plan has no terms, so the guard checks nothing.
NO_TERMS_PLAN: dict[str, Any] = {
    "in_scope": False,
    "city": None,
    "contract_type": None,
    "months": None,
    "strike_hdd_deg_c": None,
    "tick_gbp_per_deg_c": None,
    "first_season_year": None,
    "last_season_year": None,
    "target_season_year": None,
    "needs_ou": False,
    "needs_backtest": False,
}
DOCS_INDEX_ROW = (
    f"| Docs index | pricer commit `{FIXTURE_COMMIT}`, embedding model `{HASH_MODEL}`, "
    f"digest `{FIXTURE_DIGEST}` |"
)


@pytest.fixture(scope="module")
def index_dir(tmp_path_factory: pytest.TempPathFactory, no_network: None) -> Path:
    """The fixture index, built once."""
    return build_fixture_index(tmp_path_factory.mktemp("runner"))


@pytest.fixture
def local_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """No AWS, no OLLAMA_HOST, no docs settings from the environment; the fake pricer's URL."""
    for name in (*AWS_VARS, "AWS_REGION", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name in ("OLLAMA_HOST", "WEATHER_PRICER_DOCS_INDEX", "WEATHER_PRICER_EMBED_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PRICER_URL", PRICER_URL)


def _chat(system: str) -> list[Any]:
    script: list[Any] = [
        (200, tool_call_reply("search_docs", {"query": QUERY})),
        (200, chat_reply(ANSWER)),
    ]
    if system == "agent":
        script.insert(0, (200, chat_reply(json.dumps(NO_TERMS_PLAN))))
    return script


def _argv(tmp_path: Path, system: str, index_dir: Path, *extra: str) -> list[str]:
    cases = tmp_path / "docs-cases.jsonl"
    cases.write_text(json.dumps(DOCS_CASE) + "\n", encoding="utf-8")
    prices = tmp_path / "prices.toml"
    prices.write_text('[source]\nurl = "u"\nretrieved = "r"\n', encoding="utf-8")
    argv = ["run", "--provider", "ollama", "--no-judge", "--system", system]
    argv += ["--model", MODEL, "--ollama-url", OLLAMA_URL, "--cases", str(cases)]
    argv += ["--prices", str(prices), "--out", str(tmp_path / "out")]
    return argv + ["--docs-index", str(index_dir), *extra]


def _patched_main(monkeypatch: pytest.MonkeyPatch, fake: FakeOllamaEmbed) -> Any:
    import weather_pricer_mcp.evals.__main__ as cli

    monkeypatch.setattr(cli, "make_embedder", fake.make_embedder)
    return cli.main


def _stored_passages(index_dir: Path, query: str) -> list[dict[str, str]]:
    """What the index itself returns for ``query`` with the default top_k (4)."""
    from weather_pricer_mcp.retrieval.index import open_docs_index

    docs = open_docs_index(index_dir, embedder=HashEmbedding(), expected_model=HASH_MODEL)

    async def search() -> list[dict[str, str]]:
        return [p.model_dump() for p in await docs.search(query, 4)]

    return anyio.run(search)


def _record(out: Path) -> dict[str, Any]:
    (line,) = (out / "transcripts.jsonl").read_text(encoding="utf-8").splitlines()
    record: dict[str, Any] = json.loads(line)
    return record


@pytest.mark.parametrize("system", ["plain", "agent"])
@pytest.mark.usefixtures("local_env")
def test_cli_run_docs_index_offline_calls_search_docs_and_passes_retrieval(
    system: str, index_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if system == "agent":
        pytest.importorskip("langgraph")
    fake = FakeOllamaEmbed()
    main = _patched_main(monkeypatch, fake)
    router = Router(FakeOllama(chat=_chat(system)), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_argv(tmp_path, system, index_dir, "--embed-model", HASH_MODEL))

    assert code == 0
    record = _record(tmp_path / "out")
    (call,) = record["tool_calls"]
    assert call["name"] == "search_docs"
    assert call["is_error"] is False
    assert call["result_structured"] == {"passages": _stored_passages(index_dir, QUERY)}
    assert record["result"]["graders"]["retrieval"] == "pass"
    assert record["result"]["passed"] is True
    act = router.ollama.chat_bodies[-2]  # the turn that called search_docs
    assert "search_docs" in [t["function"]["name"] for t in act["tools"]]
    assert fake.embedder_calls == [(OLLAMA_URL, HASH_MODEL)]


@pytest.mark.parametrize("system", ["plain", "agent"])
@pytest.mark.usefixtures("local_env")
def test_cli_run_docs_index_summary_names_the_manifests_commit_and_model(
    system: str, index_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if system == "agent":
        pytest.importorskip("langgraph")
    main = _patched_main(monkeypatch, FakeOllamaEmbed())
    _route_httpx(monkeypatch, Router(FakeOllama(chat=_chat(system)), pricer_up=True))

    code = main(_argv(tmp_path, system, index_dir, "--embed-model", HASH_MODEL))

    assert code == 0
    lines = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8").splitlines()
    assert DOCS_INDEX_ROW in lines


@pytest.mark.usefixtures("local_env")
def test_cli_run_embed_model_from_env_when_no_flag(
    index_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WEATHER_PRICER_EMBED_MODEL", HASH_MODEL)
    fake = FakeOllamaEmbed()
    main = _patched_main(monkeypatch, fake)
    _route_httpx(monkeypatch, Router(FakeOllama(chat=_chat("plain")), pricer_up=True))

    code = main(_argv(tmp_path, "plain", index_dir))

    assert code == 0
    assert fake.embedder_calls == [(OLLAMA_URL, HASH_MODEL)]


@pytest.mark.usefixtures("local_env")
def test_cli_run_docs_index_of_another_model_exits_1_before_any_ollama_request(
    index_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = _patched_main(monkeypatch, FakeOllamaEmbed())
    router = Router(FakeOllama(chat=_chat("plain")), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_argv(tmp_path, "plain", index_dir, "--embed-model", "nomic-embed-text"))

    assert code == 1
    err = capsys.readouterr().err
    assert "nomic-embed-text" in err
    assert HASH_MODEL in err
    assert "Traceback" not in err
    assert router.ollama.requests == []  # the index is checked before the model preflight
    assert not (tmp_path / "out" / "summary.md").exists()


@pytest.mark.usefixtures("local_env")
def test_cli_run_missing_docs_index_exits_1_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    main = _patched_main(monkeypatch, FakeOllamaEmbed())
    router = Router(FakeOllama(chat=_chat("plain")), pricer_up=True)
    _route_httpx(monkeypatch, router)
    missing = tmp_path / "no-such-index"

    code = main(_argv(tmp_path, "plain", missing, "--embed-model", HASH_MODEL))

    assert code == 1
    err = capsys.readouterr().err
    assert "no-such-index" in err
    assert "Traceback" not in err
    assert router.ollama.requests == []


@pytest.mark.usefixtures("local_env")
def test_cli_run_corrupt_docs_index_manifest_exits_1_naming_the_manifest(
    index_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    broken = tmp_path / "broken-index"
    shutil.copytree(index_dir, broken)
    (broken / "manifest.json").write_text("[]", encoding="utf-8")
    main = _patched_main(monkeypatch, FakeOllamaEmbed())
    _route_httpx(monkeypatch, Router(FakeOllama(chat=_chat("plain")), pricer_up=True))

    code = main(_argv(tmp_path, "plain", broken, "--embed-model", HASH_MODEL))

    assert code == 1
    err = capsys.readouterr().err
    assert "manifest" in err
    assert "Traceback" not in err
