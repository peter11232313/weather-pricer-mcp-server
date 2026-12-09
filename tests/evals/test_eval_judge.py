"""Spec 002 AC "Judge": the fixed prompt, structured output, no sampling, and judge errors."""

from typing import Any

import pytest

from eval_support import JUDGE_ID, ScriptedModelClient, make_case
from weather_pricer_mcp.evals.judge import (
    JUDGE_PROMPT,
    JUDGE_SCHEMA,
    JudgeResult,
    build_judge_request,
    judge,
)
from weather_pricer_mcp.evals.model import ModelRequest, ModelResponse

RUBRIC = "Quotes each method's price as returned with £; notes OU is lower; no averaged price."
METHODS_TEXT = "## Burn\nBurn averages the historical payoffs.\n## OU\nA daily simulation."
ANSWER = "Burn is £460.55 and OU is £361.76, lower because of its trend."


def _request_text(req: ModelRequest) -> str:
    parts = [req.system]
    for message in req.messages:
        content = message["content"]
        if isinstance(content, str):
            parts.append(content)
        else:
            parts += [b["text"] for b in content if b.get("type") == "text"]
    return "\n".join(parts)


def _response(
    text: str, stop_reason: str = "end_turn", content: list[dict[str, Any]] | None = None
) -> ModelResponse:
    return ModelResponse(
        stop_reason=stop_reason,
        content=content
        if content is not None
        else [
            {"type": "thinking", "thinking": "Weighing the rubric.", "signature": "sig"},
            {"type": "text", "text": text},
        ],
        input_tokens=1200,
        output_tokens=80,
    )


async def _judge(*script: ModelResponse | Exception) -> tuple[JudgeResult, ScriptedModelClient]:
    client = ScriptedModelClient(script)
    case = make_case(rubric=RUBRIC)
    result = await judge(
        client, case=case, answer=ANSWER, methods_text=METHODS_TEXT, judge_id=JUDGE_ID
    )
    return result, client


# --- the request ----------------------------------------------------------------------------


def test_judge_request_has_fixed_prompt_rubric_methods_and_answer() -> None:
    req = build_judge_request(make_case(rubric=RUBRIC), ANSWER, METHODS_TEXT, JUDGE_ID)

    assert req.system == JUDGE_PROMPT
    text = _request_text(req)
    assert RUBRIC in text
    assert METHODS_TEXT in text
    assert ANSWER in text


def test_judge_prompt_is_the_same_for_every_case() -> None:
    a = build_judge_request(make_case(id="a", rubric="Rubric A."), "x", METHODS_TEXT, JUDGE_ID)
    b = build_judge_request(make_case(id="b", rubric="Rubric B."), "y", METHODS_TEXT, JUDGE_ID)

    assert a.system == b.system == JUDGE_PROMPT
    assert JUDGE_PROMPT.strip()


def test_judge_request_uses_judge_model_high_effort_schema_and_no_tools() -> None:
    req = build_judge_request(make_case(rubric=RUBRIC), ANSWER, METHODS_TEXT, JUDGE_ID)

    assert req.model == JUDGE_ID
    assert req.effort == "high"
    assert req.output_schema == JUDGE_SCHEMA
    assert req.tools == []
    assert req.max_tokens > 0


def test_judge_request_has_no_sampling_parameters() -> None:
    req = build_judge_request(make_case(rubric=RUBRIC), ANSWER, METHODS_TEXT, JUDGE_ID)

    for name in ("temperature", "top_p", "top_k"):
        assert not hasattr(req, name), name


def test_judge_schema_is_score_and_reason_only() -> None:
    assert JUDGE_SCHEMA["type"] == "object"
    assert JUDGE_SCHEMA["properties"]["score"]["type"] == "integer"
    assert JUDGE_SCHEMA["properties"]["reason"]["type"] == "string"
    assert set(JUDGE_SCHEMA["required"]) == {"score", "reason"}
    assert set(JUDGE_SCHEMA["properties"]) == {"score", "reason"}
    assert JUDGE_SCHEMA["additionalProperties"] is False


# --- parsing --------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_judge_parses_score_and_reason_and_sends_one_request() -> None:
    result, client = await _judge(_response('{"score": 5, "reason": "Quotes every price."}'))

    assert result.score == 5
    assert result.reason == "Quotes every price."
    assert result.error is None
    assert result.input_tokens == 1200
    assert result.output_tokens == 80
    assert len(client.requests) == 1
    assert client.requests[0].output_schema == JUDGE_SCHEMA
    assert client.requests[0].system == JUDGE_PROMPT


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("Score: 5. Great answer.", "JSON"),
        ('{"score": 6, "reason": "too high"}', "score"),
        ('{"score": 0, "reason": "too low"}', "score"),
        ('{"score": "5", "reason": "a string"}', "score"),
        ('{"reason": "no score"}', "score"),
        ('{"score": 4}', "reason"),
    ],
    ids=["not-json", "score-6", "score-0", "score-string", "no-score", "no-reason"],
)
async def test_judge_malformed_output_is_a_recorded_error_not_a_pass(text: str, names: str) -> None:
    result, _ = await _judge(_response(text))

    assert result.score is None
    assert result.error is not None
    assert names.lower() in result.error.lower()


@pytest.mark.anyio
async def test_judge_refusal_is_a_recorded_error() -> None:
    result, _ = await _judge(_response("", stop_reason="refusal", content=[]))

    assert result.score is None
    assert result.error is not None
    assert "refusal" in result.error


@pytest.mark.anyio
async def test_judge_no_text_block_is_a_recorded_error() -> None:
    content = [{"type": "thinking", "thinking": "hm", "signature": "s"}]
    result, _ = await _judge(_response("", content=content))

    assert result.score is None
    assert result.error is not None


@pytest.mark.anyio
async def test_judge_client_exception_is_a_recorded_error_naming_it() -> None:
    result, _ = await _judge(RuntimeError("throttled by Bedrock"))

    assert result.score is None
    assert result.error is not None
    assert "throttled by Bedrock" in result.error


def test_judge_request_lists_tool_calls_with_arguments_and_errors() -> None:
    from eval_support import tool_call

    calls = [
        tool_call("list_cities", {}),
        tool_call(
            "price_contract",
            {"city": "paris"},
            text="404 city_not_found: no settlement currency configured for city: paris",
            is_error=True,
            call_id="t2",
        ),
    ]

    req = build_judge_request(make_case(rubric=RUBRIC), ANSWER, METHODS_TEXT, JUDGE_ID, calls)

    text = _request_text(req)
    assert "list_cities" in text
    assert '"city": "paris"' in text
    assert "city_not_found" in text
