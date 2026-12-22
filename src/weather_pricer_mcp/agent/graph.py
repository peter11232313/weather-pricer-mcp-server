"""The agent's LangGraph graph (spec 004): plan, then the tool loop with a guard on every call.

```
START → plan → act ⇄ guard … → END        (plan → END when the plan fails)
```

The nodes reuse the plain runner's steps (`model_turn`, `end_of_turn`, `call_tool`), so an agent
run produces the same `Transcript` as a plain one and the graders score both alike. LangGraph
supplies only the graph, the state and the control flow; models go through `ModelClient`. This is
the only module that imports langgraph (the ``[agent]`` extra).
"""

import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from mcp.client import Client

from weather_pricer_mcp import telemetry
from weather_pricer_mcp.agent.guard import check_call, rejection_text
from weather_pricer_mcp.agent.plan import PLAN_PROMPT, PLAN_SCHEMA, Plan, PlanError, parse_plan
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.model import ModelClient, ModelRequest, response_text
from weather_pricer_mcp.evals.runner import (
    MAX_TOOL_CALLS,
    MODEL_MAX_TOKENS,
    block_arguments,
    call_tool,
    end_of_turn,
    mcp_tools_to_anthropic,
    model_turn,
    tool_uses,
)
from weather_pricer_mcp.evals.transcript import ModelTurn, Outcome, ToolCall, Transcript

PLAN, ACT, GUARD = "plan", "act", "guard"

ACT_PLAN_NOTE = (
    "Your plan for this question, from the planning step (null means the question does not give "
    "that term). A price_contract or run_backtest call whose arguments differ from it is not sent "
    "to the pricer; you get an error naming the differences instead."
)


class AgentState(TypedDict):
    """What the graph carries between nodes. Lists are replaced, never mutated in place."""

    question: str
    plan: Plan | None
    system: str
    """The system prompt last sent; recorded as the transcript's ``system``."""
    messages: list[dict[str, Any]]
    turns: list[ModelTurn]
    calls: list[ToolCall]
    pending: list[dict[str, Any]]
    """``tool_use`` blocks of the last act turn, for the guard."""
    outcome: Outcome | None
    final: str
    error: str | None


def act_system(instructions: str, plan: Plan) -> str:
    """The act turns' system prompt: the MCP server's instructions, then the plan as JSON."""
    return f"{instructions}\n\n{ACT_PLAN_NOTE}\n{plan.model_dump_json()}"


def _rejected(
    block: dict[str, Any], arguments: dict[str, Any], differences: list[str]
) -> tuple[ToolCall, dict[str, Any]]:
    """The record and error result for a call the guard stops (the MCP server is not called)."""
    text = rejection_text(differences)
    record = ToolCall(
        id=str(block.get("id", "")),
        name=str(block.get("name", "")),
        arguments=arguments,
        result_text=text,
        is_error=True,
        latency_s=0.0,
        guard_rejected=True,
    )
    result = {"type": "tool_result", "tool_use_id": record.id, "content": text, "is_error": True}
    return record, result


def build_graph(
    client: ModelClient,
    mcp: Client,
    *,
    model_id: str,
    effort: str,
    max_tool_calls: int = MAX_TOOL_CALLS,
    max_tokens: int = MODEL_MAX_TOKENS,
) -> CompiledStateGraph[AgentState, None, AgentState, AgentState]:
    """The compiled plan/act/guard graph for one conversation.

    Args:
        client: The model.
        mcp: A connected MCP client on the server; its tools and instructions are read on the
            first act turn.
        model_id: The model id.
        effort: The effort level, sent on every turn.
        max_tool_calls: Calls allowed, guard rejections included; more ends ``tool_limit``.
        max_tokens: Output cap per model turn.

    Returns:
        The compiled graph; invoke it with an initial `AgentState`.
    """
    server_view: dict[str, Any] = {}

    async def tools_and_instructions() -> tuple[list[dict[str, Any]], str]:
        if not server_view:
            server_view["tools"] = mcp_tools_to_anthropic((await mcp.list_tools()).tools)
            server_view["instructions"] = mcp.instructions or ""
        return server_view["tools"], server_view["instructions"]

    async def plan_node(state: AgentState) -> dict[str, Any]:
        with telemetry.span(telemetry.SPAN_AGENT_PLAN) as span:
            update = await plan_step(state)
            plan = update.get("plan")
            if plan is not None:
                span.set_attribute(telemetry.AGENT_PLAN_IN_SCOPE, plan.in_scope)
            elif "error_type" in update:
                telemetry.mark_error(span, update.pop("error_type"))
            return update

    async def plan_step(state: AgentState) -> dict[str, Any]:
        """The plan node's work; a failure also names its ``error_type`` for the span."""
        request = ModelRequest(
            model=model_id,
            max_tokens=max_tokens,
            system=PLAN_PROMPT,
            messages=[{"role": "user", "content": state["question"]}],
            tools=[],
            effort=effort,
            output_schema=PLAN_SCHEMA,
            thinking=False,  # amendment B: looped when thinking (DEVELOPMENT-LOG 5.10)
        )
        try:
            response, turn = await model_turn(client, request)
        except Exception as e:  # noqa: BLE001 - recorded; the next case still runs
            return {
                "outcome": Outcome.MODEL_ERROR,
                "error": f"plan: {type(e).__name__}: {e}",
                "error_type": telemetry.ERROR_MODEL,
            }
        failed: dict[str, Any] = {"turns": [turn], "outcome": Outcome.MODEL_ERROR}
        if response.stop_reason != "end_turn":
            return {
                **failed,
                "error": f"plan: the model stopped with {response.stop_reason}",
                "error_type": telemetry.ERROR_STOP_REASON,
            }
        try:
            plan = parse_plan(response_text(response.content))
        except PlanError as e:
            return {**failed, "error": f"plan: {e}", "error_type": telemetry.ERROR_PLAN_INVALID}
        return {"turns": [turn], "plan": plan}

    async def act_node(state: AgentState) -> dict[str, Any]:
        plan = state["plan"]
        assert plan is not None  # act runs only after a valid plan
        tools, instructions = await tools_and_instructions()
        system = act_system(instructions, plan)
        request = ModelRequest(
            model=model_id,
            max_tokens=max_tokens,
            system=system,
            messages=list(state["messages"]),
            tools=tools,
            effort=effort,
        )
        try:
            response, turn = await model_turn(client, request)
        except Exception as e:  # noqa: BLE001 - recorded; the next case still runs
            return {
                "system": system,
                "outcome": Outcome.MODEL_ERROR,
                "error": f"{type(e).__name__}: {e}",
            }
        turns = [*state["turns"], turn]
        ended = end_of_turn(response, len(state["calls"]), max_tool_calls)
        if ended is not None:
            outcome, final, error = ended
            return {
                "system": system,
                "turns": turns,
                "outcome": outcome,
                "final": final,
                "error": error,
            }
        return {
            "system": system,
            "turns": turns,
            "messages": [*state["messages"], {"role": "assistant", "content": response.content}],
            "pending": tool_uses(response),
        }

    async def guard_node(state: AgentState) -> dict[str, Any]:
        plan = state["plan"]
        assert plan is not None
        calls = list(state["calls"])
        results = []
        for block in state["pending"]:
            # Arguments that are not a JSON object skip the plan check: call_tool reports the
            # format error, which is not a plan difference (spec 008).
            name = str(block.get("name", ""))
            arguments, error = block_arguments(block)
            differences = [] if error else check_call(plan, name, arguments)
            tool = telemetry.tool_name(name)
            with telemetry.span(
                telemetry.SPAN_AGENT_GUARD, attributes={telemetry.GEN_AI_TOOL_NAME: tool}
            ) as span:
                span.set_attribute(telemetry.AGENT_GUARD_REJECTED, bool(differences))
                span.set_attribute(telemetry.AGENT_GUARD_DIFFERENCES, len(differences))
                if differences:
                    record, result = _rejected(block, arguments, differences)
                    telemetry.guard_rejections.add(
                        1, {**telemetry.eval_attributes(), telemetry.GEN_AI_TOOL_NAME: tool}
                    )
                else:
                    record, result = await call_tool(mcp, block)
            calls.append(record)
            results.append(result)
        return {
            "calls": calls,
            "messages": [*state["messages"], {"role": "user", "content": results}],
            "pending": [],
        }

    def after_plan(state: AgentState) -> str:
        return ACT if state["outcome"] is None else END

    def after_act(state: AgentState) -> str:
        return GUARD if state["outcome"] is None and state["pending"] else END

    graph = StateGraph(AgentState)
    graph.add_node(PLAN, plan_node)
    graph.add_node(ACT, act_node)
    graph.add_node(GUARD, guard_node)
    graph.add_edge(START, PLAN)
    graph.add_conditional_edges(PLAN, after_plan, [ACT, END])
    graph.add_conditional_edges(ACT, after_act, [GUARD, END])
    graph.add_edge(GUARD, ACT)
    return graph.compile()


async def run_agent_case(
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
    """Runs one case once through the agent; a drop-in for `evals.runner.run_case`.

    Args:
        case: The case. Only its question reaches the agent; never its expectations.
        client: The model under test.
        server: The MCP server (from `build_server`).
        model_id: The model id.
        effort: The effort level.
        repeat: The repeat number (1-based), recorded in the transcript.
        max_tool_calls: Calls allowed, guard rejections included; more ends ``tool_limit``.
        max_tokens: Output cap per model turn.

    Returns:
        The transcript: the plan turn first, then the act turns; a guarded call is a failed
        `ToolCall` with ``guard_rejected``. A model exception or a failed plan is outcome
        ``model_error``, not raised.
    """
    started = time.perf_counter()
    initial: AgentState = {
        "question": case.question,
        "plan": None,
        "system": PLAN_PROMPT,
        "messages": [{"role": "user", "content": case.question}],
        "turns": [],
        "calls": [],
        "pending": [],
        "outcome": None,
        "final": "",
        "error": None,
    }
    async with Client(server) as mcp:
        graph = build_graph(
            client,
            mcp,
            model_id=model_id,
            effort=effort,
            max_tool_calls=max_tool_calls,
            max_tokens=max_tokens,
        )
        # Each guard visit records at least one call, so a run takes at most 2 steps per call
        # plus the plan and the last act turn.
        state = await graph.ainvoke(initial, config={"recursion_limit": 2 * max_tool_calls + 5})
    turns: list[ModelTurn] = state["turns"]
    return Transcript(
        case_id=case.id,
        repeat=repeat,
        model=model_id,
        effort=effort,
        system=state["system"],
        question=case.question,
        turns=turns,
        tool_calls=state["calls"],
        outcome=state["outcome"] or Outcome.UNEXPECTED_STOP,
        final_answer=state["final"],
        error=state["error"],
        input_tokens=sum(t.input_tokens for t in turns),
        output_tokens=sum(t.output_tokens for t in turns),
        latency_s=time.perf_counter() - started,
    )
