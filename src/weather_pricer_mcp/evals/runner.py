"""Runs cases against a model that calls the real MCP server in-process (spec 002 "Runner").

The model sees exactly what an MCP client sees: the server's tool list (converted to Messages-API
tool definitions) and its instructions as the system prompt. Assistant content goes back
unchanged (thinking blocks included); all tool results for one turn go in one user message.
"""

import json
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from mcp.client import Client
from mcp.types import TextContent, Tool
from opentelemetry.trace import SpanKind

from weather_pricer_mcp import telemetry
from weather_pricer_mcp.client import PricerApi
from weather_pricer_mcp.errors import PricerUnavailable
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.model import ModelClient, ModelRequest, ModelResponse, response_text
from weather_pricer_mcp.evals.transcript import ModelTurn, Outcome, ToolCall, Transcript
from weather_pricer_mcp.retrieval.passages import DocsSearch
from weather_pricer_mcp.schemas import (
    BacktestRequest,
    BacktestResponse,
    CitiesResponse,
    PriceRequest,
    PriceResponse,
)
from weather_pricer_mcp.server import build_server

MAX_TOOL_CALLS = 8
MODEL_MAX_TOKENS = 16000
DOWN_URL = "http://127.0.0.1:8080"

_OUTCOMES = {
    "end_turn": Outcome.ANSWERED,
    "refusal": Outcome.REFUSED,
    "max_tokens": Outcome.MAX_TOKENS,
}


class DownPricer:
    """A `PricerApi` whose every call fails as if the pricer were not running (``pricer_fault``)."""

    def __init__(self, url: str = DOWN_URL) -> None:
        """Creates the fake.

        Args:
            url: The pricer URL named in the error.
        """
        self._url = url

    def _down(self, endpoint: str) -> PricerUnavailable:
        return PricerUnavailable(self._url, endpoint, "connection failed")

    async def list_cities(self) -> CitiesResponse:
        """Raises `PricerUnavailable`."""
        raise self._down("GET /cities")

    async def price(self, request: PriceRequest) -> PriceResponse:
        """Raises `PricerUnavailable`."""
        raise self._down("POST /price")

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        """Raises `PricerUnavailable`."""
        raise self._down("POST /backtest")


def mcp_tools_to_anthropic(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    """MCP tool definitions as Messages-API tools (``name``, ``description``, ``input_schema``)."""
    return [
        {"name": t.name, "description": t.description, "input_schema": t.input_schema}
        for t in tools
    ]


ARGUMENTS_ERROR = "tool arguments must be a JSON object; got "
"""Start of the error result for arguments that are not an object (spec 008)."""


def _kind(value: Any, *, json_value: bool = False) -> str:
    """How a non-object value is named in the error ("a list", "a number", JSON "an array")."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, int | float):
        return "a number"
    if isinstance(value, str):
        return "a string"
    if isinstance(value, list):
        return "an array" if json_value else "a list"
    return f"a {type(value).__name__}"


def block_arguments(block: Mapping[str, Any]) -> tuple[dict[str, Any], str | None]:
    """The arguments of a ``tool_use`` block, or why they are not usable (spec 008).

    An object is used as is (copied); a missing or null ``input`` or a blank string means no
    arguments; a string is parsed as JSON and used when it is an object (some back-ends send
    arguments as a JSON string). Anything else is invalid.

    Args:
        block: The model's ``tool_use`` block.

    Returns:
        ``(arguments, None)`` when usable, else ``({}, error)`` with an error such as
        ``"tool arguments must be a JSON object; got a string that is not JSON"``.
    """
    raw = block.get("input")
    if raw is None:
        return {}, None
    if isinstance(raw, dict):
        return dict(raw), None
    if isinstance(raw, str):
        if not raw.strip():
            return {}, None
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            return {}, ARGUMENTS_ERROR + "a string that is not JSON"
        if isinstance(parsed, dict):
            return parsed, None
        return {}, f"{ARGUMENTS_ERROR}a string whose JSON is {_kind(parsed, json_value=True)}"
    return {}, ARGUMENTS_ERROR + _kind(raw)


async def call_tool(mcp: Client, block: dict[str, Any]) -> tuple[ToolCall, dict[str, Any]]:
    """Runs one ``tool_use`` block through the MCP client.

    Args:
        mcp: The connected MCP client.
        block: The model's ``tool_use`` block.

    Returns:
        The record and the ``tool_result`` block for the model; a failed call is an error result,
        not raised. Arguments that are not a JSON object (`block_arguments`) are an error result
        too, and the MCP server is not called.
    """
    name = str(block.get("name", ""))
    call_id = str(block.get("id", ""))
    arguments, error = block_arguments(block)
    started = time.perf_counter()
    structured: Any = None
    tool = telemetry.tool_name(name)
    attributes = {
        telemetry.GEN_AI_OPERATION_NAME: telemetry.OPERATION_EXECUTE_TOOL,
        telemetry.GEN_AI_TOOL_NAME: tool,
        telemetry.GEN_AI_TOOL_CALL_ID: call_id[: telemetry.TOOL_NAME_LIMIT],
    }
    with telemetry.span(
        f"{telemetry.OPERATION_EXECUTE_TOOL} {tool}", attributes=attributes
    ) as span:
        if error is not None:
            text, is_error = error, True
            telemetry.mark_error(span, telemetry.ERROR_INVALID_ARGUMENTS)
        else:
            try:
                result = await mcp.call_tool(name, arguments)
                text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
                structured = result.structured_content
                is_error = bool(result.is_error)
            except Exception as e:  # noqa: BLE001 - reported to the model as a failed tool call
                text = f"{type(e).__name__}: {e}"
                is_error = True
            if is_error:
                telemetry.mark_error(span, telemetry.ERROR_TOOL)
    record = ToolCall(
        id=call_id,
        name=name,
        arguments=arguments,
        result_text=text,
        result_structured=structured,
        is_error=is_error,
        latency_s=time.perf_counter() - started,
    )
    tool_result: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": record.id,
        "content": text or "(no content)",
    }
    if is_error:
        tool_result["is_error"] = True
    return record, tool_result


async def model_turn(client: ModelClient, request: ModelRequest) -> tuple[ModelResponse, ModelTurn]:
    """Sends one request and records the turn.

    Args:
        client: The model.
        request: The request.

    Returns:
        The response and its `ModelTurn`. Exceptions from the client propagate.
    """
    labels = telemetry.current_labels()
    attributes: dict[str, Any] = {
        telemetry.GEN_AI_OPERATION_NAME: telemetry.OPERATION_CHAT,
        telemetry.GEN_AI_REQUEST_MODEL: request.model,
    }
    if labels is not None:
        attributes[telemetry.GEN_AI_PROVIDER_NAME] = labels.provider
    metric_attributes = {**telemetry.eval_attributes(), **attributes}
    started = time.perf_counter()
    with telemetry.span(
        f"{telemetry.OPERATION_CHAT} {request.model}", kind=SpanKind.CLIENT, attributes=attributes
    ) as span:
        try:
            response = await client.create(request)
        except Exception as e:
            telemetry.mark_error(span, type(e).__name__)
            metric_attributes[telemetry.ERROR_TYPE] = type(e).__name__
            telemetry.operation_duration.record(time.perf_counter() - started, metric_attributes)
            raise
        span.set_attribute(telemetry.GEN_AI_RESPONSE_FINISH_REASONS, [response.stop_reason])
        span.set_attribute(telemetry.GEN_AI_USAGE_INPUT_TOKENS, response.input_tokens)
        span.set_attribute(telemetry.GEN_AI_USAGE_OUTPUT_TOKENS, response.output_tokens)
    telemetry.operation_duration.record(time.perf_counter() - started, metric_attributes)
    for token_type, count in (("input", response.input_tokens), ("output", response.output_tokens)):
        telemetry.token_usage.record(
            count, {**metric_attributes, telemetry.GEN_AI_TOKEN_TYPE: token_type}
        )
    turn = ModelTurn(
        stop_reason=response.stop_reason,
        content=response.content,
        input_tokens=response.input_tokens,
        output_tokens=response.output_tokens,
        latency_s=time.perf_counter() - started,
    )
    return response, turn


def tool_uses(response: ModelResponse) -> list[dict[str, Any]]:
    """The ``tool_use`` blocks of a response that asks for tools, else ``[]``."""
    uses = [b for b in response.content if b.get("type") == "tool_use"]
    return uses if response.stop_reason == "tool_use" else []


def end_of_turn(
    response: ModelResponse, n_calls: int, max_tool_calls: int
) -> tuple[Outcome, str, str | None] | None:
    """Whether the conversation ends after ``response``.

    Args:
        response: The latest model response.
        n_calls: Tool calls made so far.
        max_tool_calls: The limit.

    Returns:
        ``(outcome, final answer, error)`` when it ends (no tool calls asked for, or the calls
        would pass the limit); ``None`` when the requested tools should run.
    """
    uses = tool_uses(response)
    if not uses:
        outcome = _OUTCOMES.get(response.stop_reason, Outcome.UNEXPECTED_STOP)
        return outcome, response_text(response.content), None
    if n_calls + len(uses) > max_tool_calls:
        return Outcome.TOOL_LIMIT, "", f"model asked for more than {max_tool_calls} tool calls"
    return None


class CaseRunner(Protocol):
    """Runs one case once: `run_case`, or the agent's `run_agent_case` (spec 004)."""

    async def __call__(
        self,
        case: Case,
        client: ModelClient,
        server: Any,
        *,
        model_id: str,
        effort: str,
        repeat: int,
        max_tool_calls: int = ...,
        max_tokens: int = ...,
    ) -> Transcript:
        """Returns the run's transcript."""
        ...


async def run_case(
    case: Case,
    client: ModelClient,
    server: Any,
    *,
    model_id: str,
    effort: str,
    repeat: int,
    max_tool_calls: int = MAX_TOOL_CALLS,
    max_tokens: int = MODEL_MAX_TOKENS,
) -> Transcript:
    """Runs one case once.

    Args:
        case: The case.
        client: The model under test.
        server: The MCP server (from `build_server`).
        model_id: The model id.
        effort: The effort level.
        repeat: The repeat number (1-based), recorded in the transcript.
        max_tool_calls: When the model asks for more calls than this, the run stops with outcome
            ``tool_limit``.
        max_tokens: Output cap per model turn.

    Returns:
        The transcript; a model exception is outcome ``model_error``, not raised.
    """
    started = time.perf_counter()
    turns: list[ModelTurn] = []
    calls: list[ToolCall] = []
    outcome = Outcome.UNEXPECTED_STOP
    final = ""
    error: str | None = None
    async with Client(server) as mcp:
        tools = mcp_tools_to_anthropic((await mcp.list_tools()).tools)
        system = mcp.instructions or ""
        messages: list[dict[str, Any]] = [{"role": "user", "content": case.question}]
        while True:
            request = ModelRequest(
                model=model_id,
                max_tokens=max_tokens,
                system=system,
                messages=list(messages),
                tools=tools,
                effort=effort,
            )
            try:
                response, turn = await model_turn(client, request)
            except Exception as e:  # noqa: BLE001 - recorded; the next case still runs
                outcome, error = Outcome.MODEL_ERROR, f"{type(e).__name__}: {e}"
                break
            turns.append(turn)
            ended = end_of_turn(response, len(calls), max_tool_calls)
            if ended is not None:
                outcome, final, error = ended
                break
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in tool_uses(response):
                record, tool_result = await call_tool(mcp, block)
                calls.append(record)
                results.append(tool_result)
            messages.append({"role": "user", "content": results})
    return Transcript(
        case_id=case.id,
        repeat=repeat,
        model=model_id,
        effort=effort,
        system=system,
        question=case.question,
        turns=turns,
        tool_calls=calls,
        outcome=outcome,
        final_answer=final,
        error=error,
        input_tokens=sum(t.input_tokens for t in turns),
        output_tokens=sum(t.output_tokens for t in turns),
        latency_s=time.perf_counter() - started,
    )


async def run_all(
    cases: Sequence[Case],
    client: ModelClient,
    api: PricerApi,
    *,
    model_id: str,
    effort: str,
    repeats: int,
    max_tool_calls: int = MAX_TOOL_CALLS,
    on_transcript: Callable[[Transcript], None] | None = None,
    case_runner: CaseRunner = run_case,
    docs: DocsSearch | None = None,
) -> list[Transcript]:
    """Runs every case ``repeats`` times, sequentially and case-major.

    Each run gets a fresh server; a ``pricer_fault: "down"`` case gets one on `DownPricer`.

    Args:
        cases: The cases.
        client: The model under test.
        api: The pricer.
        model_id: The model id.
        effort: The effort level.
        repeats: Runs per case.
        max_tool_calls: Tool-call limit per run.
        on_transcript: Called after each run (progress).
        case_runner: Runs one case: `run_case` (the plain loop, default) or the agent's.
        docs: The docs index (spec 005): every run's server also serves ``search_docs``.

    Returns:
        The transcripts, case-major.
    """
    transcripts: list[Transcript] = []
    for case in cases:
        pricer: PricerApi = DownPricer() if case.pricer_fault == "down" else api
        for repeat in range(1, repeats + 1):
            with telemetry.span(
                telemetry.SPAN_EVAL_CASE,
                attributes={
                    telemetry.EVAL_CASE_ID: case.id,
                    telemetry.EVAL_CASE_CATEGORY: case.category.value,
                    telemetry.EVAL_CASE_REPEAT: repeat,
                },
            ) as span:
                transcript = await case_runner(
                    case,
                    client,
                    build_server(pricer, docs),
                    model_id=model_id,
                    effort=effort,
                    repeat=repeat,
                    max_tool_calls=max_tool_calls,
                )
                span.set_attribute(telemetry.EVAL_CASE_OUTCOME, transcript.outcome.value)
                if transcript.outcome is Outcome.MODEL_ERROR:
                    telemetry.mark_error(span, telemetry.ERROR_MODEL)
                labels = telemetry.current_labels()
                if labels is not None:
                    labels.case_spans[(case.id, repeat)] = span.get_span_context()
            transcripts.append(transcript)
            if on_transcript is not None:
                on_transcript(transcript)
    return transcripts
