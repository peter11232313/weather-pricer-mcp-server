"""Spec 008 "string arguments": `block_arguments` reads a ``tool_use`` block's ``input``, and
`call_tool` / `run_case` report invalid arguments to the model instead of crashing.

A scripted model drives the real in-memory MCP server over the fixture pricer. No network, no
model. The new API is imported inside each test so that, before it exists, each test fails on its
own; a test whose call raises today fails with `pytest.fail`, naming the exception.
"""

import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from mcp.client import Client

from eval_support import (
    MODEL_ID,
    PRICE_TOOL_ARGS,
    FixturePricer,
    ScriptedModelClient,
    make_case,
    text_response,
    tool_use_response,
)
from weather_pricer_mcp.evals.runner import call_tool, run_case
from weather_pricer_mcp.evals.transcript import Outcome
from weather_pricer_mcp.server import build_server

PREFIX = "tool arguments must be a JSON object; got "
FINAL_ANSWER = "Burn is £460.55 and OU is £361.76."
_MISSING = object()


def _block(value: Any = _MISSING, name: str = "price_contract") -> dict[str, Any]:
    """A ``tool_use`` block; ``input`` is left out when ``value`` is not given."""
    block: dict[str, Any] = {"type": "tool_use", "id": "toolu_1", "name": name}
    if value is not _MISSING:
        block["input"] = value
    return block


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


async def _attempt[T](call: Awaitable[T]) -> Callable[[], T]:
    """Awaits ``call`` and returns a thunk giving its value, or failing the test if it raised.

    The thunk is called after the MCP client's ``async with`` block, so the failure is not
    wrapped in the client's task-group exception group.
    """
    try:
        value = await call
    except Exception as e:  # noqa: BLE001 - turned into a test failure naming it
        message = f"raised {type(e).__name__}: {e}"

        def failed() -> T:
            pytest.fail(message)

        return failed
    return lambda: value


class _RecordingCalls:
    """Stands in for `Client.call_tool`: records each call, then delegates (or refuses)."""

    def __init__(self, mcp: Client, *, forbid: bool) -> None:
        self._call_tool = mcp.call_tool
        self._forbid = forbid
        self.calls: list[tuple[str, Any]] = []

    async def __call__(self, name: str, arguments: Any = None, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((name, arguments))
        if self._forbid:
            raise AssertionError(f"the MCP server was called: {name}({arguments!r})")
        return await self._call_tool(name, arguments, *args, **kwargs)


# --- block_arguments: the table -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        (_block({"city": "london"}), {"city": "london"}),
        (_block({}), {}),
        (_block(), {}),
        (_block(None), {}),
        (_block(""), {}),
        (_block("   "), {}),
        (_block(" \n\t "), {}),
        (_block('{"city": "london"}'), {"city": "london"}),
        (_block('  {"city": "london"}\n'), {"city": "london"}),
        (_block("{}"), {}),
        (_block(json.dumps(PRICE_TOOL_ARGS)), PRICE_TOOL_ARGS),
    ],
    ids=[
        "object",
        "empty-object",
        "missing",
        "null",
        "empty-string",
        "blank-string",
        "whitespace-string",
        "json-object-string",
        "json-object-string-padded",
        "json-empty-object-string",
        "json-price-args-string",
    ],
)
def test_block_arguments_valid_input_returns_the_object_and_no_error(
    block: dict[str, Any], expected: dict[str, Any]
) -> None:
    from weather_pricer_mcp.evals.runner import block_arguments

    assert block_arguments(block) == (expected, None)


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("city=london", "a string that is not JSON"),
        ("{city: london}", "a string that is not JSON"),
        ("[1, 2]", "a string whose JSON is an array"),
        ("42", "a string whose JSON is a number"),
        ("1.5", "a string whose JSON is a number"),
        ('"london"', "a string whose JSON is a string"),
        ("true", "a string whose JSON is a boolean"),
        ("null", "a string whose JSON is null"),
        ([1, 2], "a list"),
        ([], "a list"),
        (True, "a boolean"),
        (False, "a boolean"),
        (42, "a number"),
        (1.5, "a number"),
        ((1, 2), "a tuple"),
    ],
    ids=[
        "not-json",
        "unquoted-keys",
        "json-array",
        "json-int",
        "json-float",
        "json-string",
        "json-boolean",
        "json-null",
        "list",
        "empty-list",
        "true",
        "false",
        "int",
        "float",
        "tuple",
    ],
)
def test_block_arguments_invalid_input_returns_empty_and_error_naming_the_kind(
    value: Any, kind: str
) -> None:
    from weather_pricer_mcp.evals.runner import block_arguments

    assert block_arguments(_block(value)) == ({}, PREFIX + kind)


def test_block_arguments_object_is_a_new_dict_not_the_blocks() -> None:
    from weather_pricer_mcp.evals.runner import block_arguments

    block = _block({"city": "london"})

    arguments, error = block_arguments(block)
    arguments["city"] = "paris"

    assert error is None
    assert block["input"] == {"city": "london"}


# --- call_tool: a JSON string is used like an object -------------------------------------------


@pytest.mark.anyio
async def test_call_tool_json_string_input_sends_the_parsed_object_to_the_mcp_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with Client(build_server(FixturePricer())) as mcp:
        recorder = _RecordingCalls(mcp, forbid=False)
        monkeypatch.setattr(mcp, "call_tool", recorder)

        done = await _attempt(call_tool(mcp, _block('{"city": "london"}')))
    record, _ = done()

    assert recorder.calls == [("price_contract", {"city": "london"})]
    assert record.arguments == {"city": "london"}


@pytest.mark.anyio
async def test_call_tool_json_string_price_args_prices_like_the_object() -> None:
    by_object, by_string = FixturePricer(), FixturePricer()
    async with Client(build_server(by_object)) as mcp:
        expected, expected_result = await call_tool(mcp, _block(PRICE_TOOL_ARGS))
    async with Client(build_server(by_string)) as mcp:
        done = await _attempt(call_tool(mcp, _block(json.dumps(PRICE_TOOL_ARGS))))
    record, tool_result = done()

    assert len(by_string.price_requests) == 1
    assert by_string.price_requests == by_object.price_requests
    assert record.arguments == PRICE_TOOL_ARGS
    assert record.is_error is False
    assert record.result_structured == expected.result_structured
    assert tool_result == expected_result


# --- call_tool: invalid input is an error result, the MCP server is not called -----------------


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("city=london", "a string that is not JSON"),
        ("[1, 2]", "a string whose JSON is an array"),
        ("null", "a string whose JSON is null"),
        ([1, 2], "a list"),
        (42, "a number"),
    ],
    ids=["not-json", "json-array-string", "json-null-string", "list", "number"],
)
@pytest.mark.anyio
async def test_call_tool_invalid_input_returns_error_without_calling_the_mcp_server(
    monkeypatch: pytest.MonkeyPatch, value: Any, kind: str
) -> None:
    pricer = FixturePricer()
    async with Client(build_server(pricer)) as mcp:
        recorder = _RecordingCalls(mcp, forbid=True)
        monkeypatch.setattr(mcp, "call_tool", recorder)

        done = await _attempt(call_tool(mcp, _block(value)))
    record, tool_result = done()

    assert recorder.calls == []
    assert pricer.price_requests == []
    assert record.id == "toolu_1"
    assert record.name == "price_contract"
    assert record.arguments == {}
    assert record.is_error is True
    assert record.guard_rejected is False
    assert record.result_text == PREFIX + kind
    assert tool_result == {
        "type": "tool_result",
        "tool_use_id": "toolu_1",
        "content": PREFIX + kind,
        "is_error": True,
    }


# --- call_tool: no arguments still calls the tool with {} --------------------------------------


@pytest.mark.parametrize(
    "block",
    [
        _block(name="list_cities"),
        _block(None, name="list_cities"),
        _block("", name="list_cities"),
        _block("  ", name="list_cities"),
        _block({}, name="list_cities"),
    ],
    ids=["missing", "null", "empty-string", "blank-string", "empty-object"],
)
@pytest.mark.anyio
async def test_call_tool_no_arguments_calls_the_tool_with_an_empty_object(
    monkeypatch: pytest.MonkeyPatch, block: dict[str, Any]
) -> None:
    pricer = FixturePricer()
    async with Client(build_server(pricer)) as mcp:
        recorder = _RecordingCalls(mcp, forbid=False)
        monkeypatch.setattr(mcp, "call_tool", recorder)

        done = await _attempt(call_tool(mcp, block))
    record, tool_result = done()

    assert recorder.calls == [("list_cities", {})]
    assert pricer.cities_calls == 1
    assert record.arguments == {}
    assert record.is_error is False
    assert "is_error" not in tool_result


# --- run_case: invalid, then valid --------------------------------------------------------------


@pytest.mark.anyio
async def test_run_case_invalid_then_valid_call_records_both_and_answers() -> None:
    pricer = FixturePricer()
    client = ScriptedModelClient(
        [
            tool_use_response(("toolu_1", "price_contract", "city=london")),
            tool_use_response(("toolu_2", "price_contract", PRICE_TOOL_ARGS)),
            text_response(FINAL_ANSWER),
        ]
    )

    transcript = await _no_raise(
        run_case(
            make_case(),
            client,
            build_server(pricer),
            model_id=MODEL_ID,
            effort="medium",
            repeat=1,
        )
    )

    assert transcript.outcome == Outcome.ANSWERED
    assert transcript.final_answer == FINAL_ANSWER
    assert transcript.error is None
    first, second = transcript.tool_calls
    assert (first.id, first.arguments, first.is_error) == ("toolu_1", {}, True)
    assert first.result_text == PREFIX + "a string that is not JSON"
    assert (second.id, second.arguments, second.is_error) == ("toolu_2", PRICE_TOOL_ARGS, False)
    assert len(pricer.price_requests) == 1
    # The model heard the format error before its retry.
    (first_result,) = client.requests[1].messages[-1]["content"]
    assert first_result == {
        "type": "tool_result",
        "tool_use_id": "toolu_1",
        "content": PREFIX + "a string that is not JSON",
        "is_error": True,
    }


@pytest.mark.anyio
async def test_run_case_string_input_turn_is_kept_as_the_model_sent_it() -> None:
    script = [
        tool_use_response(("toolu_1", "price_contract", json.dumps(PRICE_TOOL_ARGS))),
        text_response(FINAL_ANSWER),
    ]
    sent = script[0].content

    transcript = await _no_raise(
        run_case(
            make_case(),
            ScriptedModelClient(script),
            build_server(FixturePricer()),
            model_id=MODEL_ID,
            effort="medium",
            repeat=1,
        )
    )

    assert transcript.turns[0].content == sent
    (call,) = transcript.tool_calls
    assert call.arguments == PRICE_TOOL_ARGS
    assert call.is_error is False


def test_block_arguments_too_deeply_nested_json_is_not_json_and_does_not_raise() -> None:
    from weather_pricer_mcp.evals.runner import block_arguments

    assert block_arguments(_block("[" * 100_000)) == ({}, PREFIX + "a string that is not JSON")
