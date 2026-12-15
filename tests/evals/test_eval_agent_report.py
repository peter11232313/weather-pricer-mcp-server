"""Spec 004 "Runner" and transcripts: `ToolCall.guard_rejected`, `RunMeta.system`, and the agent
rows of summary.md. A plain run's summary is unchanged (the golden files in test_eval_no_judge).

Offline; no langgraph needed.
"""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from eval_support import case_result, load_prices_file, make_meta
from weather_pricer_mcp.evals.report import CaseResult, render_summary_md, summarise
from weather_pricer_mcp.evals.transcript import ToolCall, Transcript

AGENT_ROW = "| System | agent (plan + guard) |"


def _guard_line(n: int) -> str:
    return f"Guard rejections: {n} (tool calls the agent guard did not send to the pricer)."


def _call(call_id: str, **extra: Any) -> ToolCall:
    return ToolCall(
        id=call_id,
        name="price_contract",
        arguments={"city": "london"},
        result_text="agent guard: call not sent to the pricer.",
        is_error=True,
        latency_s=0.0,
        **extra,
    )


def _with_calls(case_id: str, rejected: int, passed: int = 0, repeat: int = 1) -> CaseResult:
    base = case_result(case_id, repeat=repeat)
    calls = [_call(f"r{i}", guard_rejected=True) for i in range(rejected)]
    calls += [_call(f"p{i}") for i in range(passed)]
    return replace(base, transcript=base.transcript.model_copy(update={"tool_calls": calls}))


def _md(results: list[CaseResult], tmp_path: Path, **meta: Any) -> str:
    return render_summary_md(summarise(results, make_meta(**meta), load_prices_file(tmp_path)))


# --- ToolCall.guard_rejected -----------------------------------------------------------------


def test_tool_call_guard_rejected_defaults_false_and_is_left_out_of_the_dump() -> None:
    call = _call("t1")

    assert call.guard_rejected is False
    assert "guard_rejected" not in call.model_dump()
    assert "guard_rejected" not in call.model_dump(mode="json")
    assert "guard_rejected" not in json.loads(call.model_dump_json())


def test_tool_call_guard_rejected_true_is_dumped_and_round_trips() -> None:
    call = _call("t1", guard_rejected=True)

    assert call.model_dump()["guard_rejected"] is True
    assert json.loads(call.model_dump_json())["guard_rejected"] is True
    assert ToolCall.model_validate_json(call.model_dump_json()) == call


def test_transcript_with_a_guard_rejected_call_round_trips_through_json() -> None:
    transcript = _with_calls("a", rejected=1, passed=1).transcript

    assert Transcript.model_validate_json(transcript.model_dump_json()) == transcript


# --- RunMeta.system and summary.md -------------------------------------------------------------


def test_run_meta_system_defaults_to_plain() -> None:
    assert make_meta().system == "plain"


def test_summary_md_agent_run_has_the_system_row(tmp_path: Path) -> None:
    md = _md([_with_calls("a", rejected=0)], tmp_path, system="agent")

    assert AGENT_ROW in md.splitlines()


def test_summary_md_agent_run_counts_guard_rejections_over_all_runs(tmp_path: Path) -> None:
    results = [
        _with_calls("a", rejected=2, passed=1, repeat=1),
        _with_calls("a", rejected=1, repeat=2),
        _with_calls("b", rejected=0, passed=2),
    ]

    md = _md(results, tmp_path, system="agent")

    assert _guard_line(3) in md.splitlines()


def test_summary_md_agent_run_without_rejections_says_0(tmp_path: Path) -> None:
    md = _md([_with_calls("a", rejected=0, passed=1)], tmp_path, system="agent")

    assert _guard_line(0) in md.splitlines()


@pytest.mark.parametrize("meta", [{}, {"system": "plain"}], ids=["default", "explicit"])
def test_summary_md_plain_run_has_no_system_row_or_guard_line(
    meta: dict[str, Any], tmp_path: Path
) -> None:
    results = [_with_calls("a", rejected=0, passed=1)]

    md = _md(results, tmp_path, **meta)

    assert make_meta(**meta).system == "plain"
    assert md == _md(results, tmp_path)
    assert "| System |" not in md
    assert "Guard rejections" not in md
