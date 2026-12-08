"""Spec 002 "Report" and "Judge calibration": summary numbers, summary.md and the run files."""

import json
from pathlib import Path

import pytest
from eval_support import JUDGE_ID, MODEL_ID, case_result, load_prices_file, make_meta

from weather_pricer_mcp.evals.errors import EvalConfigError
from weather_pricer_mcp.evals.report import (
    CaseResult,
    load_prices,
    render_summary_md,
    summarise,
    write_run,
)

# --- pass rates ------------------------------------------------------------------------------


def test_summarise_pass_rate_overall_and_spread_across_repeats(tmp_path: Path) -> None:
    results = [
        case_result("a", repeat=1, passed=True),
        case_result("b", repeat=1, passed=True),
        case_result("a", repeat=2, passed=True),
        case_result("b", repeat=2, passed=False, failed_grader="mentions"),
    ]

    summary = summarise(results, make_meta(repeats=2), load_prices_file(tmp_path))

    assert summary.pass_rate == pytest.approx(0.75, abs=1e-12)  # 3 of 4
    assert summary.repeat_pass_rates == pytest.approx([1.0, 0.5], abs=1e-12)  # 2/2, 1/2


def test_summary_md_has_per_category_and_per_case_pass_counts(tmp_path: Path) -> None:
    results = [
        case_result("tool-1", "tool_use", repeat=1, passed=True),
        case_result("tool-1", "tool_use", repeat=2, passed=False, failed_grader="trajectory"),
        case_result("num-1", "numeric", repeat=1, passed=True),
        case_result("num-1", "numeric", repeat=2, passed=True),
    ]
    summary = summarise(results, make_meta(repeats=2), load_prices_file(tmp_path))

    lines = render_summary_md(summary).splitlines()

    def has_line(*parts: str) -> bool:
        return any(all(p in line for p in parts) for line in lines)

    assert has_line("tool_use", "1/2")
    assert has_line("numeric", "2/2")
    assert has_line("tool-1", "1/2")
    assert has_line("num-1", "2/2")


def test_summarise_counts_failures_per_grader_including_the_judge(tmp_path: Path) -> None:
    results = [
        case_result("a", passed=False, failed_grader="traceability"),
        case_result("b", passed=False, failed_grader="traceability"),
        case_result("c", passed=False, judge_score=3),
        case_result("d", passed=True),
    ]

    summary = summarise(results, make_meta(), load_prices_file(tmp_path))

    assert summary.grader_failures["traceability"] == 2
    assert summary.grader_failures["judge"] == 1
    assert summary.grader_failures.get("trajectory", 0) == 0
    md = render_summary_md(summary)
    assert any("traceability" in line and "2" in line for line in md.splitlines())


# --- latency, tokens and cost ----------------------------------------------------------------


def test_summarise_latency_p50_p95_nearest_rank(tmp_path: Path) -> None:
    # Nearest rank on 1..20 s: p50 is the 10th value, p95 the 19th (ceil(0.95 * 20)).
    results = [case_result(f"c{i}", latency_s=float(i)) for i in range(20, 0, -1)]

    summary = summarise(results, make_meta(), load_prices_file(tmp_path))

    assert summary.latency_p50_s == pytest.approx(10.0, abs=1e-12)
    assert summary.latency_p95_s == pytest.approx(19.0, abs=1e-12)


def test_summarise_single_result_latency_percentiles_are_that_value(tmp_path: Path) -> None:
    summary = summarise([case_result("a", latency_s=3.5)], make_meta(), load_prices_file(tmp_path))

    assert summary.latency_p50_s == pytest.approx(3.5, abs=1e-12)
    assert summary.latency_p95_s == pytest.approx(3.5, abs=1e-12)


def test_summarise_cost_estimate_known_answer(tmp_path: Path) -> None:
    # Hand calculation with PRICES_TOML (USD per million tokens):
    #   model under test: 2 x 500,000 in at 3.0 = 3.00; 2 x 100,000 out at 15.0 = 3.00
    #   judge:            2 x  50,000 in at 15.0 = 1.50; 2 x  10,000 out at 75.0 = 1.50
    #   total 9.00 USD.
    results = [
        case_result(
            cid,
            input_tokens=500_000,
            output_tokens=100_000,
            judge_input_tokens=50_000,
            judge_output_tokens=10_000,
        )
        for cid in ("a", "b")
    ]

    summary = summarise(results, make_meta(), load_prices_file(tmp_path))

    assert summary.cost_estimate_usd == pytest.approx(9.00, abs=1e-9)
    md = render_summary_md(summary)
    assert "9.00" in md
    assert "estimate" in md.lower()
    assert "https://aws.amazon.com/bedrock/pricing/" in md
    assert "2026-12-08" in md


def test_summarise_model_missing_from_price_table_gives_cost_na(tmp_path: Path) -> None:
    results = [case_result("a", input_tokens=1000, output_tokens=100)]
    meta = make_meta(model_id="anthropic.claude-unknown-9")

    summary = summarise(results, meta, load_prices_file(tmp_path))

    assert summary.cost_estimate_usd is None
    assert "n/a" in render_summary_md(summary)


def test_load_prices_missing_file_raises_naming_the_path(tmp_path: Path) -> None:
    with pytest.raises(EvalConfigError, match="nope.toml"):
        load_prices(tmp_path / "nope.toml")


# --- metadata --------------------------------------------------------------------------------


def test_summary_md_states_models_efforts_region_repeats_and_versions(tmp_path: Path) -> None:
    meta = make_meta(repeats=3)
    summary = summarise([case_result("a")], meta, load_prices_file(tmp_path))

    md = render_summary_md(summary)

    for value in (
        MODEL_ID,
        JUDGE_ID,
        "medium",
        "high",
        "eu-west-1",
        "pricer-abc1234",
        "def5678",
        "a" * 64,
    ):
        assert value in md, value
    assert any("epeats" in line and "3" in line for line in md.splitlines())


# --- judge calibration -----------------------------------------------------------------------


def _calibration(disagreements: int) -> list[CaseResult]:
    # 10 calibration cases; the first `disagreements` judge scores are 2 away from the human's.
    return [
        case_result(f"cal-{i}", judge_score=2 if i < disagreements else 4, human_score=4)
        for i in range(10)
    ]


def test_summary_md_calibration_two_of_ten_disagreeing_is_trusted(tmp_path: Path) -> None:
    summary = summarise(_calibration(2), make_meta(), load_prices_file(tmp_path))

    md = render_summary_md(summary)

    assert "8/10" in md  # within +-1 and exact are both 8 of 10
    assert "not trusted" not in md.lower()


def test_summary_md_calibration_three_of_ten_disagreeing_is_not_trusted(tmp_path: Path) -> None:
    summary = summarise(_calibration(3), make_meta(), load_prices_file(tmp_path))

    md = render_summary_md(summary)

    assert "7/10" in md
    assert "not trusted" in md.lower()


# --- result lines and the run directory -----------------------------------------------------


def test_case_result_line_has_the_spec_example_shape() -> None:
    line = case_result("price-jan-2024", input_tokens=10, output_tokens=5).to_result_line()

    assert line["id"] == "price-jan-2024"
    assert line["passed"] is True
    assert line["graders"]["trajectory"] == "pass"
    assert line["graders"]["traceability"] == "pass"
    assert line["graders"]["mentions"] == "pass"
    assert line["graders"]["judge"]["score"] == 5
    assert "reason" in line["graders"]["judge"]
    assert line["tool_calls"] == 0
    assert line["input_tokens"] == 10
    assert line["output_tokens"] == 5
    assert "latency_s" in line
    json.dumps(line)  # serialisable as one JSONL line


def test_case_result_line_failed_grader_says_fail() -> None:
    line = case_result("a", passed=False, failed_grader="traceability").to_result_line()

    assert line["passed"] is False
    assert str(line["graders"]["traceability"]).startswith("fail")


def test_write_run_writes_transcripts_jsonl_and_summary_md_atomically(tmp_path: Path) -> None:
    results = [
        case_result("a", repeat=1),
        case_result("a", repeat=2),
        case_result("b", repeat=1),
        case_result("b", repeat=2),
    ]
    summary = summarise(results, make_meta(repeats=2), load_prices_file(tmp_path))
    out = tmp_path / "evals" / "results" / "20261208T120000-sonnet"

    write_run(out, results, summary)

    lines = (out / "transcripts.jsonl").read_text(encoding="utf-8").splitlines()
    pairs = sorted((json.loads(x)["case_id"], json.loads(x)["repeat"]) for x in lines)
    assert pairs == [("a", 1), ("a", 2), ("b", 1), ("b", 2)]
    assert json.loads(lines[0])["outcome"] == "answered"
    assert (out / "summary.md").read_text(encoding="utf-8") == render_summary_md(summary)
    leftovers = [p.name for p in out.iterdir() if "tmp" in p.name.lower()]
    assert leftovers == []


def _not_judged(case_id: str, human_score: int | None = None) -> CaseResult:
    from dataclasses import replace

    from weather_pricer_mcp.evals.judge import JudgeResult
    from weather_pricer_mcp.evals.transcript import Outcome

    base = case_result(case_id, passed=False, human_score=human_score)
    transcript = base.transcript.model_copy(update={"outcome": Outcome.MODEL_ERROR})
    return replace(base, transcript=transcript, judge=JudgeResult.not_judged())


def test_not_judged_runs_are_not_judge_failures_or_calibration_disagreements(
    tmp_path: Path,
) -> None:
    results = [_not_judged("a", human_score=4), case_result("b", human_score=4, judge_score=4)]

    summary = summarise(results, make_meta(), load_prices_file(tmp_path))

    assert summary.grader_failures.get("judge", 0) == 0
    assert summary.calibration is not None
    assert summary.calibration.n == 1
    assert summary.calibration.within_one == 1
    (failure,) = summary.failures
    assert not any(r.startswith("judge") for r in failure[2])
    assert results[0].to_result_line()["graders"]["judge"]["skipped"] is True
