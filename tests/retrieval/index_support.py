"""Helpers for the spec 005 command tests (plan steps 9 to 11): the fixture docs index, built with
`HashEmbedding` and stamped with a known pricer commit and embedding digest, and a recording fake
for ``make_embedder`` and ``embedding_model_digest``. Needs the [retrieval] extra; import it only
after ``pytest.importorskip("llama_index.core")``.
"""

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from retrieval.retrieval_support import DOCS_REPO, HASH_MODEL, HashEmbedding

FIXTURE_COMMIT = "c0ffee5e7d1f2a3b4c5d6e7f8091a2b3c4d5e6f7"
"""Written into the fixture index's manifest, so a report naming it came from the manifest."""

FIXTURE_DIGEST = "feedfacefeedfacefeedfacefeedfacefeedfacefeedfacefeedfacefeedface"
"""The digest the fake ``embedding_model_digest`` returns and the fixture index records."""


def build_fixture_index(root: Path) -> Path:
    """Builds the fixture docs repo's index in ``root``/docs-index (offline) and returns it.

    The manifest is rewritten with `FIXTURE_COMMIT` and `FIXTURE_DIGEST` (the copied repo is
    outside git, so its own commit is "unknown").
    """
    from weather_pricer_mcp.retrieval.index import build_index
    from weather_pricer_mcp.retrieval.manifest import write_manifest

    repo = root / "repo"
    shutil.copytree(DOCS_REPO, repo)
    out = root / "docs-index"
    manifest = build_index(repo, out, embedder=HashEmbedding(), embed_model=HASH_MODEL)
    stamped = manifest.model_copy(
        update={"pricer_commit": FIXTURE_COMMIT, "embedding_digest": FIXTURE_DIGEST}
    )
    write_manifest(out, stamped)
    return out


@dataclass
class FakeOllamaEmbed:
    """Stands in for ``make_embedder`` and ``embedding_model_digest``; records their arguments.

    ``make_embedder`` returns a `HashEmbedding` (offline); ``embedding_model_digest`` returns
    `FIXTURE_DIGEST`, or raises ``digest_error``.
    """

    digest_error: Exception | None = None
    embedder_calls: list[tuple[str, str]] = field(default_factory=list)
    digest_calls: list[tuple[str, str]] = field(default_factory=list)

    def make_embedder(self, url: str, model: str) -> HashEmbedding:
        self.embedder_calls.append((url, model))
        return HashEmbedding()

    def embedding_model_digest(self, url: str, model: str, transport: object = None) -> str:
        self.digest_calls.append((url, model))
        if self.digest_error is not None:
            raise self.digest_error
        return FIXTURE_DIGEST
