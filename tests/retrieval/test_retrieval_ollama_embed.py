"""Spec 005 plan step 8: `make_embedder(url, model)` gives the Ollama embedder as a LlamaIndex
`BaseEmbedding`, and creating it contacts nothing (the package's ``no_network`` guard is active).

The new API is imported inside each test so that, before it exists, each test fails on its own.
"""

import pytest

pytest.importorskip("llama_index.core")

from llama_index.core.embeddings import BaseEmbedding  # noqa: E402

OLLAMA_URL = "http://ollama.test:11434"


@pytest.mark.parametrize("model", ["nomic-embed-text", "mxbai-embed-large:latest"])
def test_make_embedder_returns_a_base_embedding_for_that_model_and_url(model: str) -> None:
    from weather_pricer_mcp.retrieval.ollama_embed import make_embedder

    embedder = make_embedder(OLLAMA_URL, model)

    assert isinstance(embedder, BaseEmbedding)
    assert embedder.model_name == model
    assert getattr(embedder, "base_url", None) == OLLAMA_URL
