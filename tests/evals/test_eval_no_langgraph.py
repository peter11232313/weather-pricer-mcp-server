"""Spec 004 "No `[agent]` needed elsewhere": with `langgraph` unimportable, the server, the plain
runner, the evals CLI and the agent's plan and guard still import; `--system agent` exits 1
naming the `[agent]` extra, and a plain local run still completes.

Each check runs in a fresh interpreter with ``sys.modules["langgraph"] = None``, so imports made by
other tests cannot hide a leak (as in test_eval_import_isolation). Every httpx client in the child
is routed to an in-process fake Ollama and pricer: no network.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from eval_support import BASE_CASE, FIXTURES_DIR, REPO_ROOT
from ollama_support import MODEL, OLLAMA_URL, PRICER_URL

AWS_VARS = ("AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY", "AWS_SESSION_TOKEN")

NO_LANGGRAPH_MODULES = [
    "weather_pricer_mcp.server",
    "weather_pricer_mcp.evals.runner",
    "weather_pricer_mcp.evals.__main__",
    "weather_pricer_mcp.agent.plan",
    "weather_pricer_mcp.agent.guard",
]

_NO_LANGGRAPH_RUN = """
import json, sys
from pathlib import Path

sys.modules["langgraph"] = None  # as if the [agent] extra were not installed
import httpx

fixtures = Path(sys.argv[1])


def body(name):
    return json.loads((fixtures / f"{name}.json").read_text(encoding="utf-8"))["body"]


def handler(request):
    routes = {
        "/api/version": "ollama/version",
        "/api/tags": "ollama/tags",
        "/api/show": "ollama/show",
        "/cities": "cities",
    }
    if request.url.path in routes:
        return httpx.Response(200, json=body(routes[request.url.path]))
    if request.url.path == "/api/chat":
        reply = body("ollama/chat_response_turn2")
        reply["message"] = {"role": "assistant", "content": "London only."}
        return httpx.Response(200, json=reply)
    raise httpx.ConnectError("connection refused", request=request)


transport = httpx.MockTransport(handler)
for cls in (httpx.Client, httpx.AsyncClient):
    def init(self, *args, _original=cls.__init__, **kwargs):
        if kwargs.get("transport") is None:
            kwargs["transport"] = transport
        _original(self, *args, **kwargs)
    cls.__init__ = init

from weather_pricer_mcp.evals.__main__ import main

sys.exit(main(sys.argv[2:]))
"""


def _import_without_langgraph(module: str) -> subprocess.CompletedProcess[str]:
    code = (
        "import importlib, sys\n"
        "sys.modules['langgraph'] = None\n"
        f"importlib.import_module({module!r})\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )


def _run_without_langgraph(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({**BASE_CASE, "id": "c1"}) + "\n", encoding="utf-8")
    prices = tmp_path / "prices.toml"
    prices.write_text('[source]\nurl = "u"\nretrieved = "r"\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("OLLAMA_HOST", *AWS_VARS)}
    env["PRICER_URL"] = PRICER_URL
    argv = ["run", "--provider", "ollama", "--no-judge", "--ollama-url", OLLAMA_URL]
    argv += ["--model", MODEL, "--cases", str(cases), "--prices", str(prices)]
    argv += ["--out", str(tmp_path / "out"), *extra]
    return subprocess.run(
        [sys.executable, "-c", _NO_LANGGRAPH_RUN, str(FIXTURES_DIR), *argv],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=REPO_ROOT,
        env=env,
    )


@pytest.mark.parametrize("module", NO_LANGGRAPH_MODULES)
def test_module_imports_without_langgraph(module: str) -> None:
    done = _import_without_langgraph(module)

    assert done.returncode == 0, done.stderr


def test_cli_system_agent_without_langgraph_exits_1_naming_the_agent_extra(
    tmp_path: Path,
) -> None:
    done = _run_without_langgraph(tmp_path, "--system", "agent")

    assert done.returncode == 1, done.stderr
    assert "[agent]" in done.stderr
    assert "Traceback" not in done.stderr
    assert not (tmp_path / "out" / "summary.md").exists()


def test_cli_system_plain_without_langgraph_completes_a_local_run(tmp_path: Path) -> None:
    done = _run_without_langgraph(tmp_path, "--system", "plain")

    assert done.returncode == 0, done.stderr
    md = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "| System |" not in md
    assert "1/1" in md


def test_parse_args_run_system_defaults_to_plain() -> None:
    from weather_pricer_mcp.evals.__main__ import parse_args

    assert parse_args(["run"]).system == "plain"
    assert parse_args(["run", "--system", "agent"]).system == "agent"
    with pytest.raises(SystemExit):
        parse_args(["run", "--system", "react"])
