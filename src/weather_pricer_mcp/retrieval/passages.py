"""The ``search_docs`` result models, the search protocol and the index error (spec 005)."""

from typing import Protocol

from pydantic import BaseModel, ConfigDict

from weather_pricer_mcp.errors import PricerMcpError


class DocsIndexError(PricerMcpError):
    """The docs index is missing, unreadable, or was built with another embedding model."""


class Passage(BaseModel):
    """One passage, verbatim from the indexed document.

    Attributes:
        source: The file path, relative to its repository; ``methods.md`` is
            ``weather-pricer-mcp-server:methods.md``.
        heading: The heading of the section the passage is from, without ``#`` marks.
        text: The section's text, exactly as stored in the index.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    heading: str
    text: str


class SearchResult(BaseModel):
    """What ``search_docs`` returns: passages, best match first, with no scores."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    passages: list[Passage]


class DocsSearch(Protocol):
    """Finds the passages that best match a query."""

    async def search(self, query: str, top_k: int) -> list[Passage]:
        """Returns at most ``top_k`` passages, best match first.

        Args:
            query: What to look for, in words.
            top_k: The most passages to return.

        Returns:
            The passages.

        Raises:
            DocsIndexError: The search could not run (e.g. the embedding model is unreachable).
        """
        ...
