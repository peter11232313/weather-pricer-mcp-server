"""Spec 003: the Ollama model client (conversion, errors) and the Ollama preflight.

Offline: Ollama is `FakeOllama` behind `httpx.MockTransport`, answering from the recorded
fixtures in tests/fixtures/ollama/. The new API is imported inside each test so that, before it
exists, each test fails on its own instead of the whole module failing to collect.
"""

import json
from typing import Any

import httpx
import pytest

from eval_support import PRICE_TOOL_ARGS, SPEC_QUESTION
from ollama_support import (
    MODEL,
    OLLAMA_URL,
    VERSION,
    FakeOllama,
    chat_reply,
    ollama_body,
    timeout_of,
)
from weather_pricer_mcp.evals.model import ModelRequest

SYSTEM = "Price weather derivatives with the pricer's tools; quote numbers as returned."
TOOL_RESULT_TEXT = '{"city": "london", "currency": "GBP", "burn": {"expectedPayoffGbp": 460.55}}'
THINKING = "Need the pricer for the burn price."
TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_cities",
        "description": "Lists the cities the pricer has data for.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "price_contract",
        "description": "Prices an HDD option with burn analysis.",
        "input_schema": {
            "type": "object",
            "properties": {"city": {"type": "string"}, "strike_hdd_deg_c": {"type": "number"}},
            "required": ["city", "strike_hdd_deg_c"],
        },
    },
]


def _request(messages: list[dict[str, Any]], **overrides: Any) -> ModelRequest:
    values: dict[str, Any] = {
        "model": MODEL,
        "max_tokens": 16000,
        "system": SYSTEM,
        "messages": messages,
        "tools": TOOLS,
        "effort": "medium",
    }
    return ModelRequest(**{**values, **overrides})


def _second_turn_request(**overrides: Any) -> ModelRequest:
    """The spec 002 runner's second-turn request: question, assistant turn, one tool result."""
    return _request(
        [
            {"role": "user", "content": SPEC_QUESTION},
            {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": THINKING},
                    {"type": "text", "text": "Let me price it."},
                    {
                        "type": "tool_use",
                        "id": "ollama-1-0",
                        "name": "price_contract",
                        "input": PRICE_TOOL_ARGS,
                    },
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "ollama-1-0",
                        "content": TOOL_RESULT_TEXT,
                    }
                ],
            },
        ],
        **overrides,
    )


def _two_call_turn1() -> dict[str, Any]:
    """The recorded turn-1 response (one call, ids from Ollama) with a second call added."""
    body: dict[str, Any] = ollama_body("chat_response_turn1")
    body["message"]["tool_calls"].append(
        {"id": "call_second", "function": {"index": 1, "name": "list_cities", "arguments": {}}}
    )
    return body


def _client(fake: FakeOllama, **overrides: Any) -> Any:
    from weather_pricer_mcp.evals.ollama import OllamaModelClient

    values: dict[str, Any] = {"seed": 42, "num_ctx": 32768, "timeout_s": 1800.0}
    return OllamaModelClient(OLLAMA_URL, **{**values, **overrides}, transport=fake.transport)


# --- constants ------------------------------------------------------------------------------


def test_ollama_constants_temperature_0_and_default_url_localhost() -> None:
    from weather_pricer_mcp.evals.ollama import DEFAULT_OLLAMA_URL, OLLAMA_TEMPERATURE

    assert OLLAMA_TEMPERATURE == 0
    assert DEFAULT_OLLAMA_URL == "http://localhost:11434"


# --- conversion, request --------------------------------------------------------------------


def test_build_chat_body_second_turn_equals_the_committed_fixture() -> None:
    from weather_pricer_mcp.evals.ollama import build_chat_body

    body = build_chat_body(_second_turn_request(), seed=42, num_ctx=32768)

    assert body == ollama_body("chat_request_turn2")


def test_build_chat_body_has_no_effort_format_or_thinking() -> None:
    from weather_pricer_mcp.evals.ollama import build_chat_body

    req = _second_turn_request()

    body = build_chat_body(req, seed=42, num_ctx=32768)

    assert "effort" not in body
    assert "format" not in body
    assert "effort" not in body["options"]
    assert THINKING not in json.dumps(body)
    assert all("thinking" not in m for m in body["messages"])


def test_build_chat_body_with_output_schema_sends_it_as_format() -> None:
    # Spec 004 decision 3: the plan's JSON schema reaches Ollama as `format`.
    from weather_pricer_mcp.evals.ollama import build_chat_body

    schema: dict[str, Any] = {
        "type": "object",
        "properties": {"city": {"type": ["string", "null"]}},
        "required": ["city"],
        "additionalProperties": False,
    }
    without = build_chat_body(_second_turn_request(), seed=42, num_ctx=32768)

    body = build_chat_body(_second_turn_request(output_schema=schema), seed=42, num_ctx=32768)

    assert body["format"] == schema
    assert {k: v for k, v in body.items() if k != "format"} == without
    assert "effort" not in body
    assert "effort" not in body["options"]


def test_build_chat_body_thinking_false_sends_think_false() -> None:
    # Spec 004 Amendment B: the plan call turns the model's thinking off.
    from weather_pricer_mcp.evals.ollama import build_chat_body

    default = build_chat_body(_second_turn_request(), seed=42, num_ctx=32768)

    body = build_chat_body(_second_turn_request(thinking=False), seed=42, num_ctx=32768)

    assert body["think"] is False
    assert {k: v for k, v in body.items() if k != "think"} == default


@pytest.mark.parametrize(
    "schema",
    [None, {"type": "object", "properties": {}, "additionalProperties": False}],
    ids=["no-schema", "schema"],
)
def test_build_chat_body_default_sends_no_think_key(schema: dict[str, Any] | None) -> None:
    from weather_pricer_mcp.evals.ollama import build_chat_body

    req = _second_turn_request(output_schema=schema)

    body = build_chat_body(req, seed=42, num_ctx=32768)

    assert req.thinking is True  # the default
    assert "think" not in body


@pytest.mark.parametrize(("seed", "num_ctx", "max_tokens"), [(42, 32768, 16000), (7, 8192, 512)])
def test_build_chat_body_options_carry_max_tokens_num_ctx_temperature_0_and_seed(
    seed: int, num_ctx: int, max_tokens: int
) -> None:
    from weather_pricer_mcp.evals.ollama import build_chat_body

    body = build_chat_body(_second_turn_request(max_tokens=max_tokens), seed=seed, num_ctx=num_ctx)

    assert body["options"] == {
        "num_predict": max_tokens,
        "num_ctx": num_ctx,
        "temperature": 0,
        "seed": seed,
    }
    assert body["stream"] is False


def test_build_chat_body_two_tool_results_become_tool_messages_in_order_named_by_id() -> None:
    from weather_pricer_mcp.evals.ollama import build_chat_body

    req = _request(
        [
            {"role": "user", "content": "q"},
            {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": "ollama-1-0", "name": "list_cities", "input": {}},
                    {
                        "type": "tool_use",
                        "id": "ollama-1-1",
                        "name": "price_contract",
                        "input": {"city": "london"},
                    },
                ],
            },
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "ollama-1-0", "content": "cities"},
                    {
                        "type": "tool_result",
                        "tool_use_id": "ollama-1-1",
                        "content": "error: 404",
                        "is_error": True,
                    },
                ],
            },
        ]
    )

    body = build_chat_body(req, seed=42, num_ctx=32768)

    assert body["messages"][2] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"function": {"name": "list_cities", "arguments": {}}},
            {"function": {"name": "price_contract", "arguments": {"city": "london"}}},
        ],
    }
    assert body["messages"][3:] == [
        {"role": "tool", "tool_name": "list_cities", "content": "cities"},
        {"role": "tool", "tool_name": "price_contract", "content": "error: 404"},
    ]


# --- conversion, response -------------------------------------------------------------------


def test_parse_chat_response_two_tool_calls_empty_content_gives_tool_use_with_ollama_ids() -> None:
    from weather_pricer_mcp.evals.ollama import parse_chat_response

    body = _two_call_turn1()
    body["message"]["content"] = ""

    response = parse_chat_response(body, turn=1)

    assert response.stop_reason == "tool_use"
    uses = [b for b in response.content if b["type"] == "tool_use"]
    assert [(b["id"], b["name"]) for b in uses] == [
        ("ollama-1-0", "price_contract"),
        ("ollama-1-1", "list_cities"),
    ]
    recorded = ollama_body("chat_response_turn1")["message"]["tool_calls"][0]["function"]
    assert uses[0]["input"] == recorded["arguments"]  # unchanged: the server validates
    assert type(uses[0]["input"]["strike_hdd_deg_c"]) is int
    assert uses[1]["input"] == {}
    assert not [b for b in response.content if b["type"] == "text"]
    assert (response.input_tokens, response.output_tokens) == (2423, 738)


def test_parse_chat_response_ids_use_the_turn_number() -> None:
    from weather_pricer_mcp.evals.ollama import parse_chat_response

    response = parse_chat_response(_two_call_turn1(), turn=3)

    ids = [b["id"] for b in response.content if b["type"] == "tool_use"]
    assert ids == ["ollama-3-0", "ollama-3-1"]


def test_parse_chat_response_final_answer_is_one_text_block_end_turn() -> None:
    from weather_pricer_mcp.evals.ollama import parse_chat_response

    body = ollama_body("chat_response_turn2")

    response = parse_chat_response(body, turn=2)

    assert response.stop_reason == "end_turn"
    texts = [b for b in response.content if b["type"] == "text"]
    assert texts == [{"type": "text", "text": body["message"]["content"]}]
    assert not [b for b in response.content if b["type"] == "tool_use"]
    assert (response.input_tokens, response.output_tokens) == (8600, 507)


def test_parse_chat_response_done_reason_length_without_tool_calls_gives_max_tokens() -> None:
    from weather_pricer_mcp.evals.ollama import parse_chat_response

    response = parse_chat_response(chat_reply("The burn price is", done_reason="length"), turn=1)

    assert response.stop_reason == "max_tokens"


def test_parse_chat_response_thinking_becomes_a_thinking_block() -> None:
    from weather_pricer_mcp.evals.ollama import parse_chat_response

    body = ollama_body("chat_response_turn1")

    response = parse_chat_response(body, turn=1)

    thinking = [b for b in response.content if b["type"] == "thinking"]
    assert len(thinking) == 1
    assert thinking[0]["thinking"] == body["message"]["thinking"]


def test_parse_chat_response_missing_token_counts_are_0() -> None:
    from weather_pricer_mcp.evals.ollama import parse_chat_response

    body = chat_reply("Done.")
    del body["prompt_eval_count"]
    del body["eval_count"]

    response = parse_chat_response(body, turn=1)

    assert (response.input_tokens, response.output_tokens) == (0, 0)


def test_next_turn_request_carries_text_and_tool_calls_but_not_thinking() -> None:
    from weather_pricer_mcp.evals.ollama import build_chat_body, parse_chat_response

    turn1 = ollama_body("chat_response_turn1")
    turn1["message"]["content"] = "Let me price it."
    response = parse_chat_response(turn1, turn=1)
    req = _request(
        [
            {"role": "user", "content": SPEC_QUESTION},
            {"role": "assistant", "content": response.content},
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "ollama-1-0", "content": "result"}
                ],
            },
        ]
    )

    body = build_chat_body(req, seed=42, num_ctx=32768)

    recorded = turn1["message"]["tool_calls"][0]["function"]
    assert body["messages"][2] == {
        "role": "assistant",
        "content": "Let me price it.",
        "tool_calls": [
            {"function": {"name": "price_contract", "arguments": recorded["arguments"]}}
        ],
    }
    assert turn1["message"]["thinking"] not in json.dumps(body)


# --- the client over HTTP -------------------------------------------------------------------


@pytest.mark.anyio
async def test_ollama_client_posts_the_built_body_to_api_chat() -> None:
    from weather_pricer_mcp.evals.ollama import build_chat_body

    fake = FakeOllama(chat=[(200, ollama_body("chat_response_turn2"))])
    req = _second_turn_request()

    await _client(fake).create(req)

    (sent,) = fake.requests
    assert sent.method == "POST"
    assert str(sent.url) == f"{OLLAMA_URL}/api/chat"
    assert fake.chat_bodies == [build_chat_body(req, seed=42, num_ctx=32768)]


@pytest.mark.anyio
async def test_ollama_client_turn_number_is_assistant_messages_plus_1() -> None:
    fake = FakeOllama(chat=[(200, _two_call_turn1())])

    response = await _client(fake).create(_second_turn_request())  # one assistant message

    ids = [b["id"] for b in response.content if b["type"] == "tool_use"]
    assert ids == ["ollama-2-0", "ollama-2-1"]


@pytest.mark.anyio
async def test_ollama_client_first_turn_ids_are_ollama_1_i() -> None:
    fake = FakeOllama(chat=[(200, _two_call_turn1())])

    response = await _client(fake).create(_request([{"role": "user", "content": "q"}]))

    ids = [b["id"] for b in response.content if b["type"] == "tool_use"]
    assert ids == ["ollama-1-0", "ollama-1-1"]


@pytest.mark.anyio
async def test_ollama_client_request_timeout_is_the_read_timeout() -> None:
    fake = FakeOllama(chat=[(200, ollama_body("chat_response_turn2"))])

    await _client(fake, timeout_s=1800.0).create(_second_turn_request())

    assert timeout_of(fake.requests[0])["read"] == 1800.0


# --- errors ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "body", "text"),
    [
        (404, {"error": "model 'x' not found"}, "model 'x' not found"),
        (
            400,
            ollama_body("error_context_length"),
            "the prompt is longer than the context length",
        ),
        (500, {"error": "llama runner process has terminated"}, "llama runner process"),
    ],
)
@pytest.mark.anyio
async def test_ollama_client_non_2xx_raises_eval_model_error_with_status_and_ollama_text(
    status: int, body: Any, text: str
) -> None:
    from weather_pricer_mcp.evals.errors import EvalModelError

    fake = FakeOllama(chat=[(status, body)])

    with pytest.raises(EvalModelError, match=str(status)) as raised:
        await _client(fake).create(_second_turn_request())

    assert text in str(raised.value)
    assert len(fake.requests) == 1  # never retried silently


@pytest.mark.anyio
async def test_ollama_client_connection_error_names_the_url() -> None:
    from weather_pricer_mcp.evals.errors import EvalModelError

    fake = FakeOllama(chat=[httpx.ConnectError])

    with pytest.raises(EvalModelError, match="ollama.test:11434"):
        await _client(fake).create(_second_turn_request())

    assert len(fake.requests) == 1


@pytest.mark.anyio
async def test_ollama_client_timeout_names_request_timeout() -> None:
    from weather_pricer_mcp.evals.errors import EvalModelError

    fake = FakeOllama(chat=[httpx.ReadTimeout])

    with pytest.raises(EvalModelError, match="--request-timeout"):
        await _client(fake).create(_second_turn_request())

    assert len(fake.requests) == 1


def test_eval_model_error_is_an_eval_error() -> None:
    from weather_pricer_mcp.evals.errors import EvalError, EvalModelError

    assert issubclass(EvalModelError, EvalError)


# --- preflight ------------------------------------------------------------------------------


def _preflight(fake: FakeOllama, model: str = MODEL) -> Any:
    from weather_pricer_mcp.evals.ollama import ollama_preflight

    return ollama_preflight(OLLAMA_URL, model, timeout_s=10.0, transport=fake.transport)


def test_ollama_preflight_returns_version_and_digest_from_tags() -> None:
    fake = FakeOllama()

    info = _preflight(fake)

    assert info.version == VERSION
    assert info.digest == ollama_body("tags")["models"][0]["digest"]
    assert [r.url.path for r in fake.requests] == ["/api/version", "/api/tags", "/api/show"]
    assert json.loads(fake.requests[2].content)["model"] == MODEL


def test_ollama_preflight_untagged_name_matches_latest() -> None:
    tags = ollama_body("tags")
    tags["models"][0]["name"] = "llama3.2:latest"
    tags["models"][0]["digest"] = "f" * 64

    info = _preflight(FakeOllama(tags=tags), model="llama3.2")

    assert info.digest == "f" * 64


def test_ollama_preflight_unreachable_names_the_url() -> None:
    from weather_pricer_mcp.evals.errors import EvalError

    with pytest.raises(EvalError, match="ollama.test:11434"):
        _preflight(FakeOllama(unreachable=True))


@pytest.mark.parametrize("model", ["llama3.2", "qwen3.5"])
def test_ollama_preflight_model_not_pulled_names_ollama_pull(model: str) -> None:
    # "qwen3.5" is not "qwen3.5:4b": an untagged name only matches "<name>:latest".
    from weather_pricer_mcp.evals.errors import EvalError

    fake = FakeOllama()

    with pytest.raises(EvalError, match=f"ollama pull {model}"):
        _preflight(fake, model=model)

    assert "/api/chat" not in [r.url.path for r in fake.requests]


def test_ollama_preflight_model_without_tools_capability_fails_naming_model() -> None:
    from weather_pricer_mcp.evals.errors import EvalError

    with pytest.raises(EvalError, match="tool") as raised:
        _preflight(FakeOllama(show=ollama_body("show_no_tools")))

    assert MODEL in str(raised.value)


def test_ollama_preflight_missing_capabilities_key_passes() -> None:
    show = ollama_body("show")
    del show["capabilities"]

    info = _preflight(FakeOllama(show=show))

    assert info.version == VERSION


# --- review round 1: malformed input ---------------------------------------------------------


def test_build_chat_body_tool_result_without_its_call_raises_eval_model_error() -> None:
    from weather_pricer_mcp.evals.errors import EvalModelError
    from weather_pricer_mcp.evals.ollama import build_chat_body

    req = _request(
        [
            {"role": "user", "content": "q"},
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "nobody", "content": "x"}],
            },
        ]
    )

    with pytest.raises(EvalModelError, match="nobody"):
        build_chat_body(req, seed=42, num_ctx=32768)


@pytest.mark.anyio
async def test_ollama_client_2xx_reply_that_is_not_json_raises_eval_model_error() -> None:
    from weather_pricer_mcp.evals.errors import EvalModelError

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>proxy page</html>")

    from weather_pricer_mcp.evals.ollama import OllamaModelClient

    client = OllamaModelClient(
        OLLAMA_URL, seed=42, num_ctx=32768, timeout_s=10.0, transport=httpx.MockTransport(handler)
    )

    with pytest.raises(EvalModelError, match="not JSON"):
        await client.create(_second_turn_request())


@pytest.mark.parametrize(
    "tags",
    [
        {"models": [{"name": MODEL}]},  # no digest
        {"models": "none"},  # not a list
        ["not", "an", "object"],
    ],
    ids=["no-digest", "models-not-a-list", "not-an-object"],
)
def test_ollama_preflight_malformed_tags_raises_eval_config_error_naming_api_tags(
    tags: Any,
) -> None:
    from weather_pricer_mcp.evals.errors import EvalConfigError

    with pytest.raises(EvalConfigError, match="/api/tags"):
        _preflight(FakeOllama(tags=tags))
