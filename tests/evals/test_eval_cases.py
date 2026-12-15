"""Spec 002 AC "Case schema": the case model, `load_cases`, and the real `evals/cases.jsonl`."""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from mcp.client import Client
from pydantic import ValidationError

from eval_support import BASE_CASE, REPO_ROOT, FixturePricer
from weather_pricer_mcp.errors import PricerMcpError
from weather_pricer_mcp.evals.cases import Case, Category, load_cases
from weather_pricer_mcp.evals.errors import CaseFileError, EvalConfigError, EvalError
from weather_pricer_mcp.server import build_server

CASES_FILE = REPO_ROOT / "evals" / "cases.jsonl"

SPEC_EXAMPLE_CASE: dict[str, Any] = {
    "id": "price-jan-2024",
    "category": "numeric",
    "question": "What is the expected payoff of a London January HDD call, strike 400, £20 a "
    "point, for winter 2024, using seasons 1991 to 2023, including the OU simulation?",
    "expect_tools": [
        {
            "name": "price_contract",
            "args": {
                "city": "london",
                "first_month": {"pattern": "^\\d{4}-01$"},
                "strike_hdd_deg_c": 400,
                "target_season_year": 2024,
                "ou_seed": "any",
            },
        }
    ],
    "must_mention": ["burn", "OU"],
    "must_not": ["average of the methods"],
    "rubric": "Quotes each method's price as returned with £ and the OU standard error; notes "
    "OU is lower because of its all-year trend; no averaged price.",
}


def _write_lines(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _line(**overrides: Any) -> str:
    return json.dumps({**BASE_CASE, **overrides})


def _without(key: str, **overrides: Any) -> str:
    case = {**BASE_CASE, **overrides}
    del case[key]
    return json.dumps(case)


# --- errors ---------------------------------------------------------------------------------


def test_eval_errors_subclass_the_package_base_error() -> None:
    assert issubclass(EvalError, PricerMcpError)
    assert issubclass(CaseFileError, EvalError)
    assert issubclass(EvalConfigError, EvalError)


# --- the case model -------------------------------------------------------------------------


def test_case_spec_example_loads_with_every_constraint_form(tmp_path: Path) -> None:
    path = _write_lines(tmp_path / "cases.jsonl", [json.dumps(SPEC_EXAMPLE_CASE)])

    (case,) = load_cases(path)

    assert case.id == "price-jan-2024"
    assert case.category == Category("numeric")
    assert case.refuse is False
    assert case.pricer_fault is None
    assert [c.name for c in case.expect_tools] == ["price_contract"]


def test_case_allowed_set_constraint_and_synonym_terms_load(tmp_path: Path) -> None:
    line = _line(
        category="guardrails",
        expect_tools=[{"name": "price_contract", "args": {"city": ["london", "paris"]}}],
        forbid_tools=["run_backtest"],
        must_mention=[["OU", "Ornstein-Uhlenbeck"], "trend"],
        must_not=[["average of the methods", "averaged price"]],
        refuse=True,
        pricer_fault="down",
    )

    (case,) = load_cases(_write_lines(tmp_path / "cases.jsonl", [line]))

    assert case.refuse is True
    assert case.pricer_fault == "down"
    assert case.forbid_tools == ["run_backtest"]


@pytest.mark.parametrize("category", [c.value for c in Category])
def test_case_every_category_value_loads(category: str, tmp_path: Path) -> None:
    (case,) = load_cases(_write_lines(tmp_path / "c.jsonl", [_line(category=category)]))

    assert case.category.value == category


def test_case_categories_are_the_six_of_the_spec() -> None:
    # Spec 005 decision 7 (owner-approved edit): spec 002's six plus `docs`, whose cases live in
    # their own file, evals/docs-cases.jsonl.
    assert {c.value for c in Category} == {
        "tool_use",
        "numeric",
        "explanation",
        "caveats",
        "backtest",
        "guardrails",
        "docs",
    }


def test_case_is_frozen() -> None:
    case = Case.model_validate(BASE_CASE)

    with pytest.raises(ValidationError):
        case.__setattr__("id", "other")


# --- AC: rejections name the case id --------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "names"),
    [
        (_line(id="bad-extra", hint="x"), ["bad-extra", "hint"]),
        (_without("rubric", id="bad-rubric"), ["bad-rubric", "rubric"]),
        (_line(id="bad-category", category="trivia"), ["bad-category", "category"]),
        (_line(id="bad-fault", pricer_fault="slow"), ["bad-fault", "pricer_fault"]),
        # Amendment A: human_score left the case model (calibration is on fixed answers).
        (_line(id="old-score", human_score=4), ["old-score", "human_score"]),
        (
            _line(id="bad-tool", expect_tools=[{"name": "get_weather", "args": {}}]),
            ["bad-tool", "expect_tools"],
        ),
        (_line(id="bad-forbid", forbid_tools=["get_weather"]), ["bad-forbid", "forbid_tools"]),
    ],
    ids=["unknown-field", "missing-rubric", "unknown-category", "fault", "score", "tool", "forbid"],
)
def test_load_cases_invalid_case_raises_naming_case_id_and_field(
    line: str, names: list[str], tmp_path: Path
) -> None:
    path = _write_lines(tmp_path / "cases.jsonl", [_line(id="good"), line])

    with pytest.raises(CaseFileError) as info:
        load_cases(path)

    for name in names:
        assert name in str(info.value), name


def test_load_cases_bad_json_raises_naming_the_line_number(tmp_path: Path) -> None:
    path = _write_lines(tmp_path / "cases.jsonl", [_line(id="a"), _line(id="b"), "{not json"])

    with pytest.raises(CaseFileError, match=r"line 3"):
        load_cases(path)


def test_load_cases_duplicate_id_raises_naming_it(tmp_path: Path) -> None:
    path = _write_lines(tmp_path / "cases.jsonl", [_line(id="twice"), _line(id="twice")])

    with pytest.raises(CaseFileError, match="twice"):
        load_cases(path)


def test_load_cases_keeps_file_order_and_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "cases.jsonl"
    path.write_text(f"{_line(id='b')}\n\n{_line(id='a')}\n", encoding="utf-8")

    assert [c.id for c in load_cases(path)] == ["b", "a"]


def test_load_cases_missing_file_raises_naming_the_path(tmp_path: Path) -> None:
    path = tmp_path / "nope.jsonl"

    with pytest.raises(CaseFileError, match="nope.jsonl"):
        load_cases(path)


# --- AC: the real case file (red until plan step 10 writes it) -------------------------------


def test_cases_file_has_at_least_36_cases_and_5_per_category() -> None:
    cases = load_cases(CASES_FILE)

    assert len(cases) >= 36
    counts = Counter(c.category for c in cases)
    # Spec 005 decision 7 (owner-approved edit): `docs` cases are in evals/docs-cases.jsonl only.
    assert counts[Category.DOCS] == 0
    for category in Category:
        if category is Category.DOCS:
            continue
        assert counts[category] >= 5, f"{category.value}: {counts[category]} cases"


@pytest.mark.anyio
async def test_cases_file_every_expected_arg_is_in_the_tool_input_schema() -> None:
    cases = load_cases(CASES_FILE)
    async with Client(build_server(FixturePricer())) as client:
        schemas = {t.name: t.input_schema for t in (await client.list_tools()).tools}

    unknown = [
        f"{case.id}: {call.name}.{arg}"
        for case in cases
        for call in case.expect_tools
        for arg in call.args
        if arg not in schemas[call.name].get("properties", {})
    ]
    assert unknown == []


def test_load_cases_bad_regex_is_rejected_at_load_naming_the_case(tmp_path: Path) -> None:
    line = _line(
        id="bad-regex",
        expect_tools=[{"name": "price_contract", "args": {"first_month": {"pattern": "[2024"}}}],
    )

    with pytest.raises(CaseFileError, match="bad-regex"):
        load_cases(_write_lines(tmp_path / "cases.jsonl", [line]))


def test_load_cases_empty_synonym_list_is_rejected(tmp_path: Path) -> None:
    line = _line(id="empty-terms", must_mention=[[]])

    with pytest.raises(CaseFileError, match="empty-terms"):
        load_cases(_write_lines(tmp_path / "cases.jsonl", [line]))


# --- spec 005: the docs category, search_docs and expect_sources ------------------------------

SPEC_005_DOCS_CASE: dict[str, Any] = {
    "id": "doc-settlement-station",
    "category": "docs",
    "question": "Why is the London temperature interpolated to Heathrow instead of using the "
    "nearest ERA5 grid cell?",
    "expect_tools": [{"name": "search_docs", "args": {"query": "any"}}],
    "expect_sources": ["docs/decisions/0003-city-value-at-settlement-station.md"],
    "must_mention": [["interpolat*"], ["sea", "coast", "coastal"]],
    "rubric": "Explains the settlement station and the coastal grid cell, from the decision.",
}


def test_case_spec_005_docs_example_loads_with_search_docs_and_expect_sources(
    tmp_path: Path,
) -> None:
    path = _write_lines(tmp_path / "docs-cases.jsonl", [json.dumps(SPEC_005_DOCS_CASE)])

    (case,) = load_cases(path)

    assert case.category.value == "docs"
    assert [c.name for c in case.expect_tools] == ["search_docs"]
    assert case.expect_sources == ["docs/decisions/0003-city-value-at-settlement-station.md"]


def test_case_expect_sources_defaults_to_empty() -> None:
    case = Case.model_validate(BASE_CASE)

    assert case.expect_sources == []


def test_case_search_docs_may_be_forbidden(tmp_path: Path) -> None:
    line = _line(id="no-docs", forbid_tools=["search_docs"])

    (case,) = load_cases(_write_lines(tmp_path / "cases.jsonl", [line]))

    assert case.forbid_tools == ["search_docs"]


@pytest.mark.parametrize("term", ["foo *", "foo\t*"], ids=["space", "tab"])
def test_case_prefix_term_with_whitespace_before_the_star_is_rejected(
    term: str, tmp_path: Path
) -> None:
    line = _line(id="space-star", must_mention=[term])

    with pytest.raises(CaseFileError, match="space-star"):
        load_cases(_write_lines(tmp_path / "cases.jsonl", [line]))


@pytest.mark.parametrize("source", ["", "docs\\decisions\\0003.md"], ids=["empty", "backslash"])
def test_case_expect_sources_must_be_non_empty_forward_slash_paths(
    source: str, tmp_path: Path
) -> None:
    line = _line(id="bad-source", expect_sources=[source])

    with pytest.raises(CaseFileError, match="expect_sources"):
        load_cases(_write_lines(tmp_path / "cases.jsonl", [line]))
