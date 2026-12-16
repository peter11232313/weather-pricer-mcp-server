"""Shared helpers for the spec 003 tests: a fake Ollama behind `httpx.MockTransport`.

It answers GET /api/version, GET /api/tags and POST /api/show from the recorded fixtures in
tests/fixtures/ollama/, and POST /api/chat from a script. `Router` and `route_httpx` send every
httpx client to it and to a fake pricer (moved from the spec 003 CLI test, spec 006). No network.
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

import httpx
import pytest

from eval_support import fixture_body

OLLAMA_URL = "http://ollama.test:11434"
PRICER_URL = "http://pricer.test:8080"
MODEL = "qwen3.5:4b"
VERSION = "0.40.21"
DIGEST = "d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04"

# A scripted reply: (status, JSON body), or an httpx transport error class raised for the request.
Reply = tuple[int, Any] | type[httpx.TransportError]


def ollama_body(name: str) -> Any:
    """The body of tests/fixtures/ollama/<name>.json (a fresh copy each call)."""
    return fixture_body(f"ollama/{name}")


def chat_reply(
    content: str = "",
    tool_calls: Sequence[dict[str, Any]] = (),
    *,
    thinking: str | None = None,
    done_reason: str = "stop",
    prompt_eval_count: int = 100,
    eval_count: int = 20,
) -> dict[str, Any]:
    """An /api/chat response body in the recorded shape (from chat_response_turn2.json)."""
    body: dict[str, Any] = ollama_body("chat_response_turn2")
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if thinking is not None:
        message["thinking"] = thinking
    if tool_calls:
        message["tool_calls"] = list(tool_calls)
    body["message"] = message
    body["done_reason"] = done_reason
    body["prompt_eval_count"] = prompt_eval_count
    body["eval_count"] = eval_count
    return body


def tool_call_reply(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """An /api/chat response body with one tool call and empty content."""
    return chat_reply(tool_calls=[{"function": {"name": name, "arguments": arguments}}])


class FakeOllama:
    """Ollama as an `httpx.MockTransport` handler; records every request it sees."""

    def __init__(
        self,
        chat: Sequence[Reply] = (),
        *,
        tags: Any = None,
        show: Any = None,
        unreachable: bool = False,
    ) -> None:
        self._chat = list(chat)
        self.tags = ollama_body("tags") if tags is None else tags
        self.show = ollama_body("show") if show is None else show
        self.unreachable = unreachable
        self.requests: list[httpx.Request] = []

    @property
    def chat_bodies(self) -> list[Any]:
        """The JSON bodies of the /api/chat requests, in order."""
        return [json.loads(r.content) for r in self.requests if r.url.path == "/api/chat"]

    @property
    def transport(self) -> httpx.MockTransport:
        """A transport for ``transport=`` arguments."""
        return httpx.MockTransport(self.handler)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.unreachable:
            raise httpx.ConnectError("connection refused", request=request)
        path = request.url.path
        reply: Reply
        if path == "/api/version":
            reply = (200, ollama_body("version"))
        elif path == "/api/tags":
            reply = (200, self.tags)
        elif path == "/api/show":
            reply = (200, self.show)
        elif path == "/api/chat":
            if not self._chat:
                raise AssertionError("fake Ollama: chat script exhausted")
            reply = self._chat.pop(0)
        else:
            return httpx.Response(404, json={"error": f"no route {path}"})
        if isinstance(reply, tuple):
            status, body = reply
            return httpx.Response(status, json=body)
        raise reply(f"fake {reply.__name__}", request=request)


def timeout_of(request: httpx.Request) -> dict[str, float | None]:
    """The httpx timeouts a request was sent with (``connect``, ``read``, ``write``, ``pool``)."""
    timeouts: dict[str, float | None] = request.extensions["timeout"]
    return timeouts


AWS_VARS = ("AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY", "AWS_SESSION_TOKEN")
"""AWS credential variables a local run must not need (cleared by the CLI tests)."""


class Router:
    """Routes /api/* to a fake Ollama and the rest to a fake pricer; records every request."""

    def __init__(self, ollama: FakeOllama, *, pricer_up: bool = False) -> None:
        self.ollama = ollama
        self.pricer_up = pricer_up
        self.requests: list[httpx.Request] = []

    @property
    def pricer_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if not r.url.path.startswith("/api/")]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.startswith("/api/"):
            return self.ollama.handler(request)
        if self.pricer_up and request.url.path == "/cities":
            return httpx.Response(200, json=fixture_body("cities"))
        raise httpx.ConnectError("connection refused", request=request)


def route_httpx(monkeypatch: pytest.MonkeyPatch, router: Router) -> None:
    """Gives every httpx client without an explicit transport the router's MockTransport."""
    transport = httpx.MockTransport(router.handler)

    def patched(original: Callable[..., None]) -> Callable[..., None]:
        def init(self: Any, *args: Any, **kwargs: Any) -> None:
            if kwargs.get("transport") is None:
                kwargs["transport"] = transport
            original(self, *args, **kwargs)

        return init

    monkeypatch.setattr(httpx.Client, "__init__", patched(httpx.Client.__init__))
    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched(httpx.AsyncClient.__init__))
