"""The provider-neutral model interface (spec 002 "Interface").

Messages, tools and content blocks use the Anthropic Messages format as the neutral format; a
client for another provider converts. There are deliberately no sampling parameters: the models
under test reject them.
"""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ModelRequest:
    """One request to a model.

    Attributes:
        model: Provider model id, e.g. ``anthropic.claude-sonnet-5-5``.
        max_tokens: Output token cap (thinking included).
        system: System prompt.
        messages: Conversation so far, Messages-API shaped.
        tools: Tool definitions (``name``, ``description``, ``input_schema``).
        effort: ``low`` … ``max``; always explicit.
        output_schema: A JSON schema the final text must follow (structured outputs), or None.
        thinking: False asks a local model not to think for this request (spec 004 amendment B:
            the agent's plan call). The Ollama client sends it as ``think: false``; the Bedrock
            client ignores it and keeps adaptive thinking. True, the default, sends nothing.
    """

    model: str
    max_tokens: int
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    effort: str
    output_schema: dict[str, Any] | None = None
    thinking: bool = True


@dataclass(frozen=True)
class ModelResponse:
    """One model response.

    Attributes:
        stop_reason: ``end_turn``, ``tool_use``, ``max_tokens``, ``refusal``, …
        content: The raw content blocks as dicts, unchanged (thinking blocks included), so they
            can be sent back as they are.
        input_tokens: Input tokens billed.
        output_tokens: Output tokens billed (thinking included).
    """

    stop_reason: str
    content: list[dict[str, Any]]
    input_tokens: int
    output_tokens: int


class ModelClient(Protocol):
    """Sends one request to a model."""

    async def create(self, req: ModelRequest) -> ModelResponse:
        """Sends ``req`` and returns the response; raises on transport or API errors."""
        ...


def response_text(content: list[dict[str, Any]]) -> str:
    """The text blocks of a response joined, without thinking or tool blocks.

    Args:
        content: Raw content blocks.

    Returns:
        The joined text (empty when there is none).
    """
    return "".join(b.get("text", "") for b in content if b.get("type") == "text")
