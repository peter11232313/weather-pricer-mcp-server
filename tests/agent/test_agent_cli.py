"""Spec 004 commands: `run --provider ollama --no-judge --system agent` offline end to end, and the
manual command `python -m weather_pricer_mcp.agent "<question>"` (its down paths and output).

Seam, as in the spec 003 CLI tests: every httpx client the command creates gets a `MockTransport`
routing /api/* to `FakeOllama` and the rest to a fake pricer (GET /cities only; anything else is
refused). The manual command is `weather_pricer_mcp.agent.__main__.main(argv) -> int`, with the
question first and the same `--model` and `--ollama-url` options as `evals run`; the pricer URL is
`PRICER_URL`. No network.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from agent.agent_support import EXAMPLE_PLAN, JAN_MAR_ARGS
from eval_support import BASE_CASE
from ollama_support import MODEL, OLLAMA_URL, PRICER_URL, FakeOllama, chat_reply, tool_call_reply
from test_eval_ollama_cli import Router, _route_httpx

pytest.importorskip("langgraph")

QUESTION = "Price a London January call, strike 400, £20 a point"
ANSWER = "I could not price it as asked."


@pytest.fixture
def local_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """No OLLAMA_HOST, and the fake pricer's URL."""
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.setenv("PRICER_URL", PRICER_URL)


def _agent_chat() -> list[Any]:
    """Plan, an unguarded list_cities, a price_contract the guard rejects, then the answer."""
    return [
        (200, chat_reply(json.dumps(EXAMPLE_PLAN))),
        (200, tool_call_reply("list_cities", {})),
        (200, tool_call_reply("price_contract", JAN_MAR_ARGS)),
        (200, chat_reply(ANSWER)),
    ]


def _run_argv(tmp_path: Path) -> list[str]:
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({**BASE_CASE, "id": "c1"}) + "\n", encoding="utf-8")
    prices = tmp_path / "prices.toml"
    prices.write_text('[source]\nurl = "u"\nretrieved = "r"\n', encoding="utf-8")
    argv = ["run", "--provider", "ollama", "--no-judge", "--system", "agent"]
    argv += ["--model", MODEL, "--ollama-url", OLLAMA_URL, "--cases", str(cases)]
    return argv + ["--prices", str(prices), "--out", str(tmp_path / "out")]


# --- evals run --system agent ------------------------------------------------------------------


@pytest.mark.usefixtures("local_env")
def test_cli_run_system_agent_ollama_sends_the_plan_schema_as_format_then_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from weather_pricer_mcp.agent.plan import PLAN_SCHEMA
    from weather_pricer_mcp.evals.__main__ import main

    router = Router(FakeOllama(chat=_agent_chat()), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_run_argv(tmp_path))

    assert code == 0
    plan, *act = router.ollama.chat_bodies
    assert plan["format"] == PLAN_SCHEMA
    assert "tools" not in plan
    assert len(act) == 3
    assert all(body["tools"] and "format" not in body for body in act)


@pytest.mark.usefixtures("local_env")
def test_cli_run_system_agent_ollama_plan_body_sends_think_false_act_bodies_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Spec 004 Amendment B: `"think": false` on the plan call only.
    from weather_pricer_mcp.evals.__main__ import main

    router = Router(FakeOllama(chat=_agent_chat()), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_run_argv(tmp_path))

    assert code == 0
    plan, *act = router.ollama.chat_bodies
    assert plan["think"] is False
    assert len(act) == 3
    assert all("think" not in body for body in act)


@pytest.mark.usefixtures("local_env")
def test_cli_run_system_agent_ollama_guard_rejection_never_reaches_the_pricer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from weather_pricer_mcp.evals.__main__ import main

    router = Router(FakeOllama(chat=_agent_chat()), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_run_argv(tmp_path))

    assert code == 0
    assert "/price" not in [r.url.path for r in router.pricer_requests]
    last = router.ollama.chat_bodies[-1]
    tool_messages = [m for m in last["messages"] if m["role"] == "tool"]
    assert tool_messages[-1]["tool_name"] == "price_contract"
    assert "agent guard: call not sent to the pricer" in tool_messages[-1]["content"]
    assert "2024-01..2024-03" in tool_messages[-1]["content"]


@pytest.mark.usefixtures("local_env")
def test_cli_run_system_agent_writes_summary_with_system_and_guard_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from weather_pricer_mcp.evals.__main__ import main

    router = Router(FakeOllama(chat=_agent_chat()), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_run_argv(tmp_path))

    assert code == 0
    lines = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8").splitlines()
    assert "| System | agent (plan + guard) |" in lines
    assert "Guard rejections: 1 (tool calls the agent guard did not send to the pricer)." in lines
    (record,) = [
        json.loads(line)
        for line in (tmp_path / "out" / "transcripts.jsonl").read_text("utf-8").splitlines()
    ]
    assert [c.get("guard_rejected", False) for c in record["tool_calls"]] == [False, True]
    assert record["turns"][0]["content"][-1]["text"] == json.dumps(EXAMPLE_PLAN)


# --- python -m weather_pricer_mcp.agent ------------------------------------------------------


def _agent_argv() -> list[str]:
    return [QUESTION, "--model", MODEL, "--ollama-url", OLLAMA_URL]


@pytest.mark.parametrize(
    ("fake", "pricer_up", "named"),
    [
        (lambda: FakeOllama(unreachable=True), True, "ollama.test:11434"),
        (lambda: FakeOllama(tags={"models": []}), True, f"ollama pull {MODEL}"),
        (FakeOllama, False, "pricer.test:8080"),
    ],
    ids=["ollama-down", "model-not-pulled", "pricer-down"],
)
@pytest.mark.usefixtures("local_env")
def test_agent_main_ollama_or_pricer_down_exits_1_with_the_reason_before_any_chat(
    fake: Any,
    pricer_up: bool,
    named: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from weather_pricer_mcp.agent.__main__ import main

    router = Router(fake(), pricer_up=pricer_up)
    _route_httpx(monkeypatch, router)

    code = main(_agent_argv())

    assert code == 1
    captured = capsys.readouterr()
    assert named in captured.err
    assert "Traceback" not in captured.err + captured.out
    assert router.ollama.chat_bodies == []


@pytest.mark.usefixtures("local_env")
def test_agent_main_prints_the_plan_each_call_and_the_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from weather_pricer_mcp.agent.__main__ import main

    router = Router(FakeOllama(chat=_agent_chat()), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_agent_argv())

    assert code == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert "plan" in out.lower()
    plan_block = out.split("Plan:", 1)[1].split("Tool calls:", 1)[0]
    assert json.loads(plan_block) == EXAMPLE_PLAN  # the plan itself is printed, as JSON
    for term in ("months", "strike_hdd_deg_c", "tick_gbp_per_deg_c", "target_season_year"):
        assert term in out
    assert any("list_cities" in line and "ok" in line for line in lines)
    assert any("price_contract" in line and "GUARD REJECTED" in line for line in lines)
    assert "2024-03" in out  # the rejected call's arguments
    assert ANSWER in out
    assert "/price" not in [r.url.path for r in router.pricer_requests]
    assert QUESTION in json.dumps(router.ollama.chat_bodies[0], ensure_ascii=False)


def test_agent_main_without_langgraph_exits_1_naming_the_agent_extra() -> None:
    import subprocess
    import sys

    code = (
        "import sys\n"
        "sys.modules['langgraph'] = None\n"
        "from weather_pricer_mcp.agent.__main__ import main\n"
        "sys.exit(main(['Price a London January call']))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 1, done.stderr
    assert "[agent]" in done.stderr
    assert "Traceback" not in done.stderr
