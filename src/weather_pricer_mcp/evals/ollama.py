"""A local model served by Ollama, as a `ModelClient` (spec 003).

Talks to Ollama's native ``/api/chat`` with ``httpx`` (a core dependency), so a local run needs
no ``[evals]`` extra. The neutral request (Messages-API shaped) is converted to Ollama's chat
format and the reply back; the runner, graders and report are unchanged. Thinking is kept in the
response for the transcript but never sent back (decision 5); a request with ``thinking`` False
sends ``think: false`` (spec 004 amendment B). Ollama's tool messages have no
error flag, so a failed tool call reaches the model as its error text only. Tool-call ids are
assigned here as ``ollama-<turn>-<i>`` so transcripts stay deterministic, even though Ollama now
sends its own.
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from weather_pricer_mcp.evals.errors import EvalConfigError, EvalModelError
from weather_pricer_mcp.evals.model import ModelRequest, ModelResponse
from weather_pricer_mcp.ollama_url import DEFAULT_OLLAMA_URL as DEFAULT_OLLAMA_URL  # re-export

OLLAMA_TEMPERATURE = 0
"""Spec 003 decision 3: greedy sampling plus a fixed seed, for repeatable local runs."""

# Run defaults for the evals and agent commands (moved from ``evals/__main__.py``, spec 006).
DEFAULT_SEED = 42
"""Spec 003 decision 3."""
DEFAULT_NUM_CTX = 32768
"""Spec 003 decision 6: the default context is too short for the tool results."""
DEFAULT_REQUEST_TIMEOUT_S = 1800
"""Spec 003 decision 7: a turn took up to 686 s on the owner's CPU."""
OLLAMA_PREFLIGHT_TIMEOUT_S = 30.0
OLLAMA_EFFORT = "n/a (ollama)"
"""Ollama has no effort setting; recorded instead of the unused ``--effort``."""


@dataclass(frozen=True)
class OllamaInfo:
    """What the preflight learned, recorded in the run's metadata.

    Attributes:
        version: The Ollama server version (``/api/version``).
        digest: The pulled model's digest (``/api/tags``; decision 8).
    """

    version: str
    digest: str


def _text_of(content: Any) -> str:
    """A message's text: the string itself, or its ``text`` blocks joined."""
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if b.get("type") == "text")


def _messages(req: ModelRequest) -> list[dict[str, Any]]:
    """The neutral conversation as Ollama chat messages (system first).

    Raises:
        EvalModelError: A tool result answers no earlier tool call (a runner bug).
    """
    out: list[dict[str, Any]] = [{"role": "system", "content": req.system}]
    tool_names: dict[str, str] = {}
    for message in req.messages:
        content = message["content"]
        blocks = content if isinstance(content, list) else []
        if message["role"] == "assistant":
            uses = [b for b in blocks if b.get("type") == "tool_use"]
            for use in uses:
                tool_names[str(use["id"])] = str(use["name"])
            assistant: dict[str, Any] = {"role": "assistant", "content": _text_of(content)}
            if uses:
                assistant["tool_calls"] = [
                    {"function": {"name": u["name"], "arguments": u.get("input") or {}}}
                    for u in uses
                ]
            out.append(assistant)
            continue
        results = [b for b in blocks if b.get("type") == "tool_result"]
        if not results:
            out.append({"role": "user", "content": _text_of(content)})
            continue
        for result in results:
            use_id = str(result.get("tool_use_id"))
            if use_id not in tool_names:
                raise EvalModelError(f"tool result {use_id!r} answers no earlier tool call")
            out.append(
                {
                    "role": "tool",
                    "tool_name": tool_names[use_id],
                    "content": _text_of(result.get("content", "")),
                }
            )
    return out


def build_chat_body(req: ModelRequest, *, seed: int, num_ctx: int) -> dict[str, Any]:
    """The ``/api/chat`` body for ``req`` (pure).

    Args:
        req: The neutral request. ``effort`` is not sent: Ollama has no effort.
            ``output_schema``, when given, is sent as ``format`` (spec 004 decision 3: the
            agent's plan step); requests without one, such as the tool loop's, send none.
        seed: The sampling seed (decision 3).
        num_ctx: The context window in tokens, sent explicitly (decision 6).

    Returns:
        The body: system first, tools in function form, no streaming, options with
        ``num_predict``, ``num_ctx``, ``temperature`` 0 and the seed, ``format`` when there is a
        schema, and ``think: false`` only when ``req.thinking`` is False. Earlier thinking is
        never sent back.
    """
    body: dict[str, Any] = {"model": req.model, "messages": _messages(req)}
    if req.tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["input_schema"],
                },
            }
            for t in req.tools
        ]
    if req.output_schema is not None:
        body["format"] = req.output_schema
    if not req.thinking:
        body["think"] = False
    body["stream"] = False
    body["options"] = {
        "num_predict": req.max_tokens,
        "num_ctx": num_ctx,
        "temperature": OLLAMA_TEMPERATURE,
        "seed": seed,
    }
    return body


def parse_chat_response(body: dict[str, Any], *, turn: int) -> ModelResponse:
    """The neutral response for an ``/api/chat`` reply (pure).

    Args:
        body: The reply's JSON.
        turn: The 1-based turn number, used in the tool-call ids ``ollama-<turn>-<i>``.

    Returns:
        Thinking (if any), text (if not empty) and ``tool_use`` blocks with the arguments
        unchanged; ``tool_use`` when there are calls, ``max_tokens`` when cut off, else
        ``end_turn``; token counts from ``prompt_eval_count``/``eval_count`` (0 when absent).
    """
    message = body.get("message") or {}
    content: list[dict[str, Any]] = []
    if message.get("thinking"):
        content.append({"type": "thinking", "thinking": message["thinking"]})
    if message.get("content"):
        content.append({"type": "text", "text": message["content"]})
    calls = message.get("tool_calls") or []
    for i, call in enumerate(calls):
        function = call.get("function") or {}
        content.append(
            {
                "type": "tool_use",
                "id": f"ollama-{turn}-{i}",
                "name": function.get("name", ""),
                "input": function.get("arguments"),
            }
        )
    if calls:
        stop_reason = "tool_use"
    elif body.get("done_reason") == "length":
        stop_reason = "max_tokens"
    else:
        stop_reason = "end_turn"
    return ModelResponse(
        stop_reason=stop_reason,
        content=content,
        input_tokens=int(body.get("prompt_eval_count") or 0),
        output_tokens=int(body.get("eval_count") or 0),
    )


def _error_text(response: httpx.Response) -> str:
    """Ollama's ``error`` text, or the raw body when it is not the usual JSON."""
    try:
        return str(response.json()["error"])
    except (ValueError, KeyError, TypeError):
        return response.text


class OllamaModelClient:
    """A `ModelClient` for a model served by Ollama; no retries."""

    def __init__(
        self,
        base_url: str,
        *,
        seed: int,
        num_ctx: int,
        timeout_s: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Creates the client.

        Args:
            base_url: The Ollama server, e.g. ``http://localhost:11434``.
            seed: The sampling seed sent with every request.
            num_ctx: The context window sent with every request.
            timeout_s: The per-request timeout in seconds (``--request-timeout``).
            transport: An httpx transport (tests pass a mock).
        """
        self._base_url = base_url.rstrip("/")
        self._seed = seed
        self._num_ctx = num_ctx
        self._timeout_s = timeout_s
        self._transport = transport

    @property
    def options(self) -> dict[str, Any]:
        """The options sent with every request except ``num_predict``, for the run's metadata."""
        return {"num_ctx": self._num_ctx, "temperature": OLLAMA_TEMPERATURE, "seed": self._seed}

    async def create(self, req: ModelRequest) -> ModelResponse:
        """Sends ``req`` to ``/api/chat``.

        Args:
            req: The request.

        Returns:
            The response.

        Raises:
            EvalModelError: A non-2xx reply (with its status and Ollama's error text), a lost
                connection (naming the URL) or a timeout (naming ``--request-timeout``).
        """
        turn = sum(1 for m in req.messages if m.get("role") == "assistant") + 1
        body = build_chat_body(req, seed=self._seed, num_ctx=self._num_ctx)
        url = f"{self._base_url}/api/chat"
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=httpx.Timeout(self._timeout_s)
            ) as client:
                response = await client.post(url, json=body)
        except httpx.TimeoutException as e:
            raise EvalModelError(
                f"Ollama did not answer within {self._timeout_s:g} s at {url}; "
                "raise --request-timeout"
            ) from e
        except httpx.TransportError as e:
            raise EvalModelError(f"cannot reach Ollama at {url}: {e}") from e
        if response.is_error:
            raise EvalModelError(
                f"Ollama returned {response.status_code} for {url}: {_error_text(response)}"
            )
        try:
            reply = response.json()
        except ValueError as e:
            raise EvalModelError(f"Ollama sent a reply that is not JSON from {url}: {e}") from e
        if not isinstance(reply, dict):
            raise EvalModelError(f"Ollama sent a reply that is not a JSON object from {url}")
        return parse_chat_response(reply, turn=turn)


def _model_names(tag: dict[str, Any]) -> set[str]:
    return {str(tag[k]) for k in ("name", "model") if k in tag}


def _json_object(response: httpx.Response, path: str) -> dict[str, Any]:
    """A preflight reply's JSON object.

    Raises:
        EvalConfigError: The reply is not a JSON object, naming ``path``.
    """
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise EvalConfigError(f"Ollama sent an unexpected reply for {path}: {response.text[:200]}")
    return body


def _tag_list(response: httpx.Response) -> list[dict[str, Any]]:
    """The model entries of an ``/api/tags`` reply.

    Raises:
        EvalConfigError: The reply does not hold a list of model objects.
    """
    models = _json_object(response, "/api/tags").get("models", [])
    if not isinstance(models, list) or not all(isinstance(m, dict) for m in models):
        raise EvalConfigError("Ollama sent an unexpected reply for /api/tags: no list of models")
    return models


def ollama_preflight(
    base_url: str,
    model: str,
    *,
    timeout_s: float,
    transport: httpx.BaseTransport | None = None,
) -> OllamaInfo:
    """Checks the server, the model and its tool support before any case runs.

    Args:
        base_url: The Ollama server.
        model: The model name, e.g. ``qwen3.5:4b``; an untagged name matches ``<name>:latest``.
        timeout_s: The timeout for each check.
        transport: An httpx transport (tests pass a mock).

    Returns:
        The server version and the model's digest.

    Raises:
        EvalConfigError: The server is unreachable or answers with an error, the model is not
            pulled (naming ``ollama pull <model>``), or the model lists capabilities without
            ``tools``.
    """
    base = base_url.rstrip("/")
    wanted = {model} if ":" in model else {model, f"{model}:latest"}
    try:
        with httpx.Client(
            base_url=base, transport=transport, timeout=httpx.Timeout(timeout_s)
        ) as client:
            version = client.get("/api/version")
            version.raise_for_status()
            tags = client.get("/api/tags")
            tags.raise_for_status()
            match = next((t for t in _tag_list(tags) if _model_names(t) & wanted), None)
            if match is None:
                raise EvalConfigError(
                    f"model {model!r} is not pulled on the Ollama server at {base}: "
                    f"run `ollama pull {model}`"
                )
            show = client.post("/api/show", json={"model": model})
            show.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise EvalConfigError(
            f"Ollama at {base} returned {e.response.status_code} for {e.request.url.path}: "
            f"{_error_text(e.response)}"
        ) from e
    except httpx.TransportError as e:
        raise EvalConfigError(
            f"cannot reach Ollama at {base} ({e}): is it running? (`ollama serve`)"
        ) from e
    capabilities = _json_object(show, "/api/show").get("capabilities")
    if capabilities is not None and "tools" not in capabilities:
        raise EvalConfigError(
            f"model {model!r} does not support tool calls (capabilities: "
            f"{json.dumps(capabilities)}): choose a model with tool support"
        )
    digest = match.get("digest")
    if not isinstance(digest, str) or not digest:
        raise EvalConfigError(f"Ollama at {base}: /api/tags lists {model!r} without a digest")
    return OllamaInfo(
        version=str(_json_object(version, "/api/version").get("version", "")), digest=digest
    )
