"""The LlamaIndex docs index: build it from the corpus, open it, search it (spec 005).

The only module that imports LlamaIndex (the ``[retrieval]`` extra). The embedder is always
passed explicitly, so the embedder in LlamaIndex's global ``Settings`` (OpenAI's by default) is
never resolved, and no LLM is used.
"""

import importlib.metadata
from pathlib import Path

from llama_index.core import Document, StorageContext, VectorStoreIndex, load_index_from_storage
from llama_index.core.base.base_retriever import BaseRetriever
from llama_index.core.base.embeddings.base import BaseEmbedding
from llama_index.core.node_parser import MarkdownNodeParser
from llama_index.core.schema import TextNode

from weather_pricer_mcp.retrieval.corpus import CorpusFile, collect_corpus, repo_commit
from weather_pricer_mcp.retrieval.manifest import (
    MANIFEST_FILE,
    Manifest,
    ManifestFile,
    read_manifest,
    write_manifest,
)
from weather_pricer_mcp.retrieval.passages import DocsIndexError, Passage

SOURCE_KEY = "source"
HEADING_KEY = "heading"


def chunking_settings() -> dict[str, str]:
    """How the corpus is split, as the manifest records it."""
    return {
        "parser": "MarkdownNodeParser",
        "llama_index_core": importlib.metadata.version("llama-index-core"),
        "passage": "one Markdown section; text is the body without its heading line",
        "embedded": "source and heading, then the text",
    }


def _split_heading(section: str) -> tuple[str, str]:
    """A section's heading (without ``#`` marks) and its body, from its first line."""
    first, _, body = section.partition("\n")
    if first.startswith("#"):
        return first.lstrip("#").strip(), body.strip()
    return "", section.strip()


def _passages(file: CorpusFile, parser: MarkdownNodeParser) -> list[TextNode]:
    """The file's sections as nodes with fixed ids (source and position), empty bodies left out.

    Text before a file's first heading gets the file's source as its heading.
    """
    sections = parser.get_nodes_from_documents([Document(text=file.text, id_=file.source)])
    nodes: list[TextNode] = []
    for section in sections:
        heading, body = _split_heading(section.get_content())
        if not body:
            continue
        nodes.append(
            TextNode(
                id_=f"{file.source}#{len(nodes)}",
                text=body,
                metadata={SOURCE_KEY: file.source, HEADING_KEY: heading or file.source},
            )
        )
    return nodes


def build_index(
    repo: Path,
    out: Path,
    *,
    embedder: BaseEmbedding,
    embed_model: str,
    embed_digest: str | None = None,
) -> Manifest:
    """Builds the index from the pricer repository's corpus and writes it, with its manifest.

    Args:
        repo: The pricer repository's root.
        out: The index directory (created; files in it are overwritten).
        embedder: The embedding model, as a LlamaIndex embedder.
        embed_model: Its name, for the manifest.
        embed_digest: Its digest (from Ollama's ``/api/tags``), for the manifest; None if unknown.

    Returns:
        The manifest written to ``out``.

    Raises:
        DocsIndexError: The repository or its README is missing, or embedding the passages
            failed (the embedder's message is kept); nothing is written then.
    """
    corpus = collect_corpus(repo)
    parser = MarkdownNodeParser(include_metadata=False, include_prev_next_rel=False)
    nodes = [node for file in corpus for node in _passages(file, parser)]
    try:
        index = VectorStoreIndex(nodes, embed_model=embedder)
    except Exception as e:  # the embedder's errors vary by backend; keep the message
        raise DocsIndexError(f"embedding the docs failed: {e}") from e
    # An old manifest must not outlive its store if this build fails half way.
    (out / MANIFEST_FILE).unlink(missing_ok=True)
    index.storage_context.persist(persist_dir=str(out))
    manifest = Manifest(
        pricer_commit=repo_commit(repo),
        embedding_model=embed_model,
        embedding_digest=embed_digest,
        chunking=chunking_settings(),
        files=[ManifestFile(source=f.source, sha256=f.sha256) for f in corpus],
    )
    write_manifest(out, manifest)
    return manifest


class LlamaDocsIndex:
    """A `DocsSearch` over a persisted LlamaIndex vector index."""

    def __init__(self, index: VectorStoreIndex, manifest: Manifest) -> None:
        """Wraps an opened index.

        Args:
            index: The vector index, with its embedder.
            manifest: The index's manifest.
        """
        self._index = index
        self.manifest = manifest

    def _retriever(self, top_k: int) -> BaseRetriever:
        return self._index.as_retriever(similarity_top_k=top_k)

    async def search(self, query: str, top_k: int) -> list[Passage]:
        """Returns at most ``top_k`` passages, best match first, as stored.

        Args:
            query: What to look for.
            top_k: The most passages to return.

        Returns:
            The passages.

        Raises:
            DocsIndexError: The query could not be embedded or searched.
        """
        try:
            hits = await self._retriever(top_k).aretrieve(query)
        except Exception as e:  # the embedder's errors vary by backend; keep the message
            raise DocsIndexError(f"docs search failed: {e}") from e
        return [
            Passage(
                source=str(hit.node.metadata[SOURCE_KEY]),
                heading=str(hit.node.metadata[HEADING_KEY]),
                text=hit.node.get_content(),
            )
            for hit in hits[:top_k]
        ]


def open_docs_index(
    index_dir: Path, *, embedder: BaseEmbedding, expected_model: str
) -> LlamaDocsIndex:
    """Opens a built index; checks the manifest before reading the store.

    Args:
        index_dir: The index directory.
        embedder: The embedder for queries; it must be the model the index was built with.
        expected_model: That model's name.

    Returns:
        The index, ready to search.

    Raises:
        DocsIndexError: The directory, the manifest or the store is missing or unreadable, or the
            index was built with another embedding model.
    """
    manifest = read_manifest(index_dir)
    if manifest.embedding_model != expected_model:
        raise DocsIndexError(
            f"the docs index {index_dir} was built with embedding model "
            f"{manifest.embedding_model!r}, but {expected_model!r} is configured; rebuild the "
            "index or configure the same model"
        )
    try:
        storage = StorageContext.from_defaults(persist_dir=str(index_dir))
        index = load_index_from_storage(storage, embed_model=embedder)
    except Exception as e:  # LlamaIndex raises various errors for a bad store
        raise DocsIndexError(
            f"cannot read the docs index store in {index_dir} (beside {MANIFEST_FILE}): {e}"
        ) from e
    if not isinstance(index, VectorStoreIndex):
        raise DocsIndexError(f"the docs index store in {index_dir} is not a vector index")
    return LlamaDocsIndex(index, manifest)
