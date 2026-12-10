"""Spec 003 AC "Integration": a real Ollama, the jar pricer and the owner's chosen model.

Manual, never in CI, and slow (about 15 minutes per two-turn case on a laptop CPU). Start Ollama
with the model pulled (``ollama pull qwen3.5:4b``) and the pricer jar (see
test_live_pricer.py), then::

    OLLAMA_EVAL_MODEL=qwen3.5:4b PRICER_URL=http://127.0.0.1:8080 pytest -q -m ollama

``OLLAMA_HOST`` picks the server (default http://localhost:11434); ``OLLAMA_SMOKE_CASE`` picks
the case for the one-case run (default: the first case in evals/cases.jsonl). Skipped when Ollama
does not answer GET /api/version, ``OLLAMA_EVAL_MODEL`` is unset, or (for the run) the pricer
does not answer GET /health. The committed smoke result under evals/reports/ comes from the CLI
with ``--only`` (one case per category), not from this test.
"""

import json
import os
import re
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.ollama

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def ollama_url() -> str:
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    if "://" not in host:
        host = f"http://{host}"
    url = host.replace("0.0.0.0", "127.0.0.1").rstrip("/")
    try:
        answer = httpx.get(f"{url}/api/version", timeout=2.0)
    except httpx.HTTPError as exc:
        pytest.skip(f"Ollama not reachable at {url}: {exc}")
    if answer.status_code != 200:
        pytest.skip(f"Ollama at {url} answered GET /api/version with {answer.status_code}")
    return url


@pytest.fixture
def model() -> str:
    name = os.environ.get("OLLAMA_EVAL_MODEL")
    if not name:
        pytest.skip("OLLAMA_EVAL_MODEL is not set")
    return name


@pytest.fixture
def pricer_url() -> str:
    url = os.environ.get("PRICER_URL")
    if not url:
        pytest.skip("PRICER_URL is not set")
    url = url.rstrip("/")
    try:
        health = httpx.get(f"{url}/health", timeout=2.0)
    except httpx.HTTPError as exc:
        pytest.skip(f"pricer not reachable at {url}: {exc}")
    if health.status_code != 200:
        pytest.skip(f"pricer at {url} answered GET /health with {health.status_code}")
    return url


def test_live_ollama_preflight_reports_version_and_digest(ollama_url: str, model: str) -> None:
    from weather_pricer_mcp.evals.ollama import ollama_preflight

    info = ollama_preflight(ollama_url, model, timeout_s=30.0)

    assert info.version
    assert re.fullmatch(r"[0-9a-f]{64}", info.digest)


def test_live_ollama_one_case_runs_to_a_summary(
    ollama_url: str, model: str, pricer_url: str, tmp_path: Path
) -> None:
    from weather_pricer_mcp.evals.__main__ import main

    cases = REPO_ROOT / "evals" / "cases.jsonl"
    first = json.loads(cases.read_text(encoding="utf-8").splitlines()[0])["id"]
    case_id = os.environ.get("OLLAMA_SMOKE_CASE", first)
    out = tmp_path / "out"

    code = main(
        ["run", "--provider", "ollama", "--no-judge", "--model", model, "--ollama-url"]
        + [ollama_url, "--cases", str(cases), "--prices", str(REPO_ROOT / "evals" / "prices.toml")]
        + ["--only", case_id, "--repeats", "1", "--out", str(out)]
    )

    assert code == 0
    md = (out / "summary.md").read_text(encoding="utf-8")
    assert "deterministic-only" in md
    assert "cost: none (local)" in md.lower()
