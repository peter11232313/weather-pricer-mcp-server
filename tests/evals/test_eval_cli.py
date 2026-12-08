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


# --- calibrate (spec 002 amendment A) -------------------------------------------------------


def _calibration_files(tmp_path: Path, scores: list[int | None]) -> tuple[Path, Path]:
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({**BASE_CASE, "id": "c1"}) + "\n", encoding="utf-8")
    calibration = tmp_path / "calibration.jsonl"
    lines = [
        json.dumps({"id": f"cal-{i}", "case_id": "c1", "answer": "No price.", "human_score": s})
        for i, s in enumerate(scores, start=1)
    ]
    calibration.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cases, calibration


@pytest.mark.usefixtures("fake_aws")
def test_cli_calibrate_unscored_entry_exits_1_naming_ids_before_any_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from weather_pricer_mcp.evals import bedrock

    def no_client(settings: object) -> object:
        raise AssertionError("the client must not be built when entries are unscored")

    monkeypatch.setattr(bedrock, "client_from_settings", no_client)
    cases, calibration = _calibration_files(tmp_path, [4, None, None])
    out = tmp_path / "out"

    code = main(
        [
            "calibrate",
            "--cases",
            str(cases),
            "--calibration",
            str(calibration),
            "--out",
            str(out),
        ]
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "cal-2" in err
    assert "cal-3" in err
    assert "cal-1" not in err
    assert not out.exists()


@pytest.mark.usefixtures("fake_aws")
def test_cli_calibrate_offline_writes_calibration_md_without_a_pricer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from eval_support import JUDGE_ID, ScriptedModelClient, text_response

    from weather_pricer_mcp.evals import bedrock

    monkeypatch.setenv("PRICER_URL", "http://127.0.0.1:9")  # nothing listens: no pricer needed
    verdicts = ['{"score": 4, "reason": "ok"}', '{"score": 2, "reason": "off by two"}']
    client = ScriptedModelClient([text_response(v) for v in verdicts])
    monkeypatch.setattr(bedrock, "client_from_settings", lambda settings: client)
    cases, calibration = _calibration_files(tmp_path, [4, 4])
    out = tmp_path / "out"

    code = main(
        [
            "calibrate",
            "--cases",
            str(cases),
            "--calibration",
            str(calibration),
            "--judge",
            JUDGE_ID,
            "--out",
            str(out),
        ]
    )

    assert code == 0
    assert len(client.requests) == 2
    assert all(r.model == JUDGE_ID for r in client.requests)
    md = (out / "calibration.md").read_text(encoding="utf-8")
    assert "1/2" in md  # within ±1: the score of 2 against the owner's 4 is outside
    assert "cal-2" in md


@pytest.mark.usefixtures("fake_aws")
def test_cli_calibrate_empty_file_exits_1_before_aws_or_any_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Code review of amendment A: an empty file must not reach the AWS preflight.
    from weather_pricer_mcp.evals import bedrock

    def never(*args: object) -> object:
        raise AssertionError("AWS must not be touched for an empty calibration file")

    monkeypatch.setattr(bedrock, "bedrock_preflight", never)
    monkeypatch.setattr(bedrock, "client_from_settings", never)
    cases, calibration = _calibration_files(tmp_path, [])
    out = tmp_path / "out"

    code = main(
        ["calibrate", "--cases", str(cases), "--calibration", str(calibration), "--out", str(out)]
    )

    assert code == 1
    assert "no entries" in capsys.readouterr().err
    assert not out.exists()
