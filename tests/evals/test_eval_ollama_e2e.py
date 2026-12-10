"""Spec 003 AC "End to end with a fake Ollama" and decision 10 (errors during a run).

The runner, graders and report are the spec 002 ones; only the model client is new: an
`OllamaModelClient` over `httpx.MockTransport` (`FakeOllama`), with `FixturePricer` behind the
real in-memory MCP server. No network.
"""

from pathlib import Path
from typing import Any

import httpx
import pytest

from eval_support import (
    JUDGE_ID,
    PRICE_TOOL_ARGS,
    SPEC_QUESTION,
    FixturePricer,
    load_prices_file,
    make_case,
    make_meta,
)
from ollama_support import (
    DIGEST,
    MODEL,
    OLLAMA_URL,
    VERSION,
    FakeOllama,
    Reply,
    chat_reply,
    tool_call_reply,
)
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.model import ModelRequest, ModelResponse
from weather_pricer_mcp.evals.report import CaseResult, summarise, write_run
from weather_pricer_mcp.evals.runner import run_all
from weather_pricer_mcp.evals.transcript import Outcome, Transcript

ANSWER = "The burn expected payoff is £460.55."
EFFORT = "n/a (ollama)"


class NeverCalledJudge:
    """A `ModelClient` that fails the test if anything asks it for a judgement."""

    async def create(self, req: ModelRequest) -> ModelResponse:
        raise AssertionError(f"the judge must not be called with --no-judge (asked {req.model})")


def _price_case(case_id: str = "price-jan-2024") -> Case:
    return make_case(
        id=case_id,
        question=SPEC_QUESTION,
        expect_tools=[
            {"name": "price_contract", "args": {"city": "london", "target_season_year": 2024}}
        ],
        must_mention=["burn"],
    )


async def _run(
    cases: list[Case], chat: list[Reply], pricer: FixturePricer
) -> tuple[list[Transcript], list[CaseResult], FakeOllama]:
    from weather_pricer_mcp.evals.__main__ import grade_and_judge
    from weather_pricer_mcp.evals.ollama import OllamaModelClient

    fake = FakeOllama(chat=chat)
    client = OllamaModelClient(
        OLLAMA_URL, seed=42, num_ctx=32768, timeout_s=1800.0, transport=fake.transport
    )
    transcripts = await run_all(cases, client, pricer, model_id=MODEL, effort=EFFORT, repeats=1)
    results = await grade_and_judge(
        transcripts, cases, NeverCalledJudge(), "", JUDGE_ID, no_judge=True
    )
    return transcripts, results, fake


def _ollama_meta() -> Any:
    return make_meta(
        model_id=MODEL,
        model_effort=EFFORT,
        provider="ollama",
        judged=False,
        ollama_version=VERSION,
        model_digest=DIGEST,
        options={"num_ctx": 32768, "temperature": 0, "seed": 42},
    )


@pytest.mark.anyio
async def test_ollama_e2e_one_tool_call_then_answer_passes_deterministic_only() -> None:
    pricer = FixturePricer()
    chat: list[Reply] = [
        (200, tool_call_reply("price_contract", PRICE_TOOL_ARGS)),
        (200, chat_reply(ANSWER)),
    ]

    (transcript,), (result,), fake = await _run([_price_case()], chat, pricer)

    assert transcript.outcome == Outcome.ANSWERED
    assert transcript.final_answer == ANSWER
    (call,) = transcript.tool_calls
    assert call.name == "price_contract"
    assert call.id == "ollama-1-0"
    assert call.arguments == PRICE_TOOL_ARGS
    assert call.is_error is False
    assert len(pricer.price_requests) == 1  # the real tool ran against the fixture pricer
    assert "460.54545454545456" in call.result_text  # the pricer's value, unrounded
    tool_messages = [m for m in fake.chat_bodies[1]["messages"] if m["role"] == "tool"]
    assert tool_messages == [
        {"role": "tool", "tool_name": "price_contract", "content": call.result_text}
    ]
    graders = {g.name: g for g in result.graders}
    assert graders["traceability"].passed, graders["traceability"].reasons
    assert all(g.passed for g in result.graders)
    assert result.judge.skipped
    assert result.passed is True


@pytest.mark.parametrize(
    ("error", "named"),
    [(httpx.ConnectError, "ollama.test:11434"), (httpx.ReadTimeout, "--request-timeout")],
)
@pytest.mark.anyio
async def test_ollama_e2e_error_partway_is_model_error_and_the_run_writes_summary(
    error: type[httpx.TransportError], named: str, tmp_path: Path
) -> None:
    chat: list[Reply] = [
        (200, tool_call_reply("price_contract", PRICE_TOOL_ARGS)),
        error,  # turn 2 of the first case fails
        (200, chat_reply("London is the only city.")),  # the next case still runs
    ]
    cases = [_price_case("first"), make_case(id="second")]

    transcripts, results, _ = await _run(cases, chat, FixturePricer())

    assert transcripts[0].outcome == Outcome.MODEL_ERROR
    assert transcripts[0].error is not None
    assert transcripts[0].error.startswith("EvalModelError")
    assert named in transcripts[0].error
    assert len(transcripts[0].tool_calls) == 1  # the work before the error is kept
    assert transcripts[1].outcome == Outcome.ANSWERED
    assert [r.passed for r in results] == [False, True]
    out = tmp_path / "run"
    summary = summarise(results, _ollama_meta(), load_prices_file(tmp_path))
    write_run(out, results, summary)
    md = (out / "summary.md").read_text(encoding="utf-8")
    assert "model_error" in md
    assert named in md


@pytest.mark.anyio
async def test_ollama_e2e_context_length_400_partway_is_model_error_with_ollamas_text(
    tmp_path: Path,
) -> None:
    from ollama_support import ollama_body

    chat: list[Reply] = [
        (200, tool_call_reply("price_contract", PRICE_TOOL_ARGS)),
        (400, ollama_body("error_context_length")),
    ]

    (transcript,), results, _ = await _run([_price_case()], chat, FixturePricer())

    assert transcript.outcome == Outcome.MODEL_ERROR
    assert transcript.error is not None
    assert transcript.error.startswith("EvalModelError")
    assert "the prompt is longer than the context length" in transcript.error
    out = tmp_path / "run"
    write_run(out, results, summarise(results, _ollama_meta(), load_prices_file(tmp_path)))
    assert "the prompt is longer than the context length" in (out / "summary.md").read_text(
        encoding="utf-8"
    )
