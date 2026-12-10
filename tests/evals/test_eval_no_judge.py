"""Spec 003 `--no-judge`: the deterministic-only pass rule, no judge call, the report labels and
the Ollama run metadata; plus golden guards that a judged run's report does not change.

The golden files tests/fixtures/summary_judged.md and summary_not_judged.md were generated from
the spec 002 report code before any spec 003 change, from the fixed results built below. Both
are judged runs (`RunMeta` defaults); the second holds runs the judge skipped because they had
already failed (``JudgeResult.not_judged``), which a judged run can contain too.
"""

import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from eval_support import (
    FIXTURES_DIR,
    JUDGE_ID,
    PRICES_TOML,
    case_result,
    grader,
    load_prices_file,
    make_case,
    make_meta,
    make_transcript,
)
from ollama_support import DIGEST, MODEL, VERSION
from weather_pricer_mcp.evals.graders import case_passed
from weather_pricer_mcp.evals.judge import JudgeResult
from weather_pricer_mcp.evals.model import ModelRequest, ModelResponse
from weather_pricer_mcp.evals.report import CaseResult, render_summary_md, summarise
from weather_pricer_mcp.evals.transcript import Outcome

OLLAMA_OPTIONS: dict[str, Any] = {"num_ctx": 32768, "temperature": 0, "seed": 42}


class NeverCalledJudge:
    """A `ModelClient` that fails the test if anything asks it for a judgement."""

    async def create(self, req: ModelRequest) -> ModelResponse:
        raise AssertionError(f"the judge must not be called with --no-judge (asked {req.model})")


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


def _render(results: list[CaseResult], tmp_path: Path, **meta: Any) -> str:
    summary = summarise(results, make_meta(**meta), load_prices_file(tmp_path))
    return render_summary_md(summary)


# --- golden guards (green on purpose) -------------------------------------------------------


@pytest.mark.parametrize(
    ("golden", "build"),
    [("summary_judged.md", _judged_results), ("summary_not_judged.md", _not_judged_results)],
)
def test_summary_md_judged_run_is_byte_for_byte_the_spec_002_report(
    golden: str, build: Any, tmp_path: Path
) -> None:
    expected = (FIXTURES_DIR / golden).read_bytes()
    # core.autocrlf may check the golden out with CRLF; the report itself is written with LF.
    expected = expected.replace(b"\r\n", b"\n")

    assert _render(build(), tmp_path).encode("utf-8") == expected


# --- the pass rule --------------------------------------------------------------------------

ALL_PASS = ("trajectory", "traceability", "mentions")


@pytest.mark.parametrize(
    ("outcome", "failed", "expected"),
    [
        (Outcome.ANSWERED, None, True),
        (Outcome.ANSWERED, "traceability", False),
        (Outcome.ANSWERED, "trajectory", False),
        (Outcome.MODEL_ERROR, None, False),
        (Outcome.MAX_TOKENS, None, False),
        (Outcome.REFUSED, None, False),
    ],
)
def test_case_passed_deterministic_only_is_answered_and_every_grader_passed(
    outcome: Outcome, failed: str | None, expected: bool
) -> None:
    case = make_case()
    transcript = make_transcript(case.question, "answer", outcome=outcome)
    graders = [grader(n, n != failed) for n in ALL_PASS]

    passed = case_passed(
        case, transcript, graders, JudgeResult.not_judged(), deterministic_only=True
    )

    assert passed is expected


def test_case_passed_judged_rule_still_fails_a_not_judged_result() -> None:
    case = make_case()
    transcript = make_transcript(case.question, "answer")
    graders = [grader(n) for n in ALL_PASS]

    passed = case_passed(
        case, transcript, graders, JudgeResult.not_judged(), deterministic_only=False
    )

    assert passed is False


# --- grade_and_judge(no_judge=True) ---------------------------------------------------------


@pytest.mark.anyio
async def test_grade_and_judge_no_judge_never_calls_the_judge_and_uses_deterministic_rule() -> None:
    from weather_pricer_mcp.evals.__main__ import grade_and_judge

    cases = [make_case(id="ok"), make_case(id="broken")]
    transcripts = [
        make_transcript("q", "No numbers.", case_id="ok"),
        make_transcript("q", "", case_id="broken", outcome=Outcome.MODEL_ERROR),
    ]

    results = await grade_and_judge(
        transcripts, cases, NeverCalledJudge(), "", JUDGE_ID, no_judge=True
    )

    assert [r.judge for r in results] == [JudgeResult.not_judged()] * 2
    assert [r.passed for r in results] == [True, False]


# --- the report -----------------------------------------------------------------------------


def _no_judge_md(tmp_path: Path, **meta: Any) -> str:
    results = [case_result("explain-1", "explanation")]
    results = [replace(results[0], judge=JudgeResult.not_judged(), passed=True)]
    return _render(results, tmp_path, judged=False, **meta)


def test_summary_md_no_judge_says_judge_none_deterministic_only(tmp_path: Path) -> None:
    md = _no_judge_md(tmp_path)

    assert "judge: none (deterministic-only)" in md.lower()


def test_summary_md_no_judge_pass_rate_heading_is_deterministic_only(tmp_path: Path) -> None:
    md = _no_judge_md(tmp_path)

    headings = [line.lower() for line in md.splitlines() if line.startswith("#")]
    assert any("deterministic-only pass rate" in h for h in headings)


def test_summary_md_judged_run_has_no_deterministic_only_label(tmp_path: Path) -> None:
    md = _render(_judged_results(), tmp_path)

    assert "deterministic-only" not in md.lower()


def test_run_meta_new_fields_default_to_a_judged_bedrock_run() -> None:
    meta = make_meta()

    assert meta.provider == "bedrock"
    assert meta.judged is True
    assert meta.ollama_version is None
    assert meta.model_digest is None
    assert meta.options is None


def _ollama_md(tmp_path: Path) -> str:
    # The price table even lists the local model: a local run must still not be priced.
    prices = PRICES_TOML + f'\n[models."{MODEL}"]\ninput_usd_per_mtok = 1.0\n'
    prices += "output_usd_per_mtok = 2.0\n"
    results = [case_result("explain-1", "explanation", input_tokens=9000, output_tokens=700)]
    results = [replace(results[0], judge=JudgeResult.not_judged(), passed=True)]
    meta = make_meta(
        model_id=MODEL,
        model_effort="n/a (ollama)",
        provider="ollama",
        judged=False,
        ollama_version=VERSION,
        model_digest=DIGEST,
        options=OLLAMA_OPTIONS,
    )
    summary = summarise(results, meta, load_prices_file(tmp_path, prices))
    return render_summary_md(summary)


def test_summary_md_ollama_run_names_provider_version_and_digest(tmp_path: Path) -> None:
    md = _ollama_md(tmp_path)

    assert re.search(r"provider\W+ollama", md, re.IGNORECASE)
    assert VERSION in md
    assert DIGEST in md


def test_summary_md_ollama_run_names_the_options_sent(tmp_path: Path) -> None:
    md = _ollama_md(tmp_path)

    assert re.search(r"num_ctx\W+32768", md)
    assert re.search(r"temperature\W+0\b", md)
    assert re.search(r"seed\W+42\b", md)


def test_summary_md_ollama_run_cost_is_none_local_not_us_dollars(tmp_path: Path) -> None:
    md = _ollama_md(tmp_path)

    assert "cost: none (local)" in md.lower()
    assert "US$" not in md


# --- review round 1: a Bedrock run without a judge -------------------------------------------


def test_summarise_bedrock_no_judge_prices_model_tokens_only(tmp_path: Path) -> None:
    results = [
        replace(
            case_result("explain-1", "explanation", input_tokens=1_000_000, output_tokens=200_000),
            judge=JudgeResult.not_judged(),
        )
    ]

    summary = summarise(results, make_meta(judged=False), load_prices_file(tmp_path))

    # Sonnet 5.5 in the test price table: US$3 in, US$15 out per million tokens; no judge cost.
    assert summary.cost_estimate_usd == pytest.approx(3.0 + 0.2 * 15.0)
    assert "US$6.00" in render_summary_md(summary)


def test_summary_md_no_judge_judge_failures_row_says_not_run(tmp_path: Path) -> None:
    md = _no_judge_md(tmp_path)

    assert "| judge | not run |" in md
