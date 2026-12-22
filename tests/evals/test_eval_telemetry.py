"""Spec 009 (observability), the runner and the eval run: span nesting (AC2), runner tool errors
(AC4), no content (AC5, plain), metrics (AC6) and the ``eval.run`` / ``eval.grade`` spans (plan
test 12).

Spans and metrics go to the conftest's in-memory providers. The pricer is an `httpx.MockTransport`
over the recorded fixtures, the model a script. No network.
"""

from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import pytest

from eval_support import (
    MODEL_ID,
    PRICE_TOOL_ARGS,
    PRICES_TOML,
    ScriptedModelClient,
    load_prices_file,
    make_case,
    text_response,
    tool_use_response,
)
from otel_support import (
    PRICER_URL,
    attrs,
    children,
    collect,
    finished,
    is_child,
    leaks,
    metric_names,
    named,
    names,
    one,
    points_named,
    pricer_handler,
    result_lines,
    route_pricer,
    run_eval,
)
from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.model import ModelRequest, ModelResponse
from weather_pricer_mcp.evals.runner import run_all

CHAT = f"chat {MODEL_ID}"
LOCAL_MODEL = "qwen3.5:4b"
TOOL_NAMES = ("list_cities", "price_contract", "run_backtest", "describe_methods")

# Seasons 1985..1995: the pricer answers with the recorded 422 (no 1985 temperatures).
ARGS_422: dict[str, Any] = {
    **PRICE_TOOL_ARGS,
    "first_season_year": 1985,
    "last_season_year": 1995,
}
ARGS_422.pop("target_season_year")
ARGS_422.pop("ou_paths")
ARGS_422.pop("ou_seed")


def _list_cities_case(case_id: str = "cities-1") -> Case:
    return make_case(id=case_id, category="tool_use", question="Which places can be priced?")


def _cities_script() -> list[ModelResponse | Exception]:
    return [
        tool_use_response(("toolu_1", "list_cities", {}), input_tokens=546, output_tokens=101),
        text_response("One place is configured.", input_tokens=700, output_tokens=50),
    ]


async def _run_all(cases: list[Case], script: list[ModelResponse | Exception]) -> Any:
    client = HttpPricerClient(
        Settings(pricer_url=PRICER_URL), transport=httpx.MockTransport(pricer_handler())
    )
    return await run_all(
        cases, ScriptedModelClient(script), client, model_id=MODEL_ID, effort="medium", repeats=1
    )


# --- AC2: a plain case's spans nest ---------------------------------------------------------


@pytest.mark.anyio
async def test_otel_plain_case_spans_nest_case_chat_execute_tool_tools_call_http(
    otel_spans: Any,
) -> None:
    script = _cities_script()
    first_turn = script[0]
    assert isinstance(first_turn, ModelResponse)

    await _run_all([_list_cities_case()], script)

    spans = finished(otel_spans)
    case = one(spans, "eval.case")
    chats = named(spans, CHAT)
    assert len(chats) == 2, names(spans)
    assert all(is_child(c, case) for c in chats), names(spans)
    execute = one(spans, "execute_tool list_cities")
    assert is_child(execute, case)
    tools_call = one(spans, "tools/call list_cities")
    assert is_child(tools_call, execute)
    http = one(spans, "GET /cities")
    assert is_child(http, tools_call)
    assert chats[0].start_time <= execute.start_time <= chats[1].start_time
    chat_attrs = attrs(chats[0])
    assert chat_attrs["gen_ai.usage.input_tokens"] == first_turn.input_tokens
    assert chat_attrs["gen_ai.usage.output_tokens"] == first_turn.output_tokens


@pytest.mark.anyio
async def test_otel_chat_span_is_a_client_chat_operation_on_the_model(otel_spans: Any) -> None:
    from opentelemetry.trace import SpanKind

    await _run_all([_list_cities_case()], _cities_script())

    spans = finished(otel_spans)
    chats = named(spans, CHAT)
    assert chats, names(spans)
    chat = chats[0]
    assert chat.kind == SpanKind.CLIENT
    assert attrs(chat)["gen_ai.operation.name"] == "chat"
    assert attrs(chat)["gen_ai.request.model"] == MODEL_ID


@pytest.mark.anyio
async def test_otel_execute_tool_span_names_the_tool_and_call_id(otel_spans: Any) -> None:
    await _run_all([_list_cities_case()], _cities_script())

    execute = one(finished(otel_spans), "execute_tool list_cities")
    assert attrs(execute)["gen_ai.operation.name"] == "execute_tool"
    assert attrs(execute)["gen_ai.tool.name"] == "list_cities"
    assert attrs(execute)["gen_ai.tool.call.id"] == "toolu_1"
    assert "error.type" not in attrs(execute)


# --- AC4: tool errors in the runner ---------------------------------------------------------


@pytest.mark.anyio
async def test_otel_pricer_422_sets_error_type_on_execute_tool_tools_call_and_http(
    otel_spans: Any,
) -> None:
    script: list[ModelResponse | Exception] = [
        tool_use_response(("toolu_1", "price_contract", ARGS_422)),
        text_response("The pricer has no data for 1985."),
    ]

    (transcript,) = await _run_all([_list_cities_case()], script)

    assert transcript.tool_calls[0].is_error
    spans = finished(otel_spans)
    execute = one(spans, "execute_tool price_contract")
    tools_call = one(spans, "tools/call price_contract")
    http = one(spans, "POST /price")
    assert is_child(tools_call, execute)
    assert is_child(http, tools_call)
    assert attrs(execute)["error.type"] == "tool_error"
    assert attrs(tools_call)["error.type"] == "tool_error"
    assert attrs(http)["http.response.status_code"] == 422
    assert attrs(http)["error.type"] == "422"


@pytest.mark.anyio
async def test_otel_invalid_arguments_set_error_type_and_reach_no_server(otel_spans: Any) -> None:
    script: list[ModelResponse | Exception] = [
        tool_use_response(("toolu_1", "price_contract", "city=nowhere")),
        text_response("I could not call the tool."),
    ]

    await _run_all([_list_cities_case()], script)

    spans = finished(otel_spans)
    execute = one(spans, "execute_tool price_contract")
    assert attrs(execute)["error.type"] == "invalid_arguments"
    assert children(execute, spans) == []
    assert named(spans, "tools/call price_contract") == []


@pytest.mark.anyio
async def test_otel_unknown_argument_sets_tool_error_on_execute_tool_and_tools_call(
    otel_spans: Any,
) -> None:
    script: list[ModelResponse | Exception] = [
        tool_use_response(("toolu_1", "list_cities", {"bogus": 1})),
        text_response("The tool refused the argument."),
    ]

    await _run_all([_list_cities_case()], script)

    spans = finished(otel_spans)
    execute = one(spans, "execute_tool list_cities")
    tools_call = one(spans, "tools/call list_cities")
    assert is_child(tools_call, execute)
    assert attrs(execute)["error.type"] == "tool_error"
    assert attrs(tools_call)["error.type"] == "tool_error"


# --- a whole run: eval.run, eval.case, eval.grade (plan test 12) ------------------------------


def _two_cases() -> list[Case]:
    return [_list_cities_case("cities-1"), make_case(id="broken-1", category="numeric")]


def _two_case_script() -> list[ModelResponse | Exception]:
    return [*_cities_script(), RuntimeError("model went away")]


async def _whole_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    provider: str = "bedrock",
    model: str = MODEL_ID,
    prices_text: str = PRICES_TOML,
) -> Path:
    route_pricer(monkeypatch, pricer_handler())
    out = tmp_path / "run-out"
    code = await run_eval(
        out,
        _two_cases(),
        ScriptedModelClient(_two_case_script()),
        load_prices_file(tmp_path, prices_text),
        model=model,
        provider=provider,
    )
    assert code == 0
    return out


@pytest.mark.parametrize(
    ("provider", "model", "provider_name"),
    [("bedrock", MODEL_ID, "aws.bedrock"), ("ollama", LOCAL_MODEL, "ollama")],
)
@pytest.mark.anyio
async def test_otel_eval_run_span_carries_model_provider_system_counts_and_run_id(
    provider: str,
    model: str,
    provider_name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    otel_spans: Any,
) -> None:
    out = await _whole_run(tmp_path, monkeypatch, provider=provider, model=model)

    run = one(finished(otel_spans), "eval.run")
    expected = {
        "gen_ai.request.model": model,
        "gen_ai.provider.name": provider_name,
        "eval.system": "plain",
        "eval.run.case_count": 2,
        "eval.run.repeats": 1,
        "eval.run.judged": False,
        "eval.run.id": out.name,
    }
    assert {k: attrs(run).get(k) for k in expected} == expected


@pytest.mark.anyio
async def test_otel_eval_case_spans_are_children_of_eval_run_with_case_attributes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_spans: Any
) -> None:
    out = await _whole_run(tmp_path, monkeypatch)

    spans = finished(otel_spans)
    run = one(spans, "eval.run")
    case_spans = named(spans, "eval.case")
    results = result_lines(out)
    assert len(case_spans) == len(results) == 2
    for span, result in zip(case_spans, results, strict=True):
        assert is_child(span, run)
        assert attrs(span)["eval.case.id"] == result["id"]
        assert attrs(span)["eval.case.category"] == result["category"]
        assert attrs(span)["eval.case.repeat"] == result["repeat"]
        assert attrs(span)["eval.case.outcome"] == result["outcome"]
        assert "eval.case.passed" not in attrs(span)  # known only after grading (plan Q1)
    assert attrs(case_spans[1])["error.type"] == "model_error"
    assert "error.type" not in attrs(case_spans[0])


@pytest.mark.anyio
async def test_otel_eval_grade_span_per_result_carries_passed_and_links_its_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_spans: Any
) -> None:
    out = await _whole_run(tmp_path, monkeypatch)

    spans = finished(otel_spans)
    run = one(spans, "eval.run")
    case_spans = named(spans, "eval.case")
    grades = named(spans, "eval.grade")
    results = result_lines(out)
    assert len(grades) == len(results) == 2
    for grade, result in zip(grades, results, strict=True):
        assert is_child(grade, run)
        assert attrs(grade)["eval.case.id"] == result["id"]
        assert attrs(grade)["eval.case.repeat"] == result["repeat"]
        assert attrs(grade)["eval.case.passed"] == result["passed"]
        (link,) = grade.links
        (case_span,) = [
            c
            for c in case_spans
            if attrs(c)["eval.case.id"] == result["id"]
            and attrs(c)["eval.case.repeat"] == result["repeat"]
        ]
        assert link.context.span_id == case_span.context.span_id
        assert link.context.trace_id == case_span.context.trace_id
        assert grade.start_time >= max(c.end_time for c in case_spans)


@pytest.mark.anyio
async def test_otel_run_labels_reach_the_chat_spans_of_a_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_spans: Any
) -> None:
    await _whole_run(tmp_path, monkeypatch)

    chats = named(finished(otel_spans), CHAT)
    assert chats, "no chat span in the run"
    for chat in chats:
        assert attrs(chat)["gen_ai.provider.name"] == "aws.bedrock"
        assert attrs(chat)["gen_ai.request.model"] == MODEL_ID


@pytest.mark.anyio
async def test_otel_run_labels_set_the_provider_on_a_model_turn(otel_spans: Any) -> None:
    from weather_pricer_mcp.evals.runner import model_turn
    from weather_pricer_mcp.telemetry import run_labels

    client = ScriptedModelClient([text_response("Hello.")])
    request = ModelRequest(
        model=LOCAL_MODEL, max_tokens=100, system="", messages=[], tools=[], effort="medium"
    )

    with run_labels(system="agent", provider="ollama", model=LOCAL_MODEL, run_id="r1"):
        await model_turn(client, request)

    chat = one(finished(otel_spans), f"chat {LOCAL_MODEL}")
    assert attrs(chat)["gen_ai.provider.name"] == "ollama"
    assert attrs(chat)["gen_ai.request.model"] == LOCAL_MODEL


# --- AC6: metrics ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_otel_metrics_token_usage_split_input_output_equals_the_model_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_metrics: Any
) -> None:
    script = [r for r in _two_case_script() if isinstance(r, ModelResponse)]

    await _whole_run(tmp_path, monkeypatch)

    points = points_named(collect(otel_metrics), "gen_ai.client.token.usage")
    assert points, "no gen_ai.client.token.usage points"
    assert {p.unit for p in points} == {"{token}"}
    by_type: Counter[str] = Counter()
    for p in points:
        by_type[str(p.attributes["gen_ai.token.type"])] += p.point.sum
    assert by_type == {
        "input": sum(r.input_tokens for r in script),
        "output": sum(r.output_tokens for r in script),
    }


@pytest.mark.anyio
async def test_otel_metrics_model_and_tool_durations_in_seconds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_metrics: Any
) -> None:
    await _whole_run(tmp_path, monkeypatch)

    points = collect(otel_metrics)
    model = points_named(points, "gen_ai.client.operation.duration")
    tool = points_named(points, "mcp.server.operation.duration")
    assert model and tool, metric_names(points)
    assert {p.unit for p in model} == {p.unit for p in tool} == {"s"}
    answered_turns = sum(p.point.count for p in model if "error.type" not in p.attributes)
    assert answered_turns == 2
    tools = {p.attributes.get("gen_ai.tool.name") for p in tool}
    assert "list_cities" in tools


@pytest.mark.anyio
async def test_otel_metrics_case_count_by_outcome_and_passed_matches_the_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_metrics: Any
) -> None:
    out = await _whole_run(tmp_path, monkeypatch)

    points = points_named(collect(otel_metrics), "eval.case.count")
    assert points, "no eval.case.count points"
    counted: Counter[tuple[str, str]] = Counter()
    for p in points:
        passed = str(p.attributes["eval.case.passed"]).lower()
        key = (str(p.attributes["eval.case.outcome"]), passed)
        counted[key] += p.point.value
    expected = Counter((r["outcome"], str(r["passed"]).lower()) for r in result_lines(out))
    assert counted == expected


@pytest.mark.anyio
async def test_otel_metrics_eval_metrics_carry_system_model_and_run_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_metrics: Any
) -> None:
    out = await _whole_run(tmp_path, monkeypatch)

    points = collect(otel_metrics)
    labelled = points_named(points, "eval.case.count") + points_named(
        points, "gen_ai.client.token.usage"
    )
    assert labelled, metric_names(points)
    for p in labelled:
        assert p.attributes["eval.system"] == "plain"
        assert p.attributes["gen_ai.request.model"] == MODEL_ID
        assert p.attributes["eval.run.id"] == out.name


@pytest.mark.anyio
async def test_otel_metrics_cost_gauge_recorded_for_bedrock_run_equals_summary_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_metrics: Any
) -> None:
    import weather_pricer_mcp.evals.__main__ as cli
    from weather_pricer_mcp.evals.report import summarise as original

    seen: list[Any] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        summary = original(*args, **kwargs)
        seen.append(summary)
        return summary

    monkeypatch.setattr(cli, "summarise", spy)

    await _whole_run(tmp_path, monkeypatch)

    (summary,) = seen
    assert summary.cost_estimate_usd is not None
    points = collect(otel_metrics)
    cost = points_named(points, "eval.cost_estimate_usd")
    assert len(cost) == 1, metric_names(points)
    assert cost[0].point.value == summary.cost_estimate_usd


@pytest.mark.anyio
async def test_otel_metrics_cost_gauge_not_recorded_for_ollama_run_even_if_priced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_metrics: Any
) -> None:
    prices = PRICES_TOML + f'\n[models."{LOCAL_MODEL}"]\ninput_usd_per_mtok = 1.0\n'
    prices += "output_usd_per_mtok = 2.0\n"

    await _whole_run(
        tmp_path, monkeypatch, provider="ollama", model=LOCAL_MODEL, prices_text=prices
    )

    points = collect(otel_metrics)
    assert points_named(points, "eval.case.count"), "the run recorded no eval metrics"
    assert points_named(points, "eval.cost_estimate_usd") == []


# --- AC5: no content (plain run) ------------------------------------------------------------

QUESTION = "What is the Thames-side January HDD call worth at strike 400 for winter 2024?"
ANSWER = "The burn expected payoff is GBP 460.55 and the OU payoff is GBP 361.76 per contract."
# A city name, prices exactly as the fixture holds them, the answer, the question, and words of
# the pricer's 422 message ("missing temperature for 1985-01-01").
KNOWN = (
    "london",
    "460.54545454545456",
    "361.762",
    ANSWER,
    QUESTION,
    "missing temperature",
)


@pytest.mark.anyio
async def test_otel_plain_run_with_price_422_and_invalid_arguments_records_no_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_spans: Any, otel_metrics: Any
) -> None:
    route_pricer(monkeypatch, pricer_handler())
    case = make_case(id="content-1", question=QUESTION)
    script: list[ModelResponse | Exception] = [
        tool_use_response(
            ("toolu_1", "list_cities", {}), ("toolu_2", "price_contract", PRICE_TOOL_ARGS)
        ),
        tool_use_response(
            ("toolu_3", "price_contract", ARGS_422),
            ("toolu_4", "price_contract", "city=london"),
        ),
        text_response(ANSWER),
    ]

    code = await run_eval(
        tmp_path / "run-out",
        [case],
        ScriptedModelClient(script),
        load_prices_file(tmp_path),
        model=MODEL_ID,
    )

    assert code == 0
    spans = finished(otel_spans)
    points = collect(otel_metrics)
    # The scan must have seen the run's own spans and metrics, not just the SDK's.
    seen = set(names(spans))
    for name in ("eval.run", "eval.case", "eval.grade", CHAT, "POST /price", "GET /cities"):
        assert name in seen, sorted(seen)
    assert "execute_tool price_contract" in seen
    assert points_named(points, "eval.case.count"), metric_names(points)
    allowed = {case.id, MODEL_ID, *TOOL_NAMES}
    assert leaks(spans, points, KNOWN, allowed) == []
