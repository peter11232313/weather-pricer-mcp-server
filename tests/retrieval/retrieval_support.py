"""Shared helpers for the spec 005 retrieval tests: a deterministic fake embedder and the fixture
docs repo. Needs the [retrieval] extra (LlamaIndex); import it only after
``pytest.importorskip("llama_index.core")``.
"""

import hashlib
import math
import re
from pathlib import Path

from llama_index.core.embeddings import BaseEmbedding

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
DOCS_REPO = FIXTURES_DIR / "docs_repo"

HASH_MODEL = "hash-bow-test"
"""The fake embedder's model name, as the manifest records it."""

DIMENSIONS = 512

DECISION = "docs/decisions/0003-city-value-at-settlement-station.md"
README = "README.md"
BURN_SPEC = "docs/specs/003-burn-analysis.md"
METHODS = "weather-pricer-mcp-server:methods.md"
CORPUS_SOURCES = {README, DECISION, BURN_SPEC}
EXCLUDED_SOURCES = {"docs/DEVELOPMENT-LOG.md", "docs/specs/_template.md"}

# The "## Context" section of the fixture decision, without its heading line (plan D2).
CONTEXT_HEADING = "Context"
CONTEXT_BODY = (
    "Contracts settle on a named settlement station, Heathrow for London. The nearest grid cell "
    "is\nnot the settlement station: near the coast its value mixes land and sea."
)


def hash_vector(text: str) -> list[float]:
    """A bag-of-words vector: each lower-cased word adds 1 to a dimension chosen by its sha256.

    One extra constant dimension keeps an empty text from being the zero vector. Normalised to
    length 1, so cosine similarity ranks texts by shared words.
    """
    vector = [0.0] * (DIMENSIONS + 1)
    for word in re.findall(r"\w+", text.casefold()):
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        vector[int.from_bytes(digest[:4], "big") % DIMENSIONS] += 1.0
    vector[DIMENSIONS] = 0.1
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector]


class HashEmbedding(BaseEmbedding):
    """A deterministic, offline LlamaIndex embedder (`hash_vector`); no model, no network."""

    model_name: str = HASH_MODEL

    @classmethod
    def class_name(cls) -> str:
        return "HashEmbedding"

    def _get_query_embedding(self, query: str) -> list[float]:
        return hash_vector(query)

    async def _aget_query_embedding(self, query: str) -> list[float]:
        return hash_vector(query)

    def _get_text_embedding(self, text: str) -> list[float]:
        return hash_vector(text)
