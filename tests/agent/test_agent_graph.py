"""Spec 004 graph: its shape, the plan turn, the guard end to end, limits and errors, and that
agent transcripts grade like plain ones.

A `ScriptedModelClient` drives the real in-memory MCP server over the fixture pricer; the guard
runs between them. No network, no model. The new API is imported inside each test so that, before
it exists, each test fails on its own.
"""

import json
from typing import Any

import pytest
from mcp.client import Client

from agent.agent_support import (
    EXAMPLE_PLAN,
    JAN_MAR_ARGS,
    JAN_MAR_DIFFERENCE,
    JAN_ONLY_ARGS,
    plan_response,
    result_text,
    tool_result_for,
)
from eval_support import (
    MODEL_ID,
    PRICE_TOOL_ARGS,
    SPEC_QUESTION,
    FixturePricer,
    ScriptedModelClient,
    make_case,
    text_response,
    tool_use_response,
)
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.graders import grade_all, grade_trajectory
from weather_pricer_mcp.evals.runner import mcp_tools_to_anthropic, run_case
from weather_pricer_mcp.evals.transcript import Outcome, Transcript
from weather_pricer_mcp.server import INSTRUCTIONS, build_server
from weather_pricer_mcp.tools import read_methods_text

pytest.importorskip("langgraph")

FINAL_ANSWER = "Burn is £460.55 and OU is £361.76, lower because of its all-year trend."


def _spec_case(**overrides: Any) -> Case:
    """The spec 002 example case (as in test_eval_runner)."""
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


async def _run_agent(
    script: list[Any], pricer: FixturePricer | None = None, case: Case | None = None, **kwargs: Any
) -> tuple[Transcript, ScriptedModelClient]:
    from weather_pricer_mcp.agent.graph import run_agent_case

    client = ScriptedModelClient(script)
    transcript = await run_agent_case(
        case or _spec_case(),
        client,
        build_server(pricer or FixturePricer()),
        model_id=MODEL_ID,
        effort="medium",
        repeat=1,
        **kwargs,
    )
    return transcript, client


def _price_script(arguments: dict[str, Any]) -> list[Any]:
    return [
        plan_response(),
        tool_use_response(("toolu_1", "price_contract", arguments)),
        text_response(FINAL_ANSWER),
    ]


# --- T3: graph shape ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_build_graph_has_plan_act_guard_starts_at_plan_and_ends_from_act_and_plan() -> None:
    from weather_pricer_mcp.agent.graph import build_graph

    async with Client(build_server(FixturePricer())) as mcp:
        graph = build_graph(ScriptedModelClient([]), mcp, model_id=MODEL_ID, effort="medium")
        drawn = graph.get_graph()

    edges = {(e.source, e.target) for e in drawn.edges}
    assert set(drawn.nodes) == {"__start__", "plan", "act", "guard", "__end__"}
    assert ("__start__", "plan") in edges
    assert ("plan", "act") in edges
    assert ("act", "__end__") in edges
    assert ("plan", "__end__") in edges
    assert ("act", "guard") in edges
    assert ("guard", "act") in edges


# --- T1/T5: the plan turn ----------------------------------------------------------------------


@pytest.mark.anyio
async def test_run_agent_case_plan_turn_is_first_with_no_tools_and_the_plan_schema() -> None:
    from weather_pricer_mcp.agent.plan import PLAN_SCHEMA

    transcript, client = await _run_agent(_price_script(JAN_ONLY_ARGS))

    plan_request = client.requests[0]
    assert plan_request.tools == []
    assert plan_request.output_schema == PLAN_SCHEMA
    assert SPEC_QUESTION in json.dumps(plan_request.messages, ensure_ascii=False)
    assert transcript.turns[0].content == plan_response().content
    assert len(transcript.turns) == 3


@pytest.mark.anyio
async def test_run_agent_case_act_requests_have_the_server_tools_and_the_plan_in_system() -> None:
    async with Client(build_server(FixturePricer())) as mcp:
        tools = mcp_tools_to_anthropic((await mcp.list_tools()).tools)

    _, client = await _run_agent(_price_script(JAN_ONLY_ARGS))

    act = client.requests[1]
    assert act.tools == tools
    assert act.output_schema is None
    assert act.effort == "medium"
    assert INSTRUCTIONS in act.system
    assert "strike_hdd_deg_c" in act.system  # the plan's terms
    assert SPEC_QUESTION in json.dumps(act.messages, ensure_ascii=False)


@pytest.mark.anyio
async def test_run_agent_case_plan_request_has_thinking_off_act_requests_default() -> None:
    # Spec 004 Amendment B: only the plan call turns thinking off.
    _, client = await _run_agent(_price_script(JAN_ONLY_ARGS))

    plan, *act = client.requests
    assert plan.thinking is False
    assert len(act) == 2
    assert all(req.thinking is True for req in act)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "plan_turn",
    [
        text_response("I will price a London January call."),
        text_response('{"in_scope": true, "city": "london"'),
        plan_response({**EXAMPLE_PLAN, "months": ["01", "03"]}),
        plan_response({**EXAMPLE_PLAN, "currency": "GBP"}),
        plan_response({k: v for k, v in EXAMPLE_PLAN.items() if k != "city"}),
        RuntimeError("ThrottlingException: slow down"),
    ],
    ids=["prose", "bad-json", "months-gap", "unknown-field", "missing-field", "exception"],
)
async def test_run_agent_case_failed_plan_ends_model_error_naming_the_plan_without_tools(
    plan_turn: Any,
) -> None:
    pricer = FixturePricer()

    transcript, client = await _run_agent([plan_turn], pricer)

    assert transcript.outcome == Outcome.MODEL_ERROR
    assert transcript.error is not None
    assert "plan" in transcript.error.lower()
    assert transcript.tool_calls == []
    assert len(client.requests) == 1  # the graph ended from plan; act never asked the model
    assert pricer.price_requests == []
    assert pricer.cities_calls == 0


# --- T4: the guard, end to end -----------------------------------------------------------------


@pytest.mark.anyio
async def test_run_agent_case_guard_rejects_jan_mar_call_without_calling_the_pricer() -> None:
    pricer = FixturePricer()

    transcript, _ = await _run_agent(_price_script(JAN_MAR_ARGS), pricer)

    assert pricer.price_requests == []
    assert transcript.outcome == Outcome.ANSWERED
    (call,) = transcript.tool_calls
    assert call.name == "price_contract"
    assert call.arguments == JAN_MAR_ARGS
    assert call.is_error is True
    assert call.guard_rejected is True


@pytest.mark.anyio
async def test_run_agent_case_guard_rejection_is_recorded_with_the_rejection_text() -> None:
    from weather_pricer_mcp.agent.guard import rejection_text

    transcript, _ = await _run_agent(_price_script(JAN_MAR_ARGS))

    (call,) = transcript.tool_calls
    assert call.result_text == rejection_text([JAN_MAR_DIFFERENCE])


@pytest.mark.anyio
async def test_run_agent_case_guard_rejection_reaches_the_model_as_an_error_naming_months() -> None:
    from weather_pricer_mcp.agent.guard import rejection_text

    _, client = await _run_agent(_price_script(JAN_MAR_ARGS))

    result = tool_result_for(client.requests[2].messages, "toolu_1")
    assert result["is_error"] is True
    text = result_text(result["content"])
    assert text == rejection_text([JAN_MAR_DIFFERENCE])
    assert "months" in text
    assert "01..01" in text
    assert "2024-01..2024-03" in text


@pytest.mark.anyio
async def test_run_agent_case_guard_passes_matching_call_to_the_pricer_unchanged() -> None:
    agent_pricer, plain_pricer = FixturePricer(), FixturePricer()
    plain_script = [
        tool_use_response(("toolu_1", "price_contract", JAN_ONLY_ARGS)),
        text_response(FINAL_ANSWER),
    ]
    await run_case(
        _spec_case(),
        ScriptedModelClient(plain_script),
        build_server(plain_pricer),
        model_id=MODEL_ID,
        effort="medium",
        repeat=1,
    )

    transcript, client = await _run_agent(_price_script(JAN_ONLY_ARGS), agent_pricer)

    assert agent_pricer.price_requests == plain_pricer.price_requests
    assert len(agent_pricer.price_requests) == 1
    (call,) = transcript.tool_calls
    assert call.is_error is False
    assert call.guard_rejected is False
    result = tool_result_for(client.requests[2].messages, "toolu_1")
    assert not result.get("is_error", False)
    assert "460.54545454545456" in result_text(result["content"])


@pytest.mark.anyio
async def test_run_agent_case_list_cities_is_not_guarded_even_out_of_scope() -> None:
    from agent.agent_support import OUT_OF_SCOPE_PLAN

    pricer = FixturePricer()
    script = [
        plan_response(OUT_OF_SCOPE_PLAN),
        tool_use_response(("toolu_1", "list_cities", {})),
        text_response("I can only price London."),
    ]

    transcript, _ = await _run_agent(script, pricer)

    assert pricer.cities_calls == 1
    (call,) = transcript.tool_calls
    assert call.guard_rejected is False
    assert call.is_error is False


# --- T5: limits and errors ---------------------------------------------------------------------


@pytest.mark.anyio
async def test_run_agent_case_rejected_calls_count_to_the_limit_and_end_tool_limit() -> None:
    pricer = FixturePricer()
    script = [plan_response()] + [
        tool_use_response((f"toolu_{i}", "price_contract", JAN_MAR_ARGS)) for i in range(1, 10)
    ]

    transcript, client = await _run_agent(script, pricer)

    assert transcript.outcome == Outcome.TOOL_LIMIT
    assert len(transcript.tool_calls) == 8
    assert all(c.guard_rejected for c in transcript.tool_calls)
    assert len(client.requests) == 10  # the plan turn and 9 act turns
    assert pricer.price_requests == []


@pytest.mark.anyio
async def test_run_agent_case_max_tool_calls_counts_rejected_and_passed_calls() -> None:
    script = [
        plan_response(),
        tool_use_response(("toolu_1", "price_contract", JAN_MAR_ARGS)),
        tool_use_response(("toolu_2", "describe_methods", {})),
        tool_use_response(("toolu_3", "price_contract", JAN_MAR_ARGS)),
    ]

    transcript, client = await _run_agent(script, max_tool_calls=2)

    assert transcript.outcome == Outcome.TOOL_LIMIT
    assert [c.guard_rejected for c in transcript.tool_calls] == [True, False]
    assert len(client.requests) == 4


@pytest.mark.anyio
async def test_run_agent_case_model_exception_in_act_ends_model_error_naming_it() -> None:
    script = [plan_response(), RuntimeError("ThrottlingException: slow down")]

    transcript, _ = await _run_agent(script)

    assert transcript.outcome == Outcome.MODEL_ERROR
    assert transcript.error is not None
    assert "ThrottlingException" in transcript.error
    assert transcript.tool_calls == []
    assert len(transcript.turns) == 1  # the plan turn


# --- T6: same transcripts, same graders --------------------------------------------------------


@pytest.mark.anyio
async def test_run_agent_case_spec_example_transcript_validates_and_passes_every_grader() -> None:
    case = _spec_case()

    transcript, _ = await _run_agent(_price_script(PRICE_TOOL_ARGS), case=case)

    assert Transcript.model_validate_json(transcript.model_dump_json()) == transcript
    assert transcript.case_id == case.id
    assert transcript.question == SPEC_QUESTION
    assert transcript.outcome == Outcome.ANSWERED
    assert transcript.final_answer == FINAL_ANSWER
    assert transcript.input_tokens == sum(t.input_tokens for t in transcript.turns)
    assert transcript.output_tokens == sum(t.output_tokens for t in transcript.turns)
    graders = grade_all(case, transcript, methods_text=read_methods_text())
    assert [g.name for g in graders] == ["trajectory", "traceability", "mentions"]
    assert all(g.passed for g in graders), [(g.name, g.reasons) for g in graders]


@pytest.mark.anyio
@pytest.mark.parametrize("arguments", [JAN_ONLY_ARGS, JAN_MAR_ARGS], ids=["match", "mismatch"])
async def test_run_agent_case_guard_verdict_ignores_the_cases_expect_tools(
    arguments: dict[str, Any],
) -> None:
    contradicting = _spec_case(
        id="expects-march",
        expect_tools=[
            {
                "name": "price_contract",
                "args": {"first_month": {"pattern": r"^\d{4}-03$"}, "city": "paris"},
            }
        ],
    )
    plain_pricer, odd_pricer = FixturePricer(), FixturePricer()

    plain, _ = await _run_agent(_price_script(arguments), plain_pricer, case=_spec_case())
    odd, _ = await _run_agent(_price_script(arguments), odd_pricer, case=contradicting)

    assert [c.guard_rejected for c in odd.tool_calls] == [
        c.guard_rejected for c in plain.tool_calls
    ]
    assert [c.result_text for c in odd.tool_calls if c.guard_rejected] == [
        c.result_text for c in plain.tool_calls if c.guard_rejected
    ]
    assert len(odd_pricer.price_requests) == len(plain_pricer.price_requests)
    assert grade_trajectory(contradicting, odd).passed is False  # the case does differ


@pytest.mark.anyio
@pytest.mark.parametrize("max_tool_calls", [0, 1, 2])
async def test_run_agent_case_recursion_limit_holds_at_small_limits(max_tool_calls: int) -> None:
    # Review: the graph's recursion limit must never end a run before the tool limit does.
    script = [plan_response()] + [
        tool_use_response((f"toolu_{i}", "price_contract", JAN_MAR_ARGS)) for i in range(1, 5)
    ]
    transcript, _ = await _run_agent(script, max_tool_calls=max_tool_calls)
    assert transcript.outcome == Outcome.TOOL_LIMIT
    assert len(transcript.tool_calls) == max_tool_calls


@pytest.mark.anyio
async def test_run_agent_case_many_calls_in_one_turn_are_guarded_in_one_step() -> None:
    blocks = [(f"toolu_{i}", "price_contract", JAN_MAR_ARGS) for i in range(1, 9)]
    script = [plan_response(), tool_use_response(*blocks), text_response(FINAL_ANSWER)]
    transcript, _ = await _run_agent(script)
    assert transcript.outcome == Outcome.ANSWERED
    assert len(transcript.tool_calls) == 8
    assert all(c.guard_rejected for c in transcript.tool_calls)
