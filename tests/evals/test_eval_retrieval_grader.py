"""Spec 005 AC "Retrieval grader": `grade_retrieval`, its place in `grade_all`, the grader version.

The new API is imported inside each test so that, before it exists, each test fails on its own.
"""

import json
from typing import Any

import pytest

from eval_support import make_case, make_transcript, tool_call
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.graders import GraderResult
from weather_pricer_mcp.evals.transcript import ToolCall

DECISION = "docs/decisions/0003-city-value-at-settlement-station.md"
README = "README.md"
BURN_SPEC = "docs/specs/003-burn-analysis.md"
QUESTION = "Why is the London temperature interpolated to Heathrow?"


def _passage(source: str) -> dict[str, str]:
    return {"source": source, "heading": "Context", "text": f"A passage from {source}."}


def _result(*sources: str) -> dict[str, Any]:
    return {"passages": [_passage(s) for s in sources]}


def _search(*sources: str, call_id: str = "toolu_1", is_error: bool = False) -> ToolCall:
    return tool_call(
        "search_docs",
        {"query": "settlement station"},
        structured=_result(*sources),
        is_error=is_error,
        call_id=call_id,
    )


def _docs_case(sources: list[str]) -> Case:
    return make_case(
        id="doc-settlement-station",
        category="docs",
        question=QUESTION,
        expect_tools=[{"name": "search_docs", "args": {"query": "any"}}],
        expect_sources=sources,
    )


def _grade(calls: list[ToolCall], sources: list[str] | None = None) -> GraderResult:
    from weather_pricer_mcp.evals.graders import grade_retrieval

    case = _docs_case([DECISION] if sources is None else sources)
    result = grade_retrieval(case, make_transcript(QUESTION, "An answer.", calls))
    assert result.name == "retrieval"
    return result


# --- AC: pass and fail --------------------------------------------------------------------------


def test_grade_retrieval_search_returned_an_expected_source_passes() -> None:
    result = _grade([_search(README, DECISION)])

    assert result.passed, result.reasons
    assert result.reasons == []


def test_grade_retrieval_any_one_of_several_expected_sources_passes() -> None:
    result = _grade([_search(README)], sources=[README, BURN_SPEC])

    assert result.passed, result.reasons


def test_grade_retrieval_expected_source_in_a_later_call_passes() -> None:
    calls = [_search(README, call_id="toolu_1"), _search(DECISION, call_id="toolu_2")]

    result = _grade(calls)

    assert result.passed, result.reasons


def test_grade_retrieval_result_only_as_json_text_passes() -> None:
    call = tool_call(
        "search_docs", {"query": "settlement station"}, text=json.dumps(_result(DECISION))
    )
    assert call.result_structured is None

    result = _grade([call])

    assert result.passed, result.reasons


def test_grade_retrieval_only_other_sources_fails_naming_expected_and_returned() -> None:
    result = _grade([_search(README, BURN_SPEC)])

    assert not result.passed
    reasons = " ".join(result.reasons)
    assert DECISION in reasons
    assert README in reasons
    assert BURN_SPEC in reasons


def test_grade_retrieval_no_search_docs_call_fails_naming_expected_sources() -> None:
    calls = [tool_call("describe_methods", text="# Methods")]

    result = _grade(calls)

    assert not result.passed
    reasons = " ".join(result.reasons)
    assert "no search_docs call" in reasons
    assert DECISION in reasons


def test_grade_retrieval_failed_search_docs_call_does_not_count() -> None:
    call = tool_call(
        "search_docs",
        {"query": "settlement station"},
        text=f"embedding failed for {DECISION}",
        is_error=True,
    )

    result = _grade([call])

    assert not result.passed
    assert DECISION in " ".join(result.reasons)


@pytest.mark.parametrize(
    "returned",
    [
        "decisions/0003-city-value-at-settlement-station.md",
        "./docs/decisions/0003-city-value-at-settlement-station.md",
        "docs/decisions/0003-city-value.md",
        "docs/decisions/0003-city-value-at-settlement-station.md.bak",
        "weather-pricer-mcp-server:methods.md",
    ],
    ids=["no-docs-dir", "dot-slash", "prefix-only", "suffix", "methods"],
)
def test_grade_retrieval_source_must_match_the_path_exactly(returned: str) -> None:
    result = _grade([_search(returned)])

    assert not result.passed


# --- grade_all and the grader version -----------------------------------------------------------


@pytest.mark.parametrize(
    ("sources", "names"),
    [
        ([DECISION], ["trajectory", "traceability", "mentions", "retrieval"]),
        ([], ["trajectory", "traceability", "mentions"]),
    ],
    ids=["with-expect-sources", "without-expect-sources"],
)
def test_grade_all_runs_the_retrieval_grader_only_with_expect_sources(
    sources: list[str], names: list[str]
) -> None:
    from weather_pricer_mcp.evals.graders import grade_all

    case = _docs_case(sources)

    results = grade_all(case, make_transcript(QUESTION, "An answer.", [_search(DECISION)]))

    assert [r.name for r in results] == names


def test_grader_version_is_3_for_spec_007() -> None:
    from weather_pricer_mcp.evals.graders import GRADER_VERSION

    assert GRADER_VERSION == "3"
