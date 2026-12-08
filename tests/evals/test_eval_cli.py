"""Spec 002 CLI checks before any paid call (code review round 1): --only, pricer, output dir."""

import json
from pathlib import Path

import pytest
from eval_support import BASE_CASE

from weather_pricer_mcp.evals.__main__ import _default_out, _prepare_out, main
from weather_pricer_mcp.evals.errors import EvalConfigError

AWS_VARS = ("AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY", "AWS_SESSION_TOKEN")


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


def _files(tmp_path: Path) -> tuple[Path, Path]:
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({**BASE_CASE, "id": "c1"}) + "\n", encoding="utf-8")
    prices = tmp_path / "prices.toml"
    prices.write_text('[source]\nurl = "u"\nretrieved = "r"\n', encoding="utf-8")
    return cases, prices


@pytest.mark.usefixtures("fake_aws")
def test_cli_unknown_only_id_fails_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PRICER_URL", "http://127.0.0.1:9")
    cases, prices = _files(tmp_path)
    out = tmp_path / "out"

    code = main(
        ["run", "--cases", str(cases), "--prices", str(prices), "--out", str(out), "--only", "zz"]
    )

    assert code == 1
    assert "zz" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.usefixtures("fake_aws")
def test_cli_pricer_not_running_fails_before_any_case_naming_pricer_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PRICER_URL", "http://127.0.0.1:9")  # nothing listens on port 9
    cases, prices = _files(tmp_path)
    out = tmp_path / "out"

    code = main(["run", "--cases", str(cases), "--prices", str(prices), "--out", str(out)])

    assert code == 1
    assert "PRICER_URL" in capsys.readouterr().err
    assert not out.exists()


def test_default_out_is_safe_for_file_systems() -> None:
    out = _default_out("anthropic.claude-sonnet-5-5-v1:0")

    assert out.parent == Path("evals/results")
    assert ":" not in out.name
    assert out.name.endswith("claude-sonnet-5-5-v1-0")


def test_prepare_out_refuses_a_non_empty_directory(tmp_path: Path) -> None:
    (tmp_path / "old.txt").write_text("x", encoding="utf-8")

    with pytest.raises(EvalConfigError, match="not empty"):
        _prepare_out(tmp_path)


def test_progress_writer_appends_one_json_line_per_transcript(tmp_path: Path) -> None:
    from eval_support import make_transcript

    from weather_pricer_mcp.evals.__main__ import _progress_writer

    raw = tmp_path / "raw-transcripts.jsonl"
    write = _progress_writer(raw)

    write(make_transcript("q", "a", case_id="c1"))
    write(make_transcript("q", "b", case_id="c2"))

    lines = raw.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["case_id"] for line in lines] == ["c1", "c2"]


@pytest.mark.anyio
async def test_grade_and_judge_skips_the_judge_for_runs_that_did_not_answer() -> None:
    from eval_support import (
        JUDGE_ID,
        ScriptedModelClient,
        make_case,
        make_transcript,
        text_response,
    )

    from weather_pricer_mcp.evals.__main__ import grade_and_judge
    from weather_pricer_mcp.evals.transcript import Outcome

    cases = [make_case(id="refused"), make_case(id="answered")]
    transcripts = [
        make_transcript("q", "", case_id="refused", outcome=Outcome.REFUSED),
        make_transcript("q", "No numbers.", case_id="answered"),
    ]
    client = ScriptedModelClient([text_response('{"score": 5, "reason": "ok"}')])

    results = await grade_and_judge(transcripts, cases, client, "", JUDGE_ID)

    assert len(client.requests) == 1  # only the answered run was judged
    assert results[0].judge.skipped
    assert not results[0].passed
    assert results[1].judge.score == 5
