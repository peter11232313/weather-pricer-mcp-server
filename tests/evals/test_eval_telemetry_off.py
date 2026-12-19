"""Spec 009 AC1, off by default. Without ``OTEL_EXPORTER_OTLP_ENDPOINT`` a local eval run never
loads the OpenTelemetry SDK and leaves the API's proxy provider in place; and an eval run's
transcripts and ``summary.md`` are the same whether or not an SDK provider records it.

The local run uses the fake Ollama and the fake pricer behind `httpx.MockTransport`, in a fresh
interpreter (no SDK) and in this one (with the conftest's in-memory SDK providers). No network.
"""

import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from eval_support import (
    BASE_CASE,
    FIXTURES_DIR,
    REPO_ROOT,
    case_result,
    load_prices_file,
    make_meta,
)
from ollama_support import (
    MODEL,
    OLLAMA_URL,
    PRICER_URL,
    FakeOllama,
    Router,
    chat_reply,
    route_httpx,
)
from weather_pricer_mcp.evals.judge import JudgeResult
from weather_pricer_mcp.evals.report import CaseResult, render_summary_md, summarise
from weather_pricer_mcp.evals.transcript import Outcome

ANSWER = "One place is configured."

_LOCAL_RUN = """
import json, sys
from pathlib import Path

import httpx

fixtures, chat_file = Path(sys.argv[1]), Path(sys.argv[2])
chat = json.loads(chat_file.read_text(encoding="utf-8"))


def body(name):
    return json.loads((fixtures / f"{name}.json").read_text(encoding="utf-8"))["body"]


def handler(request):
    routes = {"/api/version": "ollama/version", "/api/tags": "ollama/tags",
              "/api/show": "ollama/show", "/cities": "cities"}
    if request.url.path in routes:
        return httpx.Response(200, json=body(routes[request.url.path]))
    if request.url.path == "/api/chat":
        return httpx.Response(200, json=chat)
    raise httpx.ConnectError("connection refused", request=request)


transport = httpx.MockTransport(handler)
for cls in (httpx.Client, httpx.AsyncClient):
    def init(self, *args, _original=cls.__init__, **kwargs):
        if kwargs.get("transport") is None:
            kwargs["transport"] = transport
        _original(self, *args, **kwargs)
    cls.__init__ = init

from opentelemetry import trace
from weather_pricer_mcp.evals.__main__ import main

code = main(sys.argv[3:])
print("RESULT " + json.dumps({
    "code": code,
    "sdk_loaded": any(m.startswith("opentelemetry.sdk") for m in sys.modules),
    "provider": type(trace.get_tracer_provider()).__name__,
}))
"""


def _argv(tmp_path: Path, out: Path) -> list[str]:
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({**BASE_CASE, "id": "c1"}) + "\n", encoding="utf-8")
    prices = tmp_path / "prices.toml"
    prices.write_text('[source]\nurl = "u"\nretrieved = "r"\n', encoding="utf-8")
    argv = ["run", "--provider", "ollama", "--no-judge", "--model", MODEL]
    return argv + ["--cases", str(cases), "--prices", str(prices), "--out", str(out)]


def _run_without_endpoint(tmp_path: Path, out: Path) -> dict[str, Any]:
    chat = tmp_path / "chat.json"
    chat.write_text(json.dumps(chat_reply(ANSWER)), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OTEL_", "OLLAMA_"))}
    env |= {"PRICER_URL": PRICER_URL, "OLLAMA_HOST": OLLAMA_URL}
    done = subprocess.run(
        [sys.executable, "-c", _LOCAL_RUN, str(FIXTURES_DIR), str(chat), *_argv(tmp_path, out)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=REPO_ROOT,
        env=env,
    )
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert lines, done.stderr
    result: dict[str, Any] = json.loads(lines[-1].removeprefix("RESULT "))
    return result


def test_eval_run_without_endpoint_never_loads_the_sdk_and_keeps_the_proxy_provider(
    tmp_path: Path,
) -> None:
    result = _run_without_endpoint(tmp_path, tmp_path / "out")

    assert result == {"code": 0, "sdk_loaded": False, "provider": "ProxyTracerProvider"}
    assert (tmp_path / "out" / "summary.md").is_file()


def _normalised_transcripts(out: Path) -> list[Any]:
    def drop_latency(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: drop_latency(v) for k, v in value.items() if k != "latency_s"}
        if isinstance(value, list):
            return [drop_latency(v) for v in value]
        return value

    lines = (out / "transcripts.jsonl").read_text(encoding="utf-8").splitlines()
    return [drop_latency(json.loads(line)) for line in lines]


def _normalised_summary(out: Path) -> str:
    text = (out / "summary.md").read_text(encoding="utf-8")
    return re.sub(r"p(50|95) \d+\.\d s", r"p\1 _ s", text)


def test_eval_run_with_sdk_provider_recording_writes_the_same_transcripts_and_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, otel_spans: Any
) -> None:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider

    from weather_pricer_mcp.evals.__main__ import main

    off, on = tmp_path / "off", tmp_path / "on"
    assert _run_without_endpoint(tmp_path, off)["code"] == 0
    assert isinstance(trace.get_tracer_provider(), TracerProvider)
    for name in ("OLLAMA_HOST", "AWS_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PRICER_URL", PRICER_URL)
    route_httpx(monkeypatch, Router(FakeOllama(chat=[(200, chat_reply(ANSWER))]), pricer_up=True))

    code = main([*_argv(tmp_path, on), "--ollama-url", OLLAMA_URL])

    assert code == 0
    assert _normalised_transcripts(on) == _normalised_transcripts(off)
    assert _normalised_summary(on) == _normalised_summary(off)


# --- the spec 003 golden summaries, rendered with the SDK provider active ----------------------
# The result builders are copied from test_eval_no_judge (test modules import no test module,
# spec 006); the golden files are not changed.


def _skipped(case_id: str, outcome: Outcome, error: str) -> CaseResult:
    base = case_result(case_id, passed=False, latency_s=0.5)
    transcript = base.transcript.model_copy(update={"outcome": outcome, "error": error})
    return replace(base, transcript=transcript, judge=JudgeResult.not_judged())


def _judged_results() -> list[CaseResult]:
    return [
        case_result(
            "numeric-1",
            "numeric",
            input_tokens=12000,
            output_tokens=800,
            judge_input_tokens=3000,
            judge_output_tokens=150,
            latency_s=4.0,
        ),
        case_result(
            "tool-1", "tool_use", passed=False, failed_grader="traceability", latency_s=2.5
        ),
        case_result("explain-1", "explanation", passed=False, judge_score=3, latency_s=6.0),
        case_result("numeric-1", "numeric", repeat=2, latency_s=3.0),
    ]


def _not_judged_results() -> list[CaseResult]:
    return [
        _skipped("numeric-1", Outcome.MODEL_ERROR, "EvalModelError: Ollama returned 500"),
        _skipped("guard-1", Outcome.REFUSED, "refused"),
        case_result("explain-1", "explanation", latency_s=1.5),
    ]


@pytest.mark.parametrize(
    ("golden", "build"),
    [("summary_judged.md", _judged_results), ("summary_not_judged.md", _not_judged_results)],
)
def test_summary_md_with_sdk_provider_active_is_byte_for_byte_the_golden(
    golden: str, build: Any, tmp_path: Path, otel_spans: Any
) -> None:
    expected = (FIXTURES_DIR / golden).read_bytes().replace(b"\r\n", b"\n")

    summary = summarise(build(), make_meta(), load_prices_file(tmp_path))

    assert render_summary_md(summary).encode("utf-8") == expected
