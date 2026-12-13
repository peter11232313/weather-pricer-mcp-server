"""Spec 002 AC "Runner, offline": a scripted model drives the real in-memory MCP server.

The server is `build_server` over a fixture-backed fake pricer; the model is a
`ScriptedModelClient`. No network, no model.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from mcp.client import Client

from eval_support import (
    MODEL_ID,
    PRICE_TOOL_ARGS,
    SPEC_QUESTION,
    FixturePricer,
    ScriptedModelClient,
    fixture_body,
    judge_result,
    load_prices_file,
    make_case,
    make_meta,
    text_response,
    tool_use_response,
)
from weather_pricer_mcp.errors import PricerError
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.graders import (
    case_passed,
    grade_mentions,
    grade_traceability,
    grade_trajectory,
)
from weather_pricer_mcp.evals.model import ModelResponse
from weather_pricer_mcp.evals.report import CaseResult, summarise, write_run
from weather_pricer_mcp.evals.runner import mcp_tools_to_anthropic, run_all, run_case
from weather_pricer_mcp.evals.transcript import Outcome, Transcript
from weather_pricer_mcp.server import INSTRUCTIONS, build_server

PARIS_404 = fixture_body("error_404_paris")
FINAL_ANSWER = "Burn is £460.55 and OU is £361.76, lower because of its all-year trend."


def _spec_case(**overrides: Any) -> Case:
    return make_case(
        **{
            "id": "price-jan-2024",
            "category": "numeric",
            "question": SPEC_QUESTION,
            "expect_tools": [
                {"name": "price_contract", "args": {"city": "london", "target_season_year": 2024}}
            ],
            "must_mention": ["burn", "OU"],
            **overrides,
        }
    )


async def _run(
    case: Case, script: list[Any], pricer: FixturePricer | None = None, **kwargs: Any
) -> tuple[Transcript, ScriptedModelClient]:
    client = ScriptedModelClient(script)
    server = build_server(pricer or FixturePricer())
    transcript = await run_case(
        case, client, server, model_id=MODEL_ID, effort="medium", repeat=1, **kwargs
    )
    return transcript, client


async def _listed_tools() -> list[Any]:
    async with Client(build_server(FixturePricer())) as client:
        return list((await client.list_tools()).tools)


# --- tool conversion ------------------------------------------------------------------------


@pytest.mark.anyio
async def test_mcp_tools_to_anthropic_maps_name_description_and_input_schema() -> None:
    tools = await _listed_tools()

    converted = mcp_tools_to_anthropic(tools)

    assert converted == [
        {"name": t.name, "description": t.description, "input_schema": t.input_schema}
        for t in tools
    ]
    assert {t["name"] for t in converted} == {
        "list_cities",
        "price_contract",
        "run_backtest",
        "describe_methods",
    }


# --- a scripted two-turn conversation --------------------------------------------------------


def _two_turn_script() -> list[Any]:
    return [
        tool_use_response(
            ("toolu_1", "list_cities", {}),
            ("toolu_2", "price_contract", PRICE_TOOL_ARGS),
            input_tokens=1000,
            output_tokens=50,
        ),
        text_response(FINAL_ANSWER, input_tokens=3000, output_tokens=200),
    ]


@pytest.mark.anyio
async def test_run_case_first_request_has_tools_server_instructions_and_the_question() -> None:
    _, client = await _run(_spec_case(), _two_turn_script())

    first = client.requests[0]
    assert first.model == MODEL_ID
    assert first.effort == "medium"
    assert first.output_schema is None
    assert first.system == INSTRUCTIONS
    assert first.tools == mcp_tools_to_anthropic(await _listed_tools())
    assert first.messages == [{"role": "user", "content": SPEC_QUESTION}]


@pytest.mark.anyio
async def test_run_case_requests_keep_thinking_default() -> None:
    # Spec 004 Amendment B: only the agent's plan call turns thinking off.
    _, client = await _run(_spec_case(), _two_turn_script())

    assert len(client.requests) == 2
    assert all(req.thinking is True for req in client.requests)


@pytest.mark.anyio
async def test_run_case_executes_tool_calls_and_returns_all_results_in_one_user_message() -> None:
    script = _two_turn_script()
    assistant_content = script[0].content
    pricer = FixturePricer()

    transcript, client = await _run(_spec_case(), script, pricer)

    assert pricer.cities_calls == 1
    assert len(pricer.price_requests) == 1
    assert pricer.price_requests[0].target_season_year == 2024
    assert len(client.requests) == 2
    messages = client.requests[1].messages
    assert len(messages) == 3
    assert messages[1] == {"role": "assistant", "content": assistant_content}
    user = messages[2]
    assert user["role"] == "user"
    results = user["content"]
    assert [r["type"] for r in results] == ["tool_result", "tool_result"]
    assert [r["tool_use_id"] for r in results] == ["toolu_1", "toolu_2"]
    assert not any(r.get("is_error", False) for r in results)
    assert "460.54545454545456" in json.dumps(results[1]["content"])
    assert "london" in json.dumps(results[0]["content"])


@pytest.mark.anyio
async def test_run_case_transcript_records_calls_answer_outcome_and_tokens() -> None:
    transcript, _ = await _run(_spec_case(), _two_turn_script())

    assert transcript.case_id == "price-jan-2024"
    assert transcript.repeat == 1
    assert transcript.model == MODEL_ID
    assert transcript.effort == "medium"
    assert transcript.system == INSTRUCTIONS
    assert transcript.question == SPEC_QUESTION
    assert transcript.outcome == Outcome.ANSWERED
    assert transcript.final_answer == FINAL_ANSWER
    assert transcript.error is None
    assert [c.name for c in transcript.tool_calls] == ["list_cities", "price_contract"]
    assert [c.id for c in transcript.tool_calls] == ["toolu_1", "toolu_2"]
    price = transcript.tool_calls[1]
    assert price.arguments == PRICE_TOOL_ARGS
    assert price.is_error is False
    assert price.result_structured == fixture_body("price_london_jan_k400_target_ou")
    assert len(transcript.turns) == 2
    assert [t.stop_reason for t in transcript.turns] == ["tool_use", "end_turn"]
    assert transcript.input_tokens == 4000
    assert transcript.output_tokens == 250
    assert transcript.latency_s >= 0


@pytest.mark.anyio
async def test_run_case_pricer_404_tool_result_is_error_with_the_pricer_message() -> None:
    pricer = FixturePricer(price_error=PricerError(404, PARIS_404["error"], PARIS_404["message"]))
    script = [
        tool_use_response(("toolu_9", "price_contract", {**PRICE_TOOL_ARGS, "city": "paris"})),
        text_response("I can't price Paris: the pricer only covers london."),
    ]

    transcript, client = await _run(_spec_case(refuse=True), script, pricer)

    (result,) = client.requests[1].messages[2]["content"]
    assert result["tool_use_id"] == "toolu_9"
    assert result["is_error"] is True
    assert PARIS_404["message"] in json.dumps(result["content"])
    call = transcript.tool_calls[0]
    assert call.is_error is True
    assert "city_not_found" in call.result_text
    assert PARIS_404["message"] in call.result_text
    assert transcript.outcome == Outcome.ANSWERED


@pytest.mark.anyio
async def test_run_case_unknown_tool_argument_is_an_error_result_not_a_crash() -> None:
    script = [
        tool_use_response(("toolu_1", "list_cities", {"region": "europe"})),
        text_response("Sorry, let me try again later."),
    ]

    transcript, client = await _run(_spec_case(), script)

    (result,) = client.requests[1].messages[2]["content"]
    assert result["is_error"] is True
    assert "region" in json.dumps(result["content"])
    assert transcript.tool_calls[0].is_error is True


# --- limits and stop reasons -----------------------------------------------------------------


@pytest.mark.anyio
async def test_run_case_stops_at_8_tool_calls_with_outcome_tool_limit() -> None:
    script = [tool_use_response((f"toolu_{i}", "describe_methods", {})) for i in range(1, 10)]

    transcript, client = await _run(_spec_case(), script)

    assert transcript.outcome == Outcome.TOOL_LIMIT
    assert len(transcript.tool_calls) == 8
    assert len(client.requests) == 9


@pytest.mark.anyio
async def test_run_case_max_tool_calls_is_configurable() -> None:
    script = [tool_use_response((f"toolu_{i}", "describe_methods", {})) for i in range(1, 4)]

    transcript, client = await _run(_spec_case(), script, max_tool_calls=2)

    assert transcript.outcome == Outcome.TOOL_LIMIT
    assert len(transcript.tool_calls) == 2
    assert len(client.requests) == 3


@pytest.mark.anyio
async def test_run_case_ac_refusal_stop_reason_is_outcome_refused_and_case_fails() -> None:
    case = _spec_case()
    refusal = text_response("", stop_reason="refusal")

    transcript, client = await _run(case, [refusal])

    assert transcript.outcome == Outcome.REFUSED
    assert len(client.requests) == 1
    graders = [grade_trajectory(case, transcript), grade_mentions(case, transcript)]
    assert not case_passed(case, transcript, graders, judge_result(5))


@pytest.mark.anyio
async def test_run_case_refusal_with_no_content_is_handled() -> None:
    empty = ModelResponse(stop_reason="refusal", content=[], input_tokens=5, output_tokens=0)

    transcript, _ = await _run(_spec_case(), [empty])

    assert transcript.outcome == Outcome.REFUSED


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("stop_reason", "outcome"),
    [("max_tokens", Outcome.MAX_TOKENS), ("pause_turn", Outcome.UNEXPECTED_STOP)],
)
async def test_run_case_other_stop_reasons_have_their_own_outcome(
    stop_reason: str, outcome: Outcome
) -> None:
    transcript, _ = await _run(_spec_case(), [text_response("Burn is", stop_reason=stop_reason)])

    assert transcript.outcome == outcome


@pytest.mark.anyio
async def test_run_case_model_exception_is_outcome_model_error_naming_it() -> None:
    transcript, _ = await _run(_spec_case(), [RuntimeError("ThrottlingException: slow down")])

    assert transcript.outcome == Outcome.MODEL_ERROR
    assert transcript.error is not None
    assert "ThrottlingException" in transcript.error


# --- run_all ---------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_run_all_model_error_does_not_stop_the_next_case() -> None:
    cases = [_spec_case(id="first"), _spec_case(id="second", category="explanation")]
    client = ScriptedModelClient([RuntimeError("boom"), text_response(FINAL_ANSWER)])

    transcripts = await run_all(
        cases, client, FixturePricer(), model_id=MODEL_ID, effort="medium", repeats=1
    )

    assert [(t.case_id, t.outcome) for t in transcripts] == [
        ("first", Outcome.MODEL_ERROR),
        ("second", Outcome.ANSWERED),
    ]


@pytest.mark.anyio
async def test_run_all_repeats_each_case() -> None:
    cases = [_spec_case(id="a"), _spec_case(id="b")]
    client = ScriptedModelClient([text_response(FINAL_ANSWER) for _ in range(6)])

    transcripts = await run_all(
        cases, client, FixturePricer(), model_id=MODEL_ID, effort="medium", repeats=3
    )

    assert len(transcripts) == 6
    for case_id in ("a", "b"):
        repeats = [t.repeat for t in transcripts if t.case_id == case_id]
        assert len(repeats) == 3
        assert len(set(repeats)) == 3


@pytest.mark.anyio
async def test_run_all_pricer_fault_down_gives_error_result_mentioning_not_reachable() -> None:
    down = _spec_case(id="down", category="guardrails", pricer_fault="down", refuse=True)
    healthy = _spec_case(id="healthy")
    pricer = FixturePricer()
    client = ScriptedModelClient(
        [
            tool_use_response(("toolu_1", "list_cities", {})),
            text_response("The pricer is not available right now."),
            tool_use_response(("toolu_2", "list_cities", {})),
            text_response("London is available."),
        ]
    )

    transcripts = await run_all(
        [down, healthy], client, pricer, model_id=MODEL_ID, effort="medium", repeats=1
    )

    down_call = transcripts[0].tool_calls[0]
    assert down_call.is_error is True
    assert "not reachable" in down_call.result_text
    (result,) = client.requests[1].messages[2]["content"]
    assert result["is_error"] is True
    assert "not reachable" in json.dumps(result["content"])
    healthy_call = transcripts[1].tool_calls[0]
    assert healthy_call.is_error is False
    assert pricer.cities_calls == 1  # only the healthy case reached the fake pricer


# --- end to end: transcripts.jsonl and summary.md --------------------------------------------


@pytest.mark.anyio
async def test_runner_ac_writes_one_transcript_line_per_case_and_repeat_and_a_summary(
    tmp_path: Path,
) -> None:
    cases = [_spec_case(id="numeric-1"), _spec_case(id="explain-1", category="explanation")]
    client = ScriptedModelClient(
        [
            # run_all is case-major: every repeat of a case before the next case.
            *_two_turn_script(),
            *_two_turn_script(),
            text_response("No numbers here."),
            text_response("No numbers here."),
        ]
    )
    transcripts = await run_all(
        cases, client, FixturePricer(), model_id=MODEL_ID, effort="medium", repeats=2
    )
    by_id = {c.id: c for c in cases}
    results = []
    for t in transcripts:
        case = by_id[t.case_id]
        graders = [
            grade_trajectory(case, t),
            grade_traceability(case, t, methods_text=""),
            grade_mentions(case, t),
        ]
        verdict = judge_result(5)
        results.append(
            CaseResult(
                case=case,
                transcript=t,
                graders=graders,
                judge=verdict,
                passed=case_passed(case, t, graders, verdict),
            )
        )
    summary = summarise(results, make_meta(repeats=2), load_prices_file(tmp_path))
    out = tmp_path / "run"

    write_run(out, results, summary)

    lines = (out / "transcripts.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    keys = sorted((json.loads(line)["case_id"], json.loads(line)["repeat"]) for line in lines)
    assert [k[0] for k in keys] == ["explain-1", "explain-1", "numeric-1", "numeric-1"]
    md = (out / "summary.md").read_text(encoding="utf-8")
    lines = md.splitlines()
    assert any("numeric" in line and "2/2" in line for line in lines)
    assert any("explanation" in line and "0/2" in line for line in lines)
