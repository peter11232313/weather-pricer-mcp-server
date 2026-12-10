"""Spec 003 CLI: `run --provider ollama`, `--no-judge` and the Ollama options, the preflight order,
the Ollama URL resolution, and runs without the `[evals]` extra.

Every httpx client the CLI creates is given a `MockTransport` routing /api/* to `FakeOllama` and
everything else to a fake pricer (answering GET /cities, or refusing connections). No network.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from eval_support import BASE_CASE, FIXTURES_DIR, REPO_ROOT, fixture_body
from ollama_support import (
    DIGEST,
    MODEL,
    OLLAMA_URL,
    PRICER_URL,
    VERSION,
    FakeOllama,
    chat_reply,
    ollama_body,
    timeout_of,
)
from weather_pricer_mcp.evals.__main__ import main, parse_args
from weather_pricer_mcp.evals.runner import MODEL_MAX_TOKENS

AWS_VARS = ("AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY", "AWS_SESSION_TOKEN")


class Router:
    """Routes /api/* to a fake Ollama and the rest to a fake pricer; records every request."""

    def __init__(self, ollama: FakeOllama, *, pricer_up: bool = False) -> None:
        self.ollama = ollama
        self.pricer_up = pricer_up
        self.requests: list[httpx.Request] = []

    @property
    def pricer_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if not r.url.path.startswith("/api/")]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.startswith("/api/"):
            return self.ollama.handler(request)
        if self.pricer_up and request.url.path == "/cities":
            return httpx.Response(200, json=fixture_body("cities"))
        raise httpx.ConnectError("connection refused", request=request)


def _route_httpx(monkeypatch: pytest.MonkeyPatch, router: Router) -> None:
    """Gives every httpx client without an explicit transport the router's MockTransport."""
    transport = httpx.MockTransport(router.handler)

    def patched(original: Callable[..., None]) -> Callable[..., None]:
        def init(self: Any, *args: Any, **kwargs: Any) -> None:
            if kwargs.get("transport") is None:
                kwargs["transport"] = transport
            original(self, *args, **kwargs)

        return init

    monkeypatch.setattr(httpx.Client, "__init__", patched(httpx.Client.__init__))
    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched(httpx.AsyncClient.__init__))


@pytest.fixture
def local_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """No AWS, no OLLAMA_HOST, and the fake pricer's URL."""
    for name in (*AWS_VARS, "AWS_REGION", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.setenv("PRICER_URL", PRICER_URL)


@pytest.fixture
def no_bedrock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Makes `weather_pricer_mcp.evals.bedrock` unimportable: the Ollama path must not need it."""
    import weather_pricer_mcp.evals as evals_pkg

    monkeypatch.delattr(evals_pkg, "bedrock", raising=False)
    monkeypatch.setitem(sys.modules, "weather_pricer_mcp.evals.bedrock", None)


def _files(tmp_path: Path) -> tuple[Path, Path]:
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({**BASE_CASE, "id": "c1"}) + "\n", encoding="utf-8")
    prices = tmp_path / "prices.toml"
    prices.write_text('[source]\nurl = "u"\nretrieved = "r"\n', encoding="utf-8")
    return cases, prices


def _ollama_argv(tmp_path: Path, *extra: str, url: str | None = OLLAMA_URL) -> list[str]:
    cases, prices = _files(tmp_path)
    argv = ["run", "--provider", "ollama", "--model", MODEL, "--cases", str(cases)]
    argv += ["--prices", str(prices), "--out", str(tmp_path / "out")]
    if url is not None:
        argv += ["--ollama-url", url]
    return argv + list(extra)


# --- arguments ------------------------------------------------------------------------------


def test_parse_args_run_defaults_provider_bedrock_and_spec_003_options() -> None:
    args = parse_args(["run"])

    assert args.provider == "bedrock"
    assert args.no_judge is False
    assert args.seed == 42
    assert args.num_ctx == 32768
    assert args.request_timeout == 1800
    assert args.ollama_url is None


def test_parse_args_run_reads_the_spec_003_options() -> None:
    args = parse_args(
        [
            "run",
            "--provider",
            "ollama",
            "--no-judge",
            "--seed",
            "7",
            "--num-ctx",
            "8192",
            "--request-timeout",
            "60",
            "--ollama-url",
            OLLAMA_URL,
        ]
    )

    assert (args.provider, args.no_judge, args.seed) == ("ollama", True, 7)
    assert (args.num_ctx, args.request_timeout, args.ollama_url) == (8192, 60, OLLAMA_URL)


# --- ollama without --no-judge (decision 9) -------------------------------------------------


@pytest.mark.usefixtures("local_env", "no_bedrock")
def test_cli_ollama_without_no_judge_exits_1_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    router = Router(FakeOllama())
    _route_httpx(monkeypatch, router)

    code = main(_ollama_argv(tmp_path))

    assert code == 1
    assert "--no-judge" in capsys.readouterr().err
    assert router.requests == []
    assert not (tmp_path / "out").exists()


# --- preflight ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fake", "named"),
    [
        (lambda: FakeOllama(unreachable=True), "ollama.test:11434"),
        (lambda: FakeOllama(tags={"models": []}), f"ollama pull {MODEL}"),
        (lambda: FakeOllama(show=ollama_body("show_no_tools")), "tool"),
    ],
    ids=["unreachable", "not-pulled", "no-tools"],
)
@pytest.mark.usefixtures("local_env", "no_bedrock")
def test_cli_ollama_preflight_failure_exits_1_before_pricer_check_naming_the_fix(
    fake: Callable[[], FakeOllama],
    named: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    router = Router(fake(), pricer_up=True)
    _route_httpx(monkeypatch, router)

    code = main(_ollama_argv(tmp_path, "--no-judge"))

    assert code == 1
    err = capsys.readouterr().err
    assert named in err
    assert "Traceback" not in err
    assert "PRICER_URL" not in err
    assert router.pricer_requests == []  # the pricer check never ran
    assert router.ollama.chat_bodies == []  # no case ran
    assert not (tmp_path / "out").exists()


@pytest.mark.usefixtures("local_env", "no_bedrock")
def test_cli_ollama_preflight_runs_before_the_pricer_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    router = Router(FakeOllama(), pricer_up=False)
    _route_httpx(monkeypatch, router)

    code = main(_ollama_argv(tmp_path, "--no-judge"))

    assert code == 1
    assert "PRICER_URL" in capsys.readouterr().err  # past the preflight, stopped at the pricer
    paths = [r.url.path for r in router.requests]
    assert paths[:3] == ["/api/version", "/api/tags", "/api/show"]
    assert "/cities" in paths[3:]
    assert router.ollama.chat_bodies == []


# --- the Ollama URL -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("flag", "ollama_host", "expected"),
    [
        (None, None, ("http", "localhost", 11434)),
        (None, "0.0.0.0:11434", ("http", "127.0.0.1", 11434)),
        (None, "ollama.box:11500", ("http", "ollama.box", 11500)),
        (None, "http://ollama.box:11500", ("http", "ollama.box", 11500)),
        ("http://flag.box:11434", "ollama.box:11500", ("http", "flag.box", 11434)),
    ],
)
@pytest.mark.usefixtures("local_env", "no_bedrock")
def test_cli_ollama_url_is_flag_then_ollama_host_then_default(
    flag: str | None,
    ollama_host: str | None,
    expected: tuple[str, str, int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if ollama_host is not None:
        monkeypatch.setenv("OLLAMA_HOST", ollama_host)
    router = Router(FakeOllama(unreachable=True))
    _route_httpx(monkeypatch, router)

    code = main(_ollama_argv(tmp_path, "--no-judge", url=flag))

    assert code == 1
    first = router.requests[0].url
    assert (first.scheme, first.host, first.port) == expected
    assert first.path == "/api/version"


# --- a whole local run: metadata ------------------------------------------------------------


@pytest.mark.usefixtures("local_env", "no_bedrock")
def test_cli_ollama_no_judge_run_writes_summary_with_local_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    router = Router(FakeOllama(chat=[(200, chat_reply("London only."))]), pricer_up=True)
    _route_httpx(monkeypatch, router)
    extra = ("--no-judge", "--seed", "7", "--num-ctx", "8192", "--request-timeout", "60")

    code = main(_ollama_argv(tmp_path, *extra))

    assert code == 0
    (chat,) = router.ollama.chat_bodies
    assert chat["model"] == MODEL
    assert chat["options"] == {
        "num_predict": MODEL_MAX_TOKENS,
        "num_ctx": 8192,
        "temperature": 0,
        "seed": 7,
    }
    (chat_request,) = [r for r in router.requests if r.url.path == "/api/chat"]
    assert timeout_of(chat_request)["read"] == 60
    md = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    lower = md.lower()
    assert "provider" in lower and "ollama" in lower
    assert VERSION in md
    assert DIGEST in md
    assert "num_ctx" in md and "8192" in md
    assert "temperature" in md
    assert "seed" in md
    assert "n/a (ollama)" in md  # effort is not sent to Ollama
    assert "judge: none (deterministic-only)" in lower
    assert "cost: none (local)" in lower
    assert "US$" not in md
    assert "1/1" in md


# --- bedrock unchanged ----------------------------------------------------------------------


@pytest.fixture
def fake_aws(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in AWS_VARS:
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "aws_config").write_text("", encoding="utf-8")
    (tmp_path / "aws_credentials").write_text("", encoding="utf-8")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "aws_config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws_credentials"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLEFAKE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "fake")


@pytest.mark.usefixtures("fake_aws")
def test_cli_explicit_provider_bedrock_reaches_the_pricer_check_like_the_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PRICER_URL", "http://127.0.0.1:9")  # nothing listens on port 9
    cases, prices = _files(tmp_path)
    out = tmp_path / "out"

    code = main(
        ["run", "--provider", "bedrock", "--cases", str(cases), "--prices", str(prices)]
        + ["--out", str(out)]
    )

    assert code == 1
    assert "PRICER_URL" in capsys.readouterr().err
    assert not out.exists()


# --- no [evals] extra needed locally (a fresh interpreter without anthropic) ----------------

_NO_ANTHROPIC_RUN = """
import json, sys
from pathlib import Path

sys.modules["anthropic"] = None  # as if the [evals] extra were not installed
import httpx

fixtures = Path(sys.argv[1])


def body(name):
    path = fixtures / "ollama" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))["body"]


def handler(request):
    routes = {"/api/version": "version", "/api/tags": "tags", "/api/show": "show"}
    if request.url.path in routes:
        return httpx.Response(200, json=body(routes[request.url.path]))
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


def _run_without_anthropic(
    tmp_path: Path, provider_args: list[str]
) -> subprocess.CompletedProcess[str]:
    cases, prices = _files(tmp_path)
    env = {k: v for k, v in os.environ.items() if k not in ("OLLAMA_HOST", *AWS_VARS)}
    env["PRICER_URL"] = PRICER_URL
    argv = ["run", *provider_args, "--model", MODEL, "--cases", str(cases)]
    argv += ["--prices", str(prices), "--out", str(tmp_path / "out")]
    return subprocess.run(
        [sys.executable, "-c", _NO_ANTHROPIC_RUN, str(FIXTURES_DIR), *argv],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=REPO_ROOT,
        env=env,
    )


def test_cli_ollama_no_judge_without_anthropic_gets_past_preflight(tmp_path: Path) -> None:
    done = _run_without_anthropic(
        tmp_path, ["--provider", "ollama", "--no-judge", "--ollama-url", OLLAMA_URL]
    )

    assert done.returncode == 1, done.stderr
    assert "PRICER_URL" in done.stderr  # stopped at the pricer check, after the preflight
    assert "[evals]" not in done.stderr
    assert "Traceback" not in done.stderr


def test_cli_bedrock_without_anthropic_exits_1_naming_the_evals_extra(tmp_path: Path) -> None:
    done = _run_without_anthropic(tmp_path, ["--provider", "bedrock"])

    assert done.returncode == 1
    assert "[evals]" in done.stderr
    assert "Traceback" not in done.stderr


# --- review round 1: OLLAMA_HOST without a port -----------------------------------------------


@pytest.mark.parametrize(
    ("ollama_host", "expected"),
    [
        ("0.0.0.0", "http://127.0.0.1:11434"),
        ("ollama.box", "http://ollama.box:11434"),
        ("https://ollama.box", "https://ollama.box"),  # an explicit scheme keeps its own port
    ],
)
def test_ollama_url_ollama_host_without_port_gets_11434_like_ollamas_client(
    ollama_host: str, expected: str
) -> None:
    from weather_pricer_mcp.evals.__main__ import ollama_url

    assert ollama_url(None, {"OLLAMA_HOST": ollama_host}) == expected


# --- final review: --repeats below 1 ---------------------------------------------------------


@pytest.mark.parametrize(
    "provider_args",
    [["--provider", "ollama", "--no-judge"], ["--provider", "bedrock"]],
    ids=["ollama", "bedrock"],
)
@pytest.mark.usefixtures("local_env", "fake_aws")
def test_cli_repeats_0_exits_1_before_any_request(
    provider_args: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    router = Router(FakeOllama(), pricer_up=True)
    _route_httpx(monkeypatch, router)
    cases, prices = _files(tmp_path)
    argv = ["run", *provider_args, "--model", MODEL, "--cases", str(cases)]
    argv += ["--prices", str(prices), "--out", str(tmp_path / "out")]
    argv += ["--ollama-url", OLLAMA_URL, "--repeats", "0"]

    code = main(argv)

    assert code == 1
    assert "--repeats must be at least 1" in capsys.readouterr().err
    assert router.requests == []
    assert not (tmp_path / "out").exists()
