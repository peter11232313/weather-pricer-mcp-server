"""Spec 005 "No `[retrieval]` needed elsewhere" (plan step 12): with `llama_index` unimportable,
the server, both entry points, the retrieval modules other than `index`, and the graders import;
a plain local run without ``--docs-index`` completes; ``--docs-index`` and the ``retrieval``
commands exit 1 naming the ``[retrieval]`` extra, without a traceback.

Each check runs in a fresh interpreter with ``sys.modules["llama_index"] = None`` (as
test_eval_no_langgraph does for langgraph). Every httpx client in the child is routed to an
in-process fake Ollama and pricer: no network.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from eval_support import FIXTURES_DIR, REPO_ROOT
from ollama_support import MODEL, OLLAMA_URL, PRICER_URL
from weather_pricer_mcp.retrieval.manifest import Manifest, write_manifest

AWS_VARS = ("AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY", "AWS_SESSION_TOKEN")
BLOCK_LLAMA_INDEX = 'sys.modules["llama_index"] = None'

NO_LLAMA_INDEX_MODULES = [
    "weather_pricer_mcp.server",
    "weather_pricer_mcp.__main__",
    "weather_pricer_mcp.evals.__main__",
    "weather_pricer_mcp.evals.graders",
    "weather_pricer_mcp.evals.runner",
    "weather_pricer_mcp.retrieval",
    "weather_pricer_mcp.retrieval.__main__",
    "weather_pricer_mcp.retrieval.manifest",
    "weather_pricer_mcp.retrieval.passages",
    "weather_pricer_mcp.retrieval.corpus",
    "weather_pricer_mcp.retrieval.ollama_embed",
    "weather_pricer_mcp.ollama_url",
]

# The child for the evals run, as test_eval_no_langgraph's: llama_index blocked, Ollama and
# GET /cities answered from the recorded fixtures, every chat turn answered "London only.".
_NO_LLAMA_INDEX_EVALS = """
import json, sys
from pathlib import Path

sys.modules["llama_index"] = None  # as if the [retrieval] extra were not installed
import httpx

fixtures = Path(sys.argv[1])


def body(name):
    return json.loads((fixtures / f"{name}.json").read_text(encoding="utf-8"))["body"]


def handler(request):
    routes = {
        "/api/version": "ollama/version",
        "/api/tags": "ollama/tags",
        "/api/show": "ollama/show",
        "/cities": "cities",
    }
    if request.url.path in routes:
        return httpx.Response(200, json=body(routes[request.url.path]))
    if request.url.path == "/api/chat":
        reply = body("ollama/chat_response_turn2")
        reply["message"] = {"role": "assistant", "content": "London only."}
        return httpx.Response(200, json=reply)
    raise httpx.ConnectError("connection refused", request=request)


transport = httpx.MockTransport(handler)
for cls in (httpx.Client, httpx.AsyncClient):
    def init(self, *args, _original=cls.__init__, **kwargs):
        if kwargs.get("transport") is None:
            kwargs["transport"] = transport
        _original(self, *args, **kwargs)
    cls.__init__ = init

from weather_pricer_mcp.evals.__main__ import main

sys.exit(main(sys.argv[2:]))
"""

# The child for the server and the retrieval CLI: llama_index blocked, every httpx request
# refused (Ollama and the pricer alike), then `<module>.main(argv)`.
_NO_LLAMA_INDEX_MAIN = """
import importlib, sys

sys.modules["llama_index"] = None  # as if the [retrieval] extra were not installed
import httpx


def handler(request):
    raise httpx.ConnectError("connection refused", request=request)


transport = httpx.MockTransport(handler)
for cls in (httpx.Client, httpx.AsyncClient):
    def init(self, *args, _original=cls.__init__, **kwargs):
        if kwargs.get("transport") is None:
            kwargs["transport"] = transport
        _original(self, *args, **kwargs)
    cls.__init__ = init

main = importlib.import_module(sys.argv[1]).main
sys.exit(main(sys.argv[2:]))
"""


def _env() -> dict[str, str]:
    drop = ("OLLAMA_HOST", "WEATHER_PRICER_DOCS_INDEX", "WEATHER_PRICER_EMBED_MODEL", *AWS_VARS)
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env["PRICER_URL"] = PRICER_URL
    return env


def _manifest_only_index(tmp_path: Path) -> Path:
    """An index directory with a valid manifest (no store: it cannot be built without the extra)."""
    index = tmp_path / "docs-index"
    write_manifest(
        index,
        Manifest(
            pricer_commit="unknown",
            embedding_model="nomic-embed-text",
            embedding_digest=None,
            chunking={},
            files=[],
        ),
    )
    return index


def _main_without_llama_index(module: str, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", _NO_LLAMA_INDEX_MAIN, module, *argv],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=REPO_ROOT,
        env=_env(),
        stdin=subprocess.DEVNULL,
    )


def _evals_run_without_llama_index(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    cases = tmp_path / "cases.jsonl"
    cases.write_text(
        json.dumps(
            {
                "id": "c1",
                "category": "numeric",
                "question": "What is the London January HDD call worth?",
                "rubric": "Quotes each price as returned, with units.",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    prices = tmp_path / "prices.toml"
    prices.write_text('[source]\nurl = "u"\nretrieved = "r"\n', encoding="utf-8")
    argv = ["run", "--provider", "ollama", "--no-judge", "--ollama-url", OLLAMA_URL]
    argv += ["--model", MODEL, "--cases", str(cases), "--prices", str(prices)]
    argv += ["--out", str(tmp_path / "out"), *extra]
    return subprocess.run(
        [sys.executable, "-c", _NO_LLAMA_INDEX_EVALS, str(FIXTURES_DIR), *argv],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=REPO_ROOT,
        env=_env(),
    )


def _assert_names_the_extra(done: subprocess.CompletedProcess[str]) -> None:
    assert done.returncode == 1, done.stderr
    assert "[retrieval]" in done.stderr
    assert "Traceback" not in done.stderr


@pytest.mark.parametrize("module", NO_LLAMA_INDEX_MODULES)
def test_module_imports_without_llama_index(module: str) -> None:
    code = f"import importlib, sys\n{BLOCK_LLAMA_INDEX}\nimportlib.import_module({module!r})\n"
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("system", ["plain", "agent"])
def test_cli_run_without_docs_index_without_llama_index_completes(
    system: str, tmp_path: Path
) -> None:
    if system == "agent":
        pytest.importorskip("langgraph")
    done = _evals_run_without_llama_index(tmp_path, "--system", system)

    assert done.returncode == 0, done.stderr
    md = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "| Docs index |" not in md
    if system == "plain":
        assert "1/1" in md
    else:
        # The fake chat answers the plan turn with prose, so the agent case fails; the run
        # itself completes and is reported.
        assert "| System | agent (plan + guard) |" in md.splitlines()


def test_cli_run_docs_index_without_llama_index_exits_1_naming_the_extra(
    tmp_path: Path,
) -> None:
    index = _manifest_only_index(tmp_path)

    done = _evals_run_without_llama_index(tmp_path, "--docs-index", str(index))

    _assert_names_the_extra(done)
    assert not (tmp_path / "out" / "summary.md").exists()


def test_server_docs_index_without_llama_index_exits_1_naming_the_extra(tmp_path: Path) -> None:
    index = _manifest_only_index(tmp_path)

    done = _main_without_llama_index("weather_pricer_mcp.__main__", "--docs-index", str(index))

    _assert_names_the_extra(done)


def test_retrieval_build_without_llama_index_exits_1_naming_the_extra(tmp_path: Path) -> None:
    out = tmp_path / "docs-index"

    done = _main_without_llama_index(
        "weather_pricer_mcp.retrieval.__main__",
        "build",
        "--pricer-repo",
        str(FIXTURES_DIR / "docs_repo"),
        "--out",
        str(out),
    )

    _assert_names_the_extra(done)
    assert not (out / "manifest.json").exists()


def test_retrieval_check_without_llama_index_exits_1_naming_the_extra(tmp_path: Path) -> None:
    index = _manifest_only_index(tmp_path)

    done = _main_without_llama_index(
        "weather_pricer_mcp.retrieval.__main__",
        "check",
        "--index",
        str(index),
        "--cases",
        str(REPO_ROOT / "evals" / "docs-cases.jsonl"),
    )

    _assert_names_the_extra(done)
