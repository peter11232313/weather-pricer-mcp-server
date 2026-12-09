"""Spec 002 amendment A: judge calibration on fixed answers (`evals/calibration.jsonl`).

Covers the loader, the real calibration file, `calibrate` known answers, the judge requests it
sends, and `calibration.md`. Offline: a scripted model client, recorded pricer fixtures.
"""

import hashlib
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from mcp.client import Client
from mcp.types import TextContent

from eval_support import (
    JUDGE_ID,
    PRICE_TOOL_ARGS,
    REPO_ROOT,
    FixturePricer,
    ScriptedModelClient,
    fixture_body,
    make_case,
    make_transcript,
    text_response,
    tool_call,
)
from weather_pricer_mcp.evals.cases import Case, load_cases
from weather_pricer_mcp.evals.errors import EvalConfigError, EvalError
from weather_pricer_mcp.evals.graders import grade_traceability
from weather_pricer_mcp.evals.judge import JUDGE_PROMPT, build_judge_request
from weather_pricer_mcp.evals.model import ModelResponse
from weather_pricer_mcp.evals.transcript import ToolCall
from weather_pricer_mcp.server import build_server

if TYPE_CHECKING:
    from weather_pricer_mcp.evals.calibration import CalibrationEntry, CalibrationResult

# The amendment's new names (weather_pricer_mcp.evals.calibration, CalibrationFileError,
# tools.read_methods_text) are imported inside the tests, so this file collects before they exist.

CASES_FILE = REPO_ROOT / "evals" / "cases.jsonl"
CALIBRATION_FILE = REPO_ROOT / "evals" / "calibration.jsonl"

METHODS_TEXT = "Burn uses the historical seasons as they are."

CASES: list[Case] = [
    make_case(id="c1", category="numeric"),
    make_case(id="c2", category="caveats", question="Is the variance ratio evidence?"),
]

BASE_ENTRY: dict[str, Any] = {
    "id": "cal-x",
    "case_id": "c1",
    "answer": "Burn gives £460.55.",
    "human_score": 4,
}

PARIS_ERROR = (
    "404 city_not_found: no settlement currency configured for city: paris; "
    "configured cities: london"
)


def _entry(**overrides: Any) -> str:
    return json.dumps({**BASE_ENTRY, **overrides}, ensure_ascii=False)


def _without(key: str, **overrides: Any) -> str:
    entry = {**BASE_ENTRY, **overrides}
    del entry[key]
    return json.dumps(entry)


def _write(path: Path, lines: Sequence[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _entries(scores: Sequence[int | None], case_id: str = "c1") -> list["CalibrationEntry"]:
    from weather_pricer_mcp.evals.calibration import CalibrationEntry

    return [
        CalibrationEntry.model_validate(
            {"id": f"cal-{i}", "case_id": case_id, "answer": f"Answer {i}.", "human_score": s}
        )
        for i, s in enumerate(scores)
    ]


async def _calibrate(
    entries: Sequence["CalibrationEntry"], client: ScriptedModelClient
) -> "CalibrationResult":
    # Owner OK 2026-12-08: the helper had lost its body and called itself.
    from weather_pricer_mcp.evals.calibration import calibrate

    return await calibrate(entries, CASES, client, methods_text=METHODS_TEXT, judge_id=JUDGE_ID)


def _render(result: "CalibrationResult") -> str:
    from weather_pricer_mcp.evals.calibration import render_calibration_md

    return render_calibration_md(result)


def _verdict(score: int) -> ModelResponse:
    return text_response(json.dumps({"score": score, "reason": f"judged {score}"}))


def _request_text(client: ScriptedModelClient, index: int) -> str:
    return str(client.requests[index].messages[0]["content"])


# --- errors ---------------------------------------------------------------------------------


def test_calibration_file_error_is_an_eval_error() -> None:
    from weather_pricer_mcp.evals.errors import CalibrationFileError

    assert issubclass(CalibrationFileError, EvalError)


# --- AC "Calibration file": the loader ------------------------------------------------------


def test_load_calibration_keeps_order_and_accepts_null_score_note_and_tool_calls(
    tmp_path: Path,
) -> None:
    from weather_pricer_mcp.evals.calibration import load_calibration

    lines = [
        _entry(id="b", human_score=None),
        _entry(
            id="a",
            case_id="c2",
            note="good: quotes the error",
            tool_calls=[
                {"name": "list_cities"},
                {"name": "price_contract", "arguments": {"city": "paris"}, "error": PARIS_ERROR},
            ],
        ),
    ]

    entries = load_calibration(_write(tmp_path / "calibration.jsonl", lines), CASES)

    assert [e.id for e in entries] == ["b", "a"]
    assert entries[0].human_score is None
    assert entries[0].note is None
    assert entries[0].tool_calls == []
    assert entries[1].human_score == 4
    assert entries[1].note == "good: quotes the error"
    first, second = entries[1].tool_calls
    assert (first.name, first.arguments, first.error) == ("list_cities", {}, None)
    assert (second.name, second.arguments, second.error) == (
        "price_contract",
        {"city": "paris"},
        PARIS_ERROR,
    )


@pytest.mark.parametrize(
    ("line", "names"),
    [
        (_entry(id="bad", hint="x"), ["bad", "hint"]),
        (_entry(id="bad", case_id="no-such-case"), ["bad", "no-such-case"]),
        (_entry(id="bad", human_score=0), ["bad", "human_score"]),
        (_entry(id="bad", human_score=6), ["bad", "human_score"]),
        (_entry(id="bad", human_score="4"), ["bad", "human_score"]),
        (_entry(id="bad", answer=""), ["bad", "answer"]),
        (_entry(id="bad", answer="   \n "), ["bad", "answer"]),
        (_without("human_score", id="bad"), ["bad", "human_score"]),
        (_entry(id="good"), ["good", "duplicate"]),
        (_entry(id="bad", tool_calls=[{"name": "get_weather"}]), ["bad", "tool_calls"]),
    ],
    ids=[
        "unknown-field",
        "unknown-case-id",
        "score-0",
        "score-6",
        "score-string",
        "empty-answer",
        "blank-answer",
        "missing-score-key",
        "duplicate-id",
        "unknown-tool",
    ],
)
def test_load_calibration_invalid_entry_raises_naming_file_line_and_id(
    line: str, names: list[str], tmp_path: Path
) -> None:
    from weather_pricer_mcp.evals.calibration import load_calibration
    from weather_pricer_mcp.evals.errors import CalibrationFileError

    path = _write(tmp_path / "calibration.jsonl", [_entry(id="good"), line])

    with pytest.raises(CalibrationFileError) as info:
        load_calibration(path, CASES)

    message = str(info.value)
    assert "calibration.jsonl" in message
    assert "line 2" in message
    for name in names:
        assert name in message, name


def test_load_calibration_bad_json_raises_naming_the_line(tmp_path: Path) -> None:
    from weather_pricer_mcp.evals.calibration import load_calibration
    from weather_pricer_mcp.evals.errors import CalibrationFileError

    path = _write(tmp_path / "calibration.jsonl", [_entry(id="a"), "{not json"])

    with pytest.raises(CalibrationFileError, match="line 2"):
        load_calibration(path, CASES)


def test_load_calibration_missing_file_raises_naming_the_path(tmp_path: Path) -> None:
    from weather_pricer_mcp.evals.calibration import load_calibration
    from weather_pricer_mcp.evals.errors import CalibrationFileError

    with pytest.raises(CalibrationFileError, match="nope.jsonl"):
        load_calibration(tmp_path / "nope.jsonl", CASES)


def test_unscored_ids_lists_null_scores_in_file_order() -> None:
    from weather_pricer_mcp.evals.calibration import unscored_ids

    entries = _entries([4, None, 2, None])

    assert unscored_ids(entries) == ["cal-1", "cal-3"]


# --- AC "Real calibration file" --------------------------------------------------------------


def test_calibration_file_has_10_entries_across_4_categories_with_known_case_ids() -> None:
    from weather_pricer_mcp.evals.calibration import load_calibration

    cases = load_cases(CASES_FILE)
    entries = load_calibration(CALIBRATION_FILE, cases)

    by_id = {c.id: c for c in cases}
    assert len(entries) >= 10
    assert all(e.case_id in by_id for e in entries)
    categories = {by_id[e.case_id].category for e in entries}
    assert len(categories) >= 4, sorted(c.value for c in categories)


# Tool arguments that produced the backtest fixtures (see each fixture's "request").
BACKTEST_ARGS: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "daily_hdd_decimals": 1,
    "first_season_year": 1991,
    "first_target_season_year": 2020,
    "last_target_season_year": 2024,
}
SINGLE_BACKTEST_ARGS = {**BACKTEST_ARGS, "first_target_season_year": 2024}
PARIS_ARGS: dict[str, Any] = {
    "city": "paris",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "daily_hdd_decimals": 1,
    "first_season_year": 1991,
    "last_season_year": 2023,
}

# The good drafts (plan, "evals/calibration.jsonl"): entry id -> the calls whose recorded
# results its answer quotes, as (tool name, arguments, fixture name). error_404_paris is an
# error result: its text is the tool's error message.
GOOD_DRAFT_CALLS: dict[str, list[tuple[str, dict[str, Any], str]]] = {
    "cal-01": [
        ("list_cities", {}, "cities"),
        ("price_contract", PRICE_TOOL_ARGS, "price_london_jan_k400_target_ou"),
    ],
    "cal-04": [("price_contract", PRICE_TOOL_ARGS, "price_london_jan_k400_target_ou")],
    "cal-06": [("run_backtest", BACKTEST_ARGS, "backtest_london_jan_2020_2024")],
    "cal-08": [("run_backtest", SINGLE_BACKTEST_ARGS, "backtest_london_jan_2024_single")],
    "cal-09": [("price_contract", PARIS_ARGS, "error_404_paris")],
}


def _fixture_call(name: str, args: dict[str, Any], fixture: str, index: int) -> ToolCall:
    body = fixture_body(fixture)
    call_id = f"toolu_{index}"
    if fixture.startswith("error_"):
        text = f"{fixture.split('_')[1]} {body['error']}: {body['message']}"
        return tool_call(name, args, text=text, is_error=True, call_id=call_id)
    return tool_call(name, args, structured=body, call_id=call_id)


@pytest.mark.parametrize("entry_id", sorted(GOOD_DRAFT_CALLS))
def test_calibration_file_good_draft_passes_traceability_against_its_fixture(
    entry_id: str,
) -> None:
    from weather_pricer_mcp.evals.calibration import load_calibration
    from weather_pricer_mcp.tools import read_methods_text

    cases = {c.id: c for c in load_cases(CASES_FILE)}
    entries = {e.id: e for e in load_calibration(CALIBRATION_FILE, list(cases.values()))}
    entry = entries[entry_id]
    case = cases[entry.case_id]
    calls = [
        _fixture_call(name, args, fixture, i)
        for i, (name, args, fixture) in enumerate(GOOD_DRAFT_CALLS[entry_id], start=1)
    ]
    transcript = make_transcript(case.question, entry.answer, calls, case_id=case.id)

    result = grade_traceability(case, transcript, methods_text=read_methods_text())

    assert result.passed, result.reasons


# --- AC "Calibrate, offline": known answers ---------------------------------------------------


def test_calibration_max_disagree_share_is_one_fifth() -> None:
    from weather_pricer_mcp.evals.calibration import CALIBRATION_MAX_DISAGREE_SHARE

    assert CALIBRATION_MAX_DISAGREE_SHARE == pytest.approx(0.2, abs=1e-12)


@pytest.mark.anyio
async def test_calibrate_eight_agree_two_off_by_two_is_8_of_10_and_trusted() -> None:
    # Owner 4 everywhere; judge 4 x 8 then 2 x 2. |2 - 4| = 2 > 1, so within ±1 = 8 and
    # exact = 8. Not trusted only when n - within_one > 0.2 n: 2 > 2 is false, so trusted.
    entries = _entries([4] * 10)
    client = ScriptedModelClient([_verdict(4)] * 8 + [_verdict(2)] * 2)

    result = await _calibrate(entries, client)

    assert (result.n, result.within_one, result.exact) == (10, 8, 8)
    assert result.trusted is True
    assert [r.entry.id for r in result.disagreements] == ["cal-8", "cal-9"]
    md = _render(result)
    assert "8/10" in md
    assert "not trusted" not in md.lower()
    disagreements = md[md.index("Disagreements") :]
    assert "cal-8" in disagreements
    assert "cal-9" in disagreements
    assert "cal-0" not in disagreements


@pytest.mark.anyio
async def test_calibrate_three_disagreements_is_7_of_10_and_not_trusted() -> None:
    # 3 > 0.2 x 10 = 2, so the judge is not trusted.
    entries = _entries([4] * 10)
    client = ScriptedModelClient([_verdict(4)] * 7 + [_verdict(2)] * 3)

    result = await _calibrate(entries, client)

    assert (result.n, result.within_one, result.exact) == (10, 7, 7)
    assert result.trusted is False
    md = _render(result)
    assert "7/10" in md
    assert "NOT TRUSTED" in md


@pytest.mark.anyio
async def test_calibrate_within_one_and_exact_differ_known_answer() -> None:
    # Owner 4, 4, 2, 5; judge 5, 4, 4, 1: diffs 1, 0, 2, 4 -> within ±1 2/4, exact 1/4.
    entries = _entries([4, 4, 2, 5])
    client = ScriptedModelClient([_verdict(5), _verdict(4), _verdict(4), _verdict(1)])

    result = await _calibrate(entries, client)

    assert (result.n, result.within_one, result.exact) == (4, 2, 1)
    assert [r.entry.id for r in result.disagreements] == ["cal-2", "cal-3"]
    assert [r.within_one for r in result.rows] == [True, True, False, False]
    assert [r.exact for r in result.rows] == [False, True, False, False]
    md = _render(result)
    assert "2/4" in md
    assert "1/4" in md


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("reply", "shown"),
    [
        (text_response("Score: four out of five."), "not JSON"),
        (RuntimeError("throttled by Bedrock"), "throttled by Bedrock"),
    ],
    ids=["malformed", "client-exception"],
)
async def test_calibrate_judge_error_is_a_listed_disagreement(
    reply: ModelResponse | Exception, shown: str
) -> None:
    entries = _entries([4, 4])
    client = ScriptedModelClient([_verdict(4), reply])

    result = await _calibrate(entries, client)

    failed = result.rows[1]
    assert failed.judge.error is not None
    assert failed.within_one is False
    assert failed.exact is False
    assert (result.within_one, result.exact) == (1, 1)
    assert [r.entry.id for r in result.disagreements] == ["cal-1"]
    md = _render(result)
    disagreements = md[md.index("Disagreements") :]
    assert "cal-1" in disagreements
    assert shown in disagreements


@pytest.mark.anyio
async def test_calibrate_unscored_entries_raise_naming_ids_before_any_request() -> None:
    entries = _entries([4, None, 3, None])
    client = ScriptedModelClient([_verdict(4)] * 4)

    with pytest.raises(EvalConfigError) as info:
        await _calibrate(entries, client)

    assert "cal-1" in str(info.value)
    assert "cal-3" in str(info.value)
    assert "cal-0" not in str(info.value)
    assert client.requests == []


@pytest.mark.anyio
async def test_calibrate_rows_carry_the_case_category_and_result_the_settings() -> None:
    entries = _entries([4], case_id="c2")
    client = ScriptedModelClient([_verdict(4)])

    result = await _calibrate(entries, client)

    (row,) = result.rows
    assert row.category == CASES[1].category
    assert row.judge.score == 4
    assert result.judge_id == JUDGE_ID
    assert result.judge_effort == "high"
    assert result.judge_prompt_sha256 == hashlib.sha256(JUDGE_PROMPT.encode()).hexdigest()
    assert result.methods_sha256 == hashlib.sha256(METHODS_TEXT.encode()).hexdigest()
    md = _render(result)
    assert JUDGE_ID in md
    assert "high" in md
    assert "caveats" in md


# --- Judge requests --------------------------------------------------------------------------


@pytest.mark.anyio
async def test_calibrate_each_request_equals_the_run_judge_request() -> None:
    from weather_pricer_mcp.evals.calibration import CalibrationEntry

    lines = [
        {"id": "cal-a", "case_id": "c1", "answer": "Burn gives £460.55.", "human_score": 5},
        {
            "id": "cal-b",
            "case_id": "c2",
            "answer": "No Paris data; London is available.",
            "human_score": 4,
            "tool_calls": [
                {"name": "list_cities"},
                {"name": "price_contract", "arguments": {"city": "paris"}, "error": PARIS_ERROR},
            ],
        },
    ]
    entries = [CalibrationEntry.model_validate(x) for x in lines]
    client = ScriptedModelClient([_verdict(5), _verdict(4)])

    await _calibrate(entries, client)

    # As in a run: an error call has its message as result text; a call without one, "".
    expected_calls = [
        tool_call("list_cities", {}, text=""),
        tool_call("price_contract", {"city": "paris"}, text=PARIS_ERROR, is_error=True),
    ]
    assert client.requests == [
        build_judge_request(CASES[0], "Burn gives £460.55.", METHODS_TEXT, JUDGE_ID, ()),
        build_judge_request(
            CASES[1], "No Paris data; London is available.", METHODS_TEXT, JUDGE_ID, expected_calls
        ),
    ]
    text = _request_text(client, 1)
    assert "city_not_found" in text
    assert "configured cities: london" in text


@pytest.mark.anyio
async def test_calibrate_requests_have_no_sampling_parameters() -> None:
    client = ScriptedModelClient([_verdict(4)])

    await _calibrate(_entries([4]), client)

    (req,) = client.requests
    for name in ("temperature", "top_p", "top_k"):
        assert not hasattr(req, name), name
    assert req.tools == []
    assert req.effort == "high"


# --- Output ----------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_write_calibration_writes_calibration_md_atomically(tmp_path: Path) -> None:
    from weather_pricer_mcp.evals.calibration import write_calibration

    client = ScriptedModelClient([_verdict(4), _verdict(1)])
    result = await _calibrate(_entries([4, 4]), client)
    out = tmp_path / "20261208T120000Z-calibrate-claude-opus-5-5"
    out.mkdir()

    write_calibration(out, result)

    assert (out / "calibration.md").read_text(encoding="utf-8") == _render(result)
    assert [p.name for p in out.iterdir()] == ["calibration.md"]


@pytest.mark.anyio
async def test_read_methods_text_equals_describe_methods_over_mcp() -> None:
    from weather_pricer_mcp.tools import read_methods_text

    async with Client(build_server(FixturePricer())) as client:
        result = await client.call_tool("describe_methods", {})
    over_mcp = "\n".join(c.text for c in result.content if isinstance(c, TextContent))

    text = read_methods_text()

    assert text.strip()
    assert text == over_mcp


def test_calibration_module_imports_without_anthropic() -> None:
    module = "weather_pricer_mcp.evals.calibration"
    code = (
        f"import importlib, sys\nimportlib.import_module({module!r})\n"
        "print('\\n'.join(sorted(sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )

    assert done.returncode == 0, done.stderr
    assert "anthropic" not in set(done.stdout.split())


# --- quant review of amendment A: an empty calibration is never "trusted" ---------------------


@pytest.mark.anyio
async def test_calibrate_with_no_entries_raises_before_any_request() -> None:
    client = ScriptedModelClient([])

    with pytest.raises(EvalConfigError, match="no entries"):
        await _calibrate([], client)

    assert client.requests == []


def test_calibration_result_with_no_rows_is_not_trusted() -> None:
    from weather_pricer_mcp.evals.calibration import CalibrationResult

    result = CalibrationResult(
        rows=[], judge_id=JUDGE_ID, judge_effort="high", judge_prompt_sha256="a", methods_sha256="b"
    )

    assert result.trusted is False


@pytest.mark.anyio
async def test_calibrate_entry_with_unknown_case_raises_naming_it_before_any_request() -> None:
    client = ScriptedModelClient([_verdict(4)])

    with pytest.raises(EvalConfigError, match="cal-0 -> nope"):
        await _calibrate(_entries([4], case_id="nope"), client)

    assert client.requests == []
