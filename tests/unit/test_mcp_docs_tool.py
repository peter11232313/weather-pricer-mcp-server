"""Spec 005 "Search" and "Tool only with an index" through an in-memory MCP session (plan step 6).

A `FakeDocs` stands in for the index (the `DocsSearch` protocol), so no LlamaIndex and no
embedding model are needed. The new API is imported inside each test (and inside `FakeDocs`) so
that, before it exists, each test fails on its own.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest
from mcp.client import Client
from mcp.types import CallToolResult, TextContent
from support import FakePricer, fake_from_fixtures

from weather_pricer_mcp.server import INSTRUCTIONS, build_server

if TYPE_CHECKING:
    from weather_pricer_mcp.retrieval.passages import Passage

FOUR_TOOLS = {"list_cities", "price_contract", "run_backtest", "describe_methods"}
QUERY = "settlement station"

# Passages with numbers, units and non-ASCII text: the tool must pass them through unchanged.
PASSAGES: list[dict[str, str]] = [
    {
        "source": "docs/decisions/0003-city-value-at-settlement-station.md",
        "heading": "Context",
        "text": "ERA5 is on a 0.25° grid (~28 km N–S, ~17 km E–W at 52° N). Contracts settle "
        "on a named settlement station.",
    },
    {
        "source": "README.md",
        "heading": "Seasons",
        "text": "A season is labelled by the year of its first accrual day: 1991/92 is 1991.",
    },
    {
        "source": "weather-pricer-mcp-server:methods.md",
        "heading": "The five methods",
        "text": "Burn: the average payoff over past seasons, e.g. £460.55.\n\n- detrended",
    },
    {
        "source": "docs/specs/003-burn-analysis.md",
        "heading": "Rounding",
        "text": "Daily HDD is rounded before it is summed.",
    },
    {"source": "README.md", "heading": "Install", "text": "Run `./gradlew build`."},
]


@dataclass
class FakeDocs:
    """A `DocsSearch` returning the first ``top_k`` of ``passages`` (best first) or raising."""

    passages: list[dict[str, str]] = field(default_factory=lambda: list(PASSAGES))
    error: Exception | None = None
    queries: list[tuple[str, int]] = field(default_factory=list)

    async def search(self, query: str, top_k: int) -> list["Passage"]:
        from weather_pricer_mcp.retrieval.passages import Passage

        self.queries.append((query, top_k))
        if self.error is not None:
            raise self.error
        return [Passage.model_validate(p) for p in self.passages[:top_k]]


def _text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


async def _call(
    args: dict[str, Any], docs: FakeDocs | None = None, pricer: FakePricer | None = None
) -> CallToolResult:
    server = build_server(pricer or fake_from_fixtures(), docs=docs or FakeDocs())
    async with Client(server) as client:
        return await client.call_tool("search_docs", args)


# --- tool listing ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_server_without_docs_lists_exactly_the_four_tools() -> None:
    async with Client(build_server(fake_from_fixtures(), docs=None)) as client:
        names = [t.name for t in (await client.list_tools()).tools]

    assert sorted(names) == sorted(FOUR_TOOLS)


@pytest.mark.anyio
async def test_server_with_docs_lists_five_tools_including_search_docs() -> None:
    async with Client(build_server(fake_from_fixtures(), docs=FakeDocs())) as client:
        names = [t.name for t in (await client.list_tools()).tools]

    assert sorted(names) == sorted(FOUR_TOOLS | {"search_docs"})


@pytest.mark.anyio
async def test_search_docs_schema_has_query_required_and_top_k_optional() -> None:
    async with Client(build_server(fake_from_fixtures(), docs=FakeDocs())) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}

    tool = tools["search_docs"]
    assert tool.description and tool.description.strip()
    schema = tool.input_schema
    assert set(schema.get("properties", {})) == {"query", "top_k"}
    assert set(schema.get("required", [])) == {"query"}
    assert schema["properties"]["top_k"].get("default") == 4


@pytest.mark.anyio
async def test_server_instructions_mention_search_docs_only_with_docs() -> None:
    async with Client(build_server(fake_from_fixtures(), docs=None)) as client:
        without = client.instructions
    async with Client(build_server(fake_from_fixtures(), docs=FakeDocs())) as client:
        with_docs = client.instructions

    assert without == INSTRUCTIONS
    assert with_docs is not None
    assert with_docs.startswith(INSTRUCTIONS)
    assert "search_docs" in with_docs[len(INSTRUCTIONS) :]


# --- search results -------------------------------------------------------------------------


@pytest.mark.anyio
async def test_search_docs_returns_the_passages_verbatim_best_first() -> None:
    docs = FakeDocs()

    result = await _call({"query": QUERY, "top_k": 3}, docs)

    assert not result.is_error, _text(result)
    assert result.structured_content == {"passages": PASSAGES[:3]}
    assert docs.queries == [(QUERY, 3)]


@pytest.mark.anyio
async def test_search_docs_default_top_k_is_4() -> None:
    docs = FakeDocs()

    result = await _call({"query": QUERY}, docs)

    assert not result.is_error, _text(result)
    assert docs.queries == [(QUERY, 4)]
    assert result.structured_content == {"passages": PASSAGES[:4]}


@pytest.mark.anyio
@pytest.mark.parametrize("top_k", [1, 8])
async def test_search_docs_top_k_at_the_bounds_is_accepted(top_k: int) -> None:
    docs = FakeDocs()

    result = await _call({"query": QUERY, "top_k": top_k}, docs)

    assert not result.is_error, _text(result)
    assert docs.queries == [(QUERY, top_k)]


@pytest.mark.anyio
async def test_search_docs_no_passages_returns_an_empty_list() -> None:
    result = await _call({"query": QUERY}, FakeDocs(passages=[]))

    assert not result.is_error, _text(result)
    assert result.structured_content == {"passages": []}


@pytest.mark.anyio
@pytest.mark.parametrize("top_k", [0, 9, -1])
async def test_search_docs_top_k_outside_1_to_8_is_tool_error_naming_it(top_k: int) -> None:
    docs = FakeDocs()

    result = await _call({"query": QUERY, "top_k": top_k}, docs)

    assert result.is_error
    assert "top_k" in _text(result)
    assert docs.queries == []


@pytest.mark.anyio
async def test_search_docs_unknown_argument_is_tool_error_naming_it() -> None:
    docs = FakeDocs()

    result = await _call({"query": QUERY, "notAnArgument": 3}, docs)

    assert result.is_error
    assert "notAnArgument" in _text(result)
    assert docs.queries == []


@pytest.mark.anyio
async def test_search_docs_missing_query_is_tool_error_naming_it() -> None:
    docs = FakeDocs()

    result = await _call({"top_k": 3}, docs)

    assert result.is_error
    assert "query" in _text(result)
    assert docs.queries == []


@pytest.mark.anyio
async def test_search_docs_never_calls_the_pricer() -> None:
    pricer = fake_from_fixtures()

    result = await _call({"query": QUERY}, pricer=pricer)

    assert not result.is_error, _text(result)
    assert pricer.call_count == 0


@pytest.mark.anyio
async def test_search_docs_index_error_is_tool_error_keeping_its_message() -> None:
    from weather_pricer_mcp.retrieval.passages import DocsIndexError

    message = "embedding model nomic-embed-text not reachable at http://127.0.0.1:11434"
    docs = FakeDocs(error=DocsIndexError(message))

    result = await _call({"query": QUERY}, docs)

    assert result.is_error
    assert message in _text(result)


# --- the tool class directly -----------------------------------------------------------------


@pytest.mark.anyio
async def test_docs_tools_search_docs_returns_a_search_result_of_the_passages() -> None:
    from weather_pricer_mcp.retrieval.passages import SearchResult
    from weather_pricer_mcp.tools import DocsTools

    docs = FakeDocs()

    result = await DocsTools(docs).search_docs(QUERY, 2)

    assert result == SearchResult.model_validate({"passages": PASSAGES[:2]})
    assert docs.queries == [(QUERY, 2)]


@pytest.mark.anyio
async def test_search_docs_text_content_carries_currency_signs_unescaped() -> None:
    # Traceability reads £ figures from the text content: an escaped £ would make £460.55 a
    # plain (traceable) number.
    result = await _call({"query": QUERY, "top_k": 3})

    assert "£460.55" in _text(result)
