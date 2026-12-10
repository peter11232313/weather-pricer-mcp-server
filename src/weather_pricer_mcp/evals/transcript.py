"""What one run of one case recorded (spec 002 "Runner"): turns, tool calls and the outcome."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, SerializerFunctionWrapHandler, model_serializer


class Outcome(StrEnum):
    """How a case's conversation ended."""

    ANSWERED = "answered"
    """The model finished its turn (``end_turn``)."""
    REFUSED = "refused"
    """The model declined (``stop_reason`` ``refusal``); the case fails."""
    MAX_TOKENS = "max_tokens"
    """The answer was cut off at ``max_tokens``."""
    TOOL_LIMIT = "tool_limit"
    """The model asked for more tool calls than the limit allows."""
    MODEL_ERROR = "model_error"
    """The model call raised (throttling, network, a 4xx/5xx)."""
    UNEXPECTED_STOP = "unexpected_stop"
    """Any other stop reason, e.g. ``pause_turn``."""


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolCall(_Record):
    """One tool call the model made and what the MCP server returned."""

    id: str
    name: str
    arguments: dict[str, Any]
    result_text: str
    result_structured: Any = None
    is_error: bool
    latency_s: float
    guard_rejected: bool = False
    """The agent's guard stopped the call before the MCP server (spec 004); ``result_text`` is the
    guard's message. Left out of the dump when False, so plain transcripts are unchanged."""

    @model_serializer(mode="wrap")
    def _drop_false_guard_flag(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if not self.guard_rejected:
            data.pop("guard_rejected", None)
        return data


class ModelTurn(_Record):
    """One model response, with its raw content blocks (thinking included)."""

    stop_reason: str
    content: list[dict[str, Any]]
    input_tokens: int
    output_tokens: int
    latency_s: float


class Transcript(_Record):
    """Everything one (case, repeat) run recorded; one line of ``transcripts.jsonl``."""

    case_id: str
    repeat: int
    model: str
    effort: str
    system: str
    question: str
    turns: list[ModelTurn]
    tool_calls: list[ToolCall]
    outcome: Outcome
    final_answer: str
    error: str | None
    input_tokens: int
    output_tokens: int
    latency_s: float
