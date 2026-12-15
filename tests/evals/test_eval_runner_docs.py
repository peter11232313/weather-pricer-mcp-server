"""Spec 005 "Runner" (plan step 11) without LlamaIndex: `run_all(..., docs=...)` serves
``search_docs`` to the model from the given `DocsSearch`, and ``evals run`` parses
``--docs-index`` and ``--embed-model``.

A `FakeDocs` stands in for the index and `ScriptedModelClient` for the model; no network. The new
API is used inside each test so that, before it exists, each test fails on its own.
"""

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from eval_support import (
    FixturePricer,
    ScriptedModelClient,
    make_case,
    text_response,
    tool_use_response,
)
from weather_pricer_mcp.evals.graders import grade_retrieval
from weather_pricer_mcp.evals.runner import run_all
from weather_pricer_mcp.evals.transcript import Outcome
from weather_pricer_mcp.retrieval.passages import Passage
from weather_pricer_mcp.server import DOCS_INSTRUCTIONS, INSTRUCTIONS

QUERY = "settlement station"
DECISION = "docs/decisions/0003-city-value-at-settlement-station.md"
PASSAGES: list[dict[str, str]] = [
    {
        "source": DECISION,
        "heading": "Context",
        "text": "Contracts settle on a named settlement station, Heathrow for London; near the "
        "coast the nearest grid cell mixes land and sea (0.25° grid).",
    },
    {
        "source": "README.md",
        "heading": "Seasons",
        "text": "A season is labelled by the year of its first accrual day: 1991/92 is 1991.",
    },
]


@dataclass
class FakeDocs:
    """A `DocsSearch` returning the first ``top_k`` of ``passages``; records each query."""

    passages: list[dict[str, str]] = field(default_factory=lambda: list(PASSAGES))
    queries: list[tuple[str, int]] = field(default_factory=list)

    async def search(self, query: str, top_k: int) -> list[Passage]:
        self.queries.append((query, top_k))
        return [Passage.model_validate(p) for p in self.passages[:top_k]]


@pytest.mark.anyio
async def test_run_all_with_docs_serves_search_docs_from_that_index() -> None:
    docs = FakeDocs()
    pricer = FixturePricer()
    client = ScriptedModelClient(
        [
            tool_use_response(("toolu_1", "search_docs", {"query": QUERY})),
            text_response("It settles at the station."),
        ]
    )
    case = make_case(
        id="doc-station",
        category="docs",
        question="Why the settlement station?",
        expect_tools=[{"name": "search_docs", "args": {"query": "any"}}],
        expect_sources=[DECISION],
    )

    (transcript,) = await run_all(
        [case], client, pricer, model_id="m", effort="e", repeats=1, docs=docs
    )

    assert "search_docs" in [t["name"] for t in client.requests[0].tools]
    assert client.requests[0].system == INSTRUCTIONS + DOCS_INSTRUCTIONS
    assert transcript.outcome == Outcome.ANSWERED
    (call,) = transcript.tool_calls
    assert call.is_error is False
    assert call.result_structured == {"passages": PASSAGES}  # verbatim, both passages (top_k 4)
    assert docs.queries == [(QUERY, 4)]
    assert grade_retrieval(case, transcript).passed
    assert pricer.price_requests == [] and pricer.backtest_requests == []


@pytest.mark.anyio
async def test_run_all_with_docs_each_repeat_searches_the_same_index() -> None:
    docs = FakeDocs()
    script = [
        tool_use_response(("toolu_1", "search_docs", {"query": QUERY, "top_k": 1})),
        text_response("Answer."),
    ]
    client = ScriptedModelClient(script * 2)
    case = make_case(id="doc-station", category="docs", question="Why?")

    transcripts = await run_all(
        [case], client, FixturePricer(), model_id="m", effort="e", repeats=2, docs=docs
    )

    assert [t.tool_calls[0].result_structured for t in transcripts] == [
        {"passages": PASSAGES[:1]}
    ] * 2
    assert docs.queries == [(QUERY, 1)] * 2


def test_parse_args_run_docs_index_and_embed_model() -> None:
    from weather_pricer_mcp.evals.__main__ import parse_args

    assert parse_args(["run"]).docs_index is None
    args = parse_args(["run", "--docs-index", "idx", "--embed-model", "nomic-embed-text"])
    assert args.docs_index == Path("idx")
    assert args.embed_model == "nomic-embed-text"
