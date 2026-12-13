"""Spec 002 AC "Bedrock client, offline": request params, the wire body, preflight, refusals.

No AWS call: the SDK's HTTP client is an ``httpx2.AsyncClient`` on a ``MockTransport``, with fake
static credentials (SigV4 signing is local). Preflight tests isolate the AWS environment.
"""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest

from eval_support import JUDGE_ID, MODEL_ID
from weather_pricer_mcp.evals.bedrock import (
    BedrockModelClient,
    bedrock_preflight,
    build_message_params,
)
from weather_pricer_mcp.evals.errors import EvalConfigError
from weather_pricer_mcp.evals.model import ModelRequest

REGION = "eu-west-1"
SAMPLING = ("temperature", "top_p", "top_k")
MESSAGES: list[dict[str, Any]] = [{"role": "user", "content": "Price London January."}]
TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_cities",
        "description": "List the cities.",
        "input_schema": {"type": "object", "properties": {}},
    }
]
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
    "required": ["score", "reason"],
    "additionalProperties": False,
}
AWS_VARS = (
    "AWS_PROFILE",
    "AWS_DEFAULT_PROFILE",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_BEARER_TOKEN_BEDROCK",
    "ANTHROPIC_AWS_API_KEY",
    "AWS_REGION",
    "AWS_DEFAULT_REGION",
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    "AWS_WEB_IDENTITY_TOKEN_FILE",
    "AWS_ROLE_ARN",
)


def _request(effort: str = "medium", schema: dict[str, Any] | None = None) -> ModelRequest:
    return ModelRequest(
        model=MODEL_ID,
        max_tokens=4096,
        system="You price weather contracts.",
        messages=MESSAGES,
        tools=TOOLS,
        effort=effort,
        output_schema=schema,
    )


def _message_json(stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_01",
        "type": "message",
        "role": "assistant",
        "model": MODEL_ID,
        "content": [
            {"type": "thinking", "thinking": "Check the cities.", "signature": "sig-abc"},
            {"type": "text", "text": "Let me look."},
            {"type": "tool_use", "id": "toolu_01", "name": "list_cities", "input": {}},
        ],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 321, "output_tokens": 45},
    }


def _client(
    seen: list[httpx2.Request], body: dict[str, Any]
) -> tuple[BedrockModelClient, Callable[[], dict[str, Any]]]:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=body)

    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    client = BedrockModelClient(
        REGION,
        http_client=http_client,
        aws_access_key="AKIDEXAMPLEFAKE",
        aws_secret_key="fake-secret-for-tests",
    )
    return client, lambda: json.loads(seen[-1].content)


# --- build_message_params (pure) -------------------------------------------------------------


def test_build_message_params_adaptive_thinking_explicit_effort_no_sampling() -> None:
    params = build_message_params(_request(effort="medium"))

    assert params["model"] == MODEL_ID
    assert params["max_tokens"] == 4096
    assert params["system"] == "You price weather contracts."
    assert params["messages"] == MESSAGES
    assert params["tools"] == TOOLS
    assert params["thinking"] == {"type": "adaptive"}
    assert params["output_config"] == {"effort": "medium"}
    for name in SAMPLING:
        assert name not in params, name


def test_build_message_params_schema_goes_in_output_config_format() -> None:
    params = build_message_params(_request(effort="high", schema=SCHEMA))

    assert params["output_config"] == {
        "effort": "high",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    assert "tool_choice" not in params
    for name in SAMPLING:
        assert name not in params, name


def test_build_message_params_ignores_thinking_false() -> None:
    # Spec 004 Amendment B: the plan's thinking=False is for Ollama; Claude keeps adaptive.
    default = _request()
    off = ModelRequest(
        model=default.model,
        max_tokens=default.max_tokens,
        system=default.system,
        messages=default.messages,
        tools=default.tools,
        effort=default.effort,
        output_schema=default.output_schema,
        thinking=False,
    )

    params = build_message_params(off)

    assert params == build_message_params(default)
    assert params["thinking"] == {"type": "adaptive"}


# --- the wire body through the SDK -----------------------------------------------------------


@pytest.mark.anyio
async def test_bedrock_client_wire_body_has_prefixed_model_effort_thinking_no_sampling() -> None:
    seen: list[httpx2.Request] = []
    client, body = _client(seen, _message_json())

    await client.create(_request(effort="medium"))

    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert request.url.host == f"bedrock-mantle.{REGION}.api.aws"
    assert request.url.path.endswith("/v1/messages")
    assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256")
    wire = body()
    assert wire["model"] == "anthropic.claude-sonnet-5-5"
    assert wire["model"].startswith("anthropic.")
    assert wire["thinking"] == {"type": "adaptive"}
    assert wire["output_config"] == {"effort": "medium"}
    assert wire["messages"] == MESSAGES
    assert wire["tools"] == TOOLS
    for name in SAMPLING:
        assert name not in wire, name


@pytest.mark.anyio
async def test_bedrock_client_judge_wire_body_has_high_effort_and_json_schema_format() -> None:
    seen: list[httpx2.Request] = []
    client, body = _client(seen, _message_json())
    req = ModelRequest(
        model=JUDGE_ID,
        max_tokens=2048,
        system="Grade the answer.",
        messages=MESSAGES,
        tools=[],
        effort="high",
        output_schema=SCHEMA,
    )

    await client.create(req)

    wire = body()
    assert wire["model"] == "anthropic.claude-opus-5-5"
    assert wire["output_config"] == {
        "effort": "high",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    for name in (*SAMPLING, "tool_choice"):
        assert name not in wire, name


@pytest.mark.anyio
async def test_bedrock_client_response_keeps_raw_blocks_and_tokens() -> None:
    client, _ = _client([], _message_json(stop_reason="tool_use"))

    response = await client.create(_request())

    assert response.stop_reason == "tool_use"
    assert response.content == _message_json()["content"]
    assert response.input_tokens == 321
    assert response.output_tokens == 45


@pytest.mark.anyio
async def test_bedrock_client_refusal_stop_reason_is_returned_not_raised() -> None:
    client, _ = _client([], _message_json(stop_reason="refusal"))

    response = await client.create(_request())

    assert response.stop_reason == "refusal"


# --- CLI defaults ----------------------------------------------------------------------------


def test_cli_default_model_ids_are_anthropic_prefixed_sonnet_and_opus() -> None:
    from weather_pricer_mcp.evals.__main__ import DEFAULT_JUDGE, DEFAULT_MODEL

    assert DEFAULT_MODEL == "anthropic.claude-sonnet-5-5"
    assert DEFAULT_JUDGE == "anthropic.claude-opus-5-5"


# --- preflight -------------------------------------------------------------------------------


@pytest.fixture
def aws_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., dict[str, str]]:
    """Isolates the AWS environment; call it with the variables a test wants set."""
    config = tmp_path / "aws_config"
    credentials = tmp_path / "aws_credentials"
    config.write_text("", encoding="utf-8")
    credentials.write_text("", encoding="utf-8")
    for name in AWS_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(credentials))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")

    def set_env(**values: str) -> dict[str, str]:
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        return dict(os.environ)

    return set_env


def test_preflight_region_and_static_keys_returns_settings(
    aws_env: Callable[..., dict[str, str]],
) -> None:
    env = aws_env(
        AWS_REGION=REGION, AWS_ACCESS_KEY_ID="AKIDEXAMPLEFAKE", AWS_SECRET_ACCESS_KEY="fake"
    )

    settings = bedrock_preflight(env)

    assert settings.region == REGION


def test_preflight_bedrock_api_key_counts_as_credentials(
    aws_env: Callable[..., dict[str, str]],
) -> None:
    env = aws_env(AWS_REGION=REGION, AWS_BEARER_TOKEN_BEDROCK="fake-bedrock-api-key")

    assert bedrock_preflight(env).region == REGION


def test_preflight_profile_from_shared_credentials_file_counts(
    aws_env: Callable[..., dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "aws_credentials").write_text(
        "[evals]\naws_access_key_id = AKIDEXAMPLEFAKE\naws_secret_access_key = fake\n",
        encoding="utf-8",
    )
    env = aws_env(AWS_REGION=REGION, AWS_PROFILE="evals")

    assert bedrock_preflight(env).region == REGION


def test_preflight_missing_region_raises_naming_aws_region(
    aws_env: Callable[..., dict[str, str]],
) -> None:
    env = aws_env(AWS_ACCESS_KEY_ID="AKIDEXAMPLEFAKE", AWS_SECRET_ACCESS_KEY="fake")

    with pytest.raises(EvalConfigError, match="AWS_REGION"):
        bedrock_preflight(env)


def test_preflight_missing_credentials_raises_naming_the_credential_chain(
    aws_env: Callable[..., dict[str, str]],
) -> None:
    env = aws_env(AWS_REGION=REGION)

    with pytest.raises(EvalConfigError, match="(?i)credentials"):
        bedrock_preflight(env)


def test_preflight_unknown_profile_raises_naming_it(
    aws_env: Callable[..., dict[str, str]],
) -> None:
    env = aws_env(AWS_REGION=REGION, AWS_PROFILE="no-such-profile")

    with pytest.raises(EvalConfigError, match="no-such-profile"):
        bedrock_preflight(env)


def test_cli_run_without_region_fails_before_any_case_runs(
    aws_env: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from weather_pricer_mcp.evals.__main__ import main

    aws_env(AWS_ACCESS_KEY_ID="AKIDEXAMPLEFAKE", AWS_SECRET_ACCESS_KEY="fake")
    monkeypatch.setenv("PRICER_URL", "http://127.0.0.1:9")
    cases = tmp_path / "cases.jsonl"
    cases.write_text(
        json.dumps(
            {
                "id": "c1",
                "category": "tool_use",
                "question": "Which cities can you price?",
                "expect_tools": [{"name": "list_cities", "args": {}}],
                "forbid_tools": [],
                "must_mention": ["london"],
                "must_not": [],
                "rubric": "Names London and its data range.",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "results"

    code = main(["run", "--cases", str(cases), "--out", str(out), "--repeats", "1"])

    assert code != 0
    assert "AWS_REGION" in capsys.readouterr().err
    assert not out.exists() or not any(out.iterdir())
