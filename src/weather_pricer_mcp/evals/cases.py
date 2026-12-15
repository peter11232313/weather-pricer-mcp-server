"""The eval case model and the case-file loader (spec 002 "Case file")."""

import json
import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from weather_pricer_mcp.evals.errors import CaseFileError

ToolName = Literal[
    "list_cities", "price_contract", "run_backtest", "describe_methods", "search_docs"
]
"""The pricer tools, and ``search_docs`` (spec 005; served only with a docs index)."""

Scalar = str | int | float | bool


class Category(StrEnum):
    """The six case categories of spec 002, and spec 005's ``docs`` (in its own case file)."""

    TOOL_USE = "tool_use"
    NUMERIC = "numeric"
    EXPLANATION = "explanation"
    CAVEATS = "caveats"
    BACKTEST = "backtest"
    GUARDRAILS = "guardrails"
    DOCS = "docs"


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PatternConstraint(_Frozen):
    """The argument's ``str()`` must fully match ``pattern`` (a Python regex)."""

    pattern: str

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str) -> str:
        """Rejects a bad regex when the case file loads, not during grading."""
        try:
            re.compile(value)
        except re.error as e:
            raise ValueError(f"invalid regex {value!r}: {e}") from e
        return value


ArgConstraint = PatternConstraint | list[Scalar] | Scalar
"""An exact value, an allowed set (list), ``"any"`` (present), or a pattern."""


class ExpectedCall(_Frozen):
    """A tool call the model must make, with constraints on some of its arguments."""

    name: ToolName
    args: dict[str, ArgConstraint] = Field(default_factory=dict)


Term = Annotated[str, Field(min_length=1)] | Annotated[list[str], Field(min_length=1)]
"""A required or forbidden phrase; a non-empty list holds synonyms, any of which counts."""


class Case(_Frozen):
    """One eval case: a question, what a good answer does, and how it is checked."""

    id: str = Field(min_length=1)
    category: Category
    question: str = Field(min_length=1)
    expect_tools: list[ExpectedCall] = Field(default_factory=list)
    forbid_tools: list[ToolName] = Field(default_factory=list)
    must_mention: list[Term] = Field(default_factory=list)
    must_not: list[Term] = Field(default_factory=list)
    expect_sources: list[Annotated[str, Field(min_length=1, pattern=r"^[^\\]+$")]] = Field(
        default_factory=list
    )
    """Spec 005: a ``search_docs`` call must return a passage from one of these paths."""
    rubric: str = Field(min_length=1)
    refuse: bool = False
    pricer_fault: Literal["down"] | None = None

    @field_validator("must_mention", "must_not")
    @classmethod
    def _star_only_at_the_end(cls, terms: list[Term]) -> list[Term]:
        """A ``*`` may only end a term, after some text (spec 005 decision 6, prefix terms)."""
        for term in terms:
            for option in [term] if isinstance(term, str) else term:
                stem = option.removesuffix("*")
                if (
                    "*" in stem
                    or not stem.strip()
                    or (option.endswith("*") and stem != stem.rstrip())
                ):
                    raise ValueError(
                        f"{option!r}: a '*' may only end a term, right after a character"
                    )
        return terms


def _describe(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or '(case)'}: {e['msg']}" for e in error.errors()
    )


def load_cases(path: Path) -> list[Case]:
    """Loads a JSON Lines case file, in file order, skipping blank lines.

    Args:
        path: The ``cases.jsonl`` file.

    Returns:
        The cases.

    Raises:
        CaseFileError: The file is missing, a line is not JSON (names the line number), a case is
            invalid (names the case id and the field), or an id repeats.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise CaseFileError(f"cannot read case file {path}: {e.strerror or e}") from e
    cases: list[Case] = []
    seen: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as e:
            raise CaseFileError(f"{path.name} line {number}: not valid JSON ({e.msg})") from e
        case_id = raw.get("id", "?") if isinstance(raw, dict) else "?"
        try:
            case = Case.model_validate(raw)
        except ValidationError as e:
            raise CaseFileError(f"{path.name} line {number}, case {case_id}: {_describe(e)}") from e
        if case.id in seen:
            raise CaseFileError(f"{path.name} line {number}: duplicate case id {case.id}")
        seen.add(case.id)
        cases.append(case)
    return cases
