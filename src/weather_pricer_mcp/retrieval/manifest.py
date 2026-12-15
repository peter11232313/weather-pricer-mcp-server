"""The index manifest: what an index was built from, so a run can name it (spec 005)."""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from weather_pricer_mcp.retrieval.passages import DocsIndexError

MANIFEST_FILE = "manifest.json"


class ManifestFile(BaseModel):
    """One indexed file and the sha256 of its bytes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    sha256: str


class Manifest(BaseModel):
    """What the index was built from. No timestamp: the same files give the same manifest.

    Attributes:
        pricer_commit: The pricer repository's commit, or ``"unknown"``.
        embedding_model: The Ollama embedding model's name.
        embedding_digest: Its digest, when known.
        chunking: The splitter and its settings.
        files: Every indexed file, sorted by source.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pricer_commit: str
    embedding_model: str
    embedding_digest: str | None
    chunking: dict[str, Any]
    files: list[ManifestFile]


def write_manifest(index_dir: Path, manifest: Manifest) -> None:
    """Writes ``manifest.json`` (sorted keys, LF line endings) into ``index_dir`` (created).

    Args:
        index_dir: The index directory.
        manifest: The manifest.
    """
    index_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    (index_dir / MANIFEST_FILE).write_text(text, encoding="utf-8", newline="\n")


def read_manifest(index_dir: Path) -> Manifest:
    """Reads and validates ``manifest.json``.

    Args:
        index_dir: The index directory.

    Returns:
        The manifest.

    Raises:
        DocsIndexError: The directory or manifest is missing, not JSON, or invalid (names the
            path, or the field).
    """
    path = index_dir / MANIFEST_FILE
    if not index_dir.is_dir():
        raise DocsIndexError(f"docs index not found: {index_dir} is not a directory")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise DocsIndexError(
            f"cannot read the docs index manifest {path}: {e.strerror or e}"
        ) from e
    except ValueError as e:
        raise DocsIndexError(f"the docs index manifest {path} is not valid JSON: {e}") from e
    try:
        return Manifest.model_validate(raw)
    except ValidationError as e:
        fields = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or '(manifest)'}: {err['msg']}"
            for err in e.errors()
        )
        raise DocsIndexError(f"invalid docs index manifest {path}: {fields}") from e
