"""Runs cases against a model that calls the real MCP server in-process (spec 002 "Runner").

The model sees exactly what an MCP client sees: the server's tool list (converted to Messages-API
tool definitions) and its instructions as the system prompt. Assistant content goes back
unchanged (thinking blocks included); all tool results for one turn go in one user message.
"""

import time
from collections.abc import Callable, Sequence
from typing import Any

from mcp.client import Client
from mcp.types import TextContent, Tool

from weather_pricer_mcp.client import PricerApi
from weather_pricer_mcp.errors import PricerUnavailable
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.model import ModelClient, ModelRequest, response_text
from weather_pricer_mcp.evals.transcript import ModelTurn, Outcome, ToolCall, Transcript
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


async def _call_tool(mcp: Client, block: dict[str, Any]) -> tuple[ToolCall, dict[str, Any]]:
    """Runs one ``tool_use`` block; returns the record and the ``tool_result`` block."""
    name = str(block.get("name", ""))
    arguments = block.get("input") or {}
    started = time.perf_counter()
    structured: Any = None
    try:
        result = await mcp.call_tool(name, arguments)
        text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
        structured = result.structured_content
        is_error = bool(result.is_error)
    except Exception as e:  # noqa: BLE001 - reported to the model as a failed tool call
        text = f"{type(e).__name__}: {e}"
        is_error = True
    record = ToolCall(
        id=str(block.get("id", "")),
        name=name,
        arguments=dict(arguments),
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
            turn_started = time.perf_counter()
            try:
                response = await client.create(request)
            except Exception as e:  # noqa: BLE001 - recorded; the next case still runs
                outcome, error = Outcome.MODEL_ERROR, f"{type(e).__name__}: {e}"
                break
            turns.append(
                ModelTurn(
                    stop_reason=response.stop_reason,
                    content=response.content,
                    input_tokens=response.input_tokens,
                    output_tokens=response.output_tokens,
                    latency_s=time.perf_counter() - turn_started,
                )
            )
            uses = [b for b in response.content if b.get("type") == "tool_use"]
            if response.stop_reason != "tool_use" or not uses:
                outcome = _OUTCOMES.get(response.stop_reason, Outcome.UNEXPECTED_STOP)
                final = response_text(response.content)
                break
            if len(calls) + len(uses) > max_tool_calls:
                outcome = Outcome.TOOL_LIMIT
                error = f"model asked for more than {max_tool_calls} tool calls"
                break
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in uses:
                record, tool_result = await _call_tool(mcp, block)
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

    Returns:
        The transcripts, case-major.
    """
    transcripts: list[Transcript] = []
    for case in cases:
        pricer: PricerApi = DownPricer() if case.pricer_fault == "down" else api
        for repeat in range(1, repeats + 1):
            transcript = await run_case(
                case,
                client,
                build_server(pricer),
                model_id=model_id,
                effort=effort,
                repeat=repeat,
                max_tool_calls=max_tool_calls,
            )
            transcripts.append(transcript)
            if on_transcript is not None:
                on_transcript(transcript)
    return transcripts
