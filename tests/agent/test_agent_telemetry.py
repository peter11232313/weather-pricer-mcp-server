"""Spec 009 (observability), the agent: the ``agent.plan`` and ``agent.guard`` spans (AC3), the
guard counter (AC6) and no content in an agent run (AC5).

A scripted model drives the real in-memory MCP server; spans and metrics go to the conftest's
in-memory providers. No network, no model.
"""

from pathlib import Path
from typing import Any

import pytest

from agent.agent_support import EXAMPLE_PLAN, JAN_MAR_ARGS, JAN_ONLY_ARGS, plan_response
from eval_support import (
    MODEL_ID,
    FixturePricer,
    ScriptedModelClient,
    load_prices_file,
    make_case,
    text_response,
    tool_use_response,
)
from otel_support import (
    attrs,
    collect,
    descendants,
    finished,
    is_child,
    is_descendant,
    leaks,
    metric_names,
    named,
    names,
    one,
    points_named,
    pricer_handler,
    route_pricer,
    run_eval,
)
from weather_pricer_mcp.evals.model import ModelResponse
from weather_pricer_mcp.evals.runner import run_all

pytest.importorskip("langgraph")

CHAT = f"chat {MODEL_ID}"
FINAL_ANSWER = "Burn is GBP 460.55 and OU is GBP 361.76."


def _rejected_then_accepted() -> list[ModelResponse | Exception]:
    return [
        plan_response(),
        tool_use_response(("toolu_1", "price_contract", JAN_MAR_ARGS)),
        tool_use_response(("toolu_2", "price_contract", JAN_ONLY_ARGS)),
        text_response(FINAL_ANSWER),
    ]


async def _run_agent(script: list[ModelResponse | Exception], pricer: FixturePricer) -> Any:
    from weather_pricer_mcp.agent.graph import run_agent_case

    (transcript,) = await run_all(
        [make_case(id="agent-1")],
        ScriptedModelClient(script),
        pricer,
        model_id=MODEL_ID,
        effort="medium",
        repeats=1,
        case_runner=run_agent_case,
    )
    return transcript


# --- AC3: the guard span --------------------------------------------------------------------


@pytest.mark.anyio
async def test_otel_agent_guard_rejected_call_span_is_true_with_no_tool_call_under_it(
    otel_spans: Any,
) -> None:
    pricer = FixturePricer()

    transcript = await _run_agent(_rejected_then_accepted(), pricer)

    assert [c.guard_rejected for c in transcript.tool_calls] == [True, False]
    assert len(pricer.price_requests) == 1
    spans = finished(otel_spans)
    case = one(spans, "eval.case")
    guards = named(spans, "agent.guard")
    assert len(guards) == 2, names(spans)
    rejected, accepted = guards
    assert all(is_descendant(g, case, spans) for g in guards)
    assert attrs(rejected)["agent.guard_rejected"] is True
    assert attrs(rejected)["gen_ai.tool.name"] == "price_contract"
    assert attrs(rejected)["agent.guard.differences"] == 1
    under_rejected = [s.name for s in descendants(rejected, spans)]
    assert not any(n.startswith(("execute_tool", "tools/call")) for n in under_rejected)
    assert attrs(accepted)["agent.guard_rejected"] is False
    execute = one(descendants(accepted, spans), "execute_tool price_contract")
    assert is_child(execute, accepted)
    tools_call = one(spans, "tools/call price_contract")
    assert is_child(tools_call, execute)


@pytest.mark.anyio
async def test_otel_agent_plan_span_has_in_scope_and_holds_the_plan_turn(
    otel_spans: Any,
) -> None:
    await _run_agent(_rejected_then_accepted(), FixturePricer())

    spans = finished(otel_spans)
    case = one(spans, "eval.case")
    plan = one(spans, "agent.plan")
    assert is_descendant(plan, case, spans)
    assert attrs(plan)["agent.plan.in_scope"] is EXAMPLE_PLAN["in_scope"]
    plan_chats = [s for s in named(spans, CHAT) if is_child(s, plan)]
    assert len(plan_chats) == 1, names(spans)
    assert "error.type" not in attrs(plan)


@pytest.mark.anyio
async def test_otel_agent_plan_span_invalid_plan_sets_error_type(otel_spans: Any) -> None:
    script: list[ModelResponse | Exception] = [plan_response("not a plan")]

    transcript = await _run_agent(script, FixturePricer())

    assert transcript.tool_calls == []
    plan = one(finished(otel_spans), "agent.plan")
    assert attrs(plan)["error.type"] == "plan_invalid"


# --- AC6: the guard counter -----------------------------------------------------------------


@pytest.mark.anyio
async def test_otel_metrics_guard_rejections_counts_the_rejected_calls(otel_metrics: Any) -> None:
    transcript = await _run_agent(_rejected_then_accepted(), FixturePricer())

    points = collect(otel_metrics)
    rejections = points_named(points, "agent.guard.rejections")
    assert rejections, metric_names(points)
    assert sum(p.point.value for p in rejections) == sum(
        c.guard_rejected for c in transcript.tool_calls
    )


# --- AC5: no content (agent run) ------------------------------------------------------------

QUESTION = "What is the Thames-side January HDD call worth at strike 400 for winter 2024?"
ANSWER = "The burn expected payoff is GBP 460.55 and the OU payoff is GBP 361.76 per contract."
KNOWN = (
    "london",
    "460.54545454545456",
    "361.762",
    ANSWER,
    QUESTION,
    "differs from the plan",  # the guard's rejection text
    "2024-03",  # the rejected call's argument
)
TOOL_NAMES = ("list_cities", "price_contract", "run_backtest", "describe_methods")


@pytest.mark.anyio
async def test_otel_agent_run_with_guard_rejection_and_invalid_arguments_records_no_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_spans: Any, otel_metrics: Any
) -> None:
    route_pricer(monkeypatch, pricer_handler())
    case = make_case(id="content-2", question=QUESTION)
    script: list[ModelResponse | Exception] = [
        plan_response(),
        tool_use_response(
            ("toolu_1", "price_contract", JAN_MAR_ARGS),
            ("toolu_2", "price_contract", "city=london"),
        ),
        tool_use_response(("toolu_3", "price_contract", JAN_ONLY_ARGS)),
        text_response(ANSWER),
    ]

    code = await run_eval(
        tmp_path / "run-out",
        [case],
        ScriptedModelClient(script),
        load_prices_file(tmp_path),
        model=MODEL_ID,
        system="agent",
    )

    assert code == 0
    spans = finished(otel_spans)
    points = collect(otel_metrics)
    seen = set(names(spans))
    for name in ("eval.run", "eval.case", "eval.grade", "agent.plan", "agent.guard", CHAT):
        assert name in seen, sorted(seen)
    assert "POST /price" in seen
    assert points_named(points, "agent.guard.rejections"), metric_names(points)
    allowed = {case.id, MODEL_ID, *TOOL_NAMES}
    assert leaks(spans, points, KNOWN, allowed) == []
