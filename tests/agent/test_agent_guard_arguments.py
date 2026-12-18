"""Spec 008 "agent guard": the guard reads a call's arguments with `block_arguments`, so a JSON
string is checked against the plan like an object, and invalid arguments skip the plan check and
reach `call_tool`, which reports a format error (not a guard rejection).

A scripted model drives the real in-memory MCP server over the fixture pricer. No network, no
model. A run that raises today fails with `pytest.fail`, naming the exception.
"""

import json
from collections.abc import Awaitable
from typing import Any

import pytest

from agent.agent_support import (
    JAN_MAR_ARGS,
    JAN_MAR_DIFFERENCE,
    JAN_ONLY_ARGS,
    plan_response,
    result_text,
    tool_result_for,
)
from eval_support import (
    MODEL_ID,
    FixturePricer,
    ScriptedModelClient,
    make_case,
    text_response,
    tool_use_response,
)
from weather_pricer_mcp.evals.transcript import Outcome, Transcript
from weather_pricer_mcp.server import build_server

pytest.importorskip("langgraph")

PREFIX = "tool arguments must be a JSON object; got "
FINAL_ANSWER = "Burn is £460.55 and OU is £361.76."


def _leaf(e: BaseException) -> BaseException:
    """The first exception inside (possibly nested) exception groups."""
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return e


async def _no_raise[T](call: Awaitable[T]) -> T:
    """Awaits ``call``; an exception fails the test (the spec says nothing raises)."""
    try:
        return await call
    except Exception as e:  # noqa: BLE001 - turned into a test failure naming it
        leaf = _leaf(e)
        pytest.fail(f"raised {type(leaf).__name__}: {leaf}")


async def _run_agent(arguments: Any, pricer: FixturePricer) -> tuple[Transcript, Any]:
    from weather_pricer_mcp.agent.graph import run_agent_case

    client = ScriptedModelClient(
        [
            plan_response(),
            tool_use_response(("toolu_1", "price_contract", arguments)),
            text_response(FINAL_ANSWER),
        ]
    )
    transcript = await _no_raise(
        run_agent_case(
            make_case(),
            client,
            build_server(pricer),
            model_id=MODEL_ID,
            effort="medium",
            repeat=1,
        )
    )
    return transcript, client


@pytest.mark.anyio
async def test_guard_json_string_matching_the_plan_is_sent_to_the_pricer() -> None:
    by_object, by_string = FixturePricer(), FixturePricer()
    await _run_agent(JAN_ONLY_ARGS, by_object)

    transcript, client = await _run_agent(json.dumps(JAN_ONLY_ARGS), by_string)

    assert len(by_string.price_requests) == 1
    assert by_string.price_requests == by_object.price_requests
    (call,) = transcript.tool_calls
    assert call.guard_rejected is False
    assert call.is_error is False
    assert call.arguments == JAN_ONLY_ARGS
    result = tool_result_for(client.requests[2].messages, "toolu_1")
    assert not result.get("is_error", False)
    assert transcript.outcome == Outcome.ANSWERED


@pytest.mark.anyio
async def test_guard_json_string_differing_from_the_plan_is_rejected_with_parsed_arguments() -> (
    None
):
    from weather_pricer_mcp.agent.guard import rejection_text

    pricer = FixturePricer()

    transcript, _ = await _run_agent(json.dumps(JAN_MAR_ARGS), pricer)

    assert pricer.price_requests == []
    (call,) = transcript.tool_calls
    assert call.guard_rejected is True
    assert call.result_text == rejection_text([JAN_MAR_DIFFERENCE])
    assert call.arguments == JAN_MAR_ARGS


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("city=london", "a string that is not JSON"),
        ("[1, 2]", "a string whose JSON is an array"),
        ([1, 2], "a list"),
        (42, "a number"),
    ],
    ids=["not-json", "json-array-string", "list", "number"],
)
@pytest.mark.anyio
async def test_guard_invalid_arguments_are_a_format_error_not_a_rejection(
    value: Any, kind: str
) -> None:
    pricer = FixturePricer()

    transcript, client = await _run_agent(value, pricer)

    assert pricer.price_requests == []
    assert transcript.outcome == Outcome.ANSWERED
    (call,) = transcript.tool_calls
    assert call.guard_rejected is False
    assert call.is_error is True
    assert call.arguments == {}
    assert call.result_text == PREFIX + kind
    result = tool_result_for(client.requests[2].messages, "toolu_1")
    assert result["is_error"] is True
    assert result_text(result["content"]) == PREFIX + kind
