"""Spec 005 plan step 8: the embedding model's digest from Ollama's ``/api/tags`` (for the
manifest), and `ollama_url` moved to `weather_pricer_mcp.ollama_url` (still importable from the
evals CLI).

`embedding_model_digest(url, model, transport=None) -> str` is plain httpx: no LlamaIndex, so these
tests run without the ``[retrieval]`` extra. Ollama is an `httpx.MockTransport`; no network. The
new API is imported inside each test so that, before it exists, each test fails on its own.
"""

import re
import subprocess
import sys
from typing import Any

import httpx
import pytest

OLLAMA_URL = "http://ollama.test:11434"
EMBED_MODEL = "nomic-embed-text"
EMBED_DIGEST = "0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f"

TAGS: dict[str, Any] = {
    "models": [
        {
            "name": "qwen3.5:4b",
            "model": "qwen3.5:4b",
            "digest": "d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04",
        },
        {
            "name": "nomic-embed-text:latest",
            "model": "nomic-embed-text:latest",
            "digest": EMBED_DIGEST,
            "details": {"family": "nomic-bert", "parameter_size": "137M"},
        },
    ]
}


class TagsOllama:
    """``GET /api/tags`` answered with ``status`` and ``body``, or a refused connection."""

    def __init__(self, body: Any = None, *, status: int = 200, unreachable: bool = False) -> None:
        self.body = TAGS if body is None else body
        self.status = status
        self.unreachable = unreachable
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.unreachable:
            raise httpx.ConnectError("connection refused", request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(self.status, json=self.body)
        return httpx.Response(404, json={"error": f"no route {request.url.path}"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def _digest(fake: TagsOllama, model: str = EMBED_MODEL) -> str:
    from weather_pricer_mcp.retrieval.ollama_embed import embedding_model_digest

    return embedding_model_digest(OLLAMA_URL, model, transport=fake.transport)


# --- embedding_model_digest -----------------------------------------------------------------


@pytest.mark.parametrize("model", [EMBED_MODEL, f"{EMBED_MODEL}:latest"])
def test_embedding_model_digest_pulled_model_returns_its_tags_digest(model: str) -> None:
    fake = TagsOllama()

    digest = _digest(fake, model)

    assert digest == EMBED_DIGEST
    assert [(r.method, str(r.url)) for r in fake.requests] == [("GET", f"{OLLAMA_URL}/api/tags")]


def test_embedding_model_digest_model_not_pulled_raises_naming_ollama_pull() -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    fake = TagsOllama({"models": [TAGS["models"][0]]})

    with pytest.raises(DocsIndexError, match=re.escape(f"ollama pull {EMBED_MODEL}")):
        _digest(fake)


def test_embedding_model_digest_ollama_unreachable_raises_naming_the_url() -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    with pytest.raises(DocsIndexError, match=re.escape("ollama.test:11434")):
        _digest(TagsOllama(unreachable=True))


def test_embedding_model_digest_ollama_error_status_raises_keeping_its_message() -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    fake = TagsOllama({"error": "tags store is locked"}, status=500)

    with pytest.raises(DocsIndexError) as info:
        _digest(fake)

    assert "500" in str(info.value)
    assert "tags store is locked" in str(info.value)


def test_embedding_model_digest_module_imports_without_llama_index() -> None:
    code = (
        "import sys\n"
        "sys.modules['llama_index'] = None\n"
        "import weather_pricer_mcp.retrieval.ollama_embed\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )

    assert done.returncode == 0, done.stderr


# --- ollama_url, moved out of the evals CLI --------------------------------------------------


def test_ollama_url_module_holds_the_function_and_its_constants() -> None:
    from weather_pricer_mcp.ollama_url import DEFAULT_OLLAMA_URL, OLLAMA_DEFAULT_PORT, ollama_url

    assert DEFAULT_OLLAMA_URL == "http://localhost:11434"
    assert OLLAMA_DEFAULT_PORT == 11434
    assert ollama_url(None, {}) == DEFAULT_OLLAMA_URL
    assert ollama_url(None, {"OLLAMA_HOST": "0.0.0.0"}) == "http://127.0.0.1:11434"
    assert ollama_url("http://ollama.test:11434/", {"OLLAMA_HOST": "x"}) == OLLAMA_URL


def test_ollama_url_evals_cli_reexports_the_same_function() -> None:
    import weather_pricer_mcp.evals.__main__ as evals_cli
    from weather_pricer_mcp.ollama_url import ollama_url

    assert evals_cli.ollama_url is ollama_url


def test_ollama_url_module_does_not_import_the_evals_package() -> None:
    # The server and the retrieval CLI read the Ollama URL without loading the evals.
    code = (
        "import sys\n"
        "import weather_pricer_mcp.ollama_url\n"
        "print('weather_pricer_mcp.evals' in sys.modules)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"
