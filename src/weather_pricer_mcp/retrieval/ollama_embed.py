"""The Ollama embedding model: the LlamaIndex embedder and its digest (spec 005).

`embedding_model_digest` is plain httpx; `make_embedder` imports the LlamaIndex Ollama embedder
inside the function, so this module imports without the ``[retrieval]`` extra.
"""

from typing import TYPE_CHECKING, Any

import httpx

from weather_pricer_mcp.retrieval.passages import DocsIndexError

if TYPE_CHECKING:
    from llama_index.core.base.embeddings.base import BaseEmbedding

DEFAULT_EMBED_MODEL = "nomic-embed-text"
"""Spec 005 decision 5."""

TAGS_TIMEOUT_S = 30.0

NOMIC_PREFIXES = {"query_instruction": "search_query:", "text_instruction": "search_document:"}
"""nomic-embed-text is trained with these task prefixes; without them its ranking is weaker."""


def _base_name(model: str) -> str:
    return model.removesuffix(":latest")


def make_embedder(url: str, model: str) -> "BaseEmbedding":
    """The Ollama embedder for ``model`` at ``url``. Creating it contacts nothing.

    Args:
        url: The Ollama server URL.
        model: The embedding model's name.

    Returns:
        A LlamaIndex embedder.

    Raises:
        ImportError: The ``[retrieval]`` extra is not installed.
    """
    from llama_index.embeddings.ollama import OllamaEmbedding

    kwargs: dict[str, Any] = (
        dict(NOMIC_PREFIXES) if _base_name(model) == DEFAULT_EMBED_MODEL else {}
    )
    embedder: BaseEmbedding = OllamaEmbedding(model_name=model, base_url=url, **kwargs)
    return embedder


def embedding_model_digest(
    url: str, model: str, transport: httpx.BaseTransport | None = None
) -> str:
    """The pulled model's digest, from Ollama's ``GET /api/tags``.

    Args:
        url: The Ollama server URL.
        model: The model's name; an untagged name matches its ``:latest`` tag.
        transport: For tests.

    Returns:
        The digest.

    Raises:
        DocsIndexError: Ollama is unreachable or answered with an error, or the model is not
            pulled (names ``ollama pull <model>``).
    """
    try:
        with httpx.Client(base_url=url, timeout=TAGS_TIMEOUT_S, transport=transport) as client:
            response = client.get("/api/tags")
    except httpx.HTTPError as e:
        raise DocsIndexError(f"cannot reach Ollama at {url}: {e}") from e
    if response.status_code != 200:
        try:
            detail = str(response.json().get("error", response.text))
        except ValueError:
            detail = response.text
        raise DocsIndexError(f"Ollama at {url} answered {response.status_code}: {detail}")
    wanted = _base_name(model)
    for entry in response.json().get("models", []):
        names = {_base_name(str(entry.get(key, ""))) for key in ("name", "model")}
        if wanted in names and entry.get("digest"):
            return str(entry["digest"])
    raise DocsIndexError(
        f"embedding model {model!r} is not pulled in Ollama at {url}; run: ollama pull {model}"
    )
