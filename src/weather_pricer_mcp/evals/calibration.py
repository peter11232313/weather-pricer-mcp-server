"""Judge calibration on fixed answers (spec 002 amendment A).

The owner scores fixed answers in ``evals/calibration.jsonl``; `calibrate` asks the judge to score
the same answers, with the same prompt and schema as in a run, and reports how often they agree.
A judge that disagrees by more than one point on more than 20% of the answers is not trusted.
No model is called while any answer is unscored.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from weather_pricer_mcp.evals.cases import Case, Category, ToolName
from weather_pricer_mcp.evals.errors import CalibrationFileError, EvalConfigError
from weather_pricer_mcp.evals.judge import JUDGE_EFFORT, JUDGE_PROMPT, JudgeResult, judge
from weather_pricer_mcp.evals.model import ModelClient
from weather_pricer_mcp.evals.report import write_atomic
from weather_pricer_mcp.evals.transcript import ToolCall

CALIBRATION_MAX_DISAGREE_SHARE = 0.2
"""Spec: a judge disagreeing (beyond ±1) with the owner on more than 2 of 10 is not trusted."""


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CalibrationToolCall(_Frozen):
    """A tool call the answer made, shown to the judge as in a run (name, arguments, error)."""

    name: ToolName
    arguments: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class CalibrationEntry(_Frozen):
    """One fixed answer and the owner's score for it.

    Attributes:
        id: Unique id, e.g. ``cal-01``.
        case_id: The case in ``evals/cases.jsonl`` the answer responds to.
        answer: The answer text.
        human_score: The owner's 1–5 score; ``null`` until scored (the key is required).
        note: Why the answer is good or bad, and which recorded pricer response it quotes.
        tool_calls: The calls the answer made, for the judge's context.
    """

    id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    answer: str
    human_score: Annotated[StrictInt, Field(ge=1, le=5)] | None
    note: str | None = None
    tool_calls: list[CalibrationToolCall] = Field(default_factory=list)

    @field_validator("answer")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        """Rejects an empty or whitespace-only answer."""
        if not value.strip():
            raise ValueError("answer is empty")
        return value


def _describe(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or '(entry)'}: {e['msg']}" for e in error.errors()
    )


def load_calibration(path: Path, cases: Sequence[Case]) -> list[CalibrationEntry]:
    """Loads a calibration file, in file order, skipping blank lines.

    Args:
        path: The ``calibration.jsonl`` file.
        cases: The cases its ``case_id`` values must name.

    Returns:
        The entries.

    Raises:
        CalibrationFileError: The file is missing, a line is not JSON, an entry is invalid, an id
            repeats or a ``case_id`` is unknown; the message names the file, line and id.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise CalibrationFileError(f"cannot read calibration file {path}: {e.strerror or e}") from e
    known = {c.id for c in cases}
    entries: list[CalibrationEntry] = []
    seen: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{path.name} line {number}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as e:
            raise CalibrationFileError(f"{where}: not valid JSON ({e.msg})") from e
        entry_id = raw.get("id", "?") if isinstance(raw, dict) else "?"
        try:
            entry = CalibrationEntry.model_validate(raw)
        except ValidationError as e:
            raise CalibrationFileError(f"{where}, entry {entry_id}: {_describe(e)}") from e
        if entry.id in seen:
            raise CalibrationFileError(f"{where}: duplicate entry id {entry.id}")
        if entry.case_id not in known:
            raise CalibrationFileError(
                f"{where}, entry {entry.id}: unknown case_id {entry.case_id}"
            )
        seen.add(entry.id)
        entries.append(entry)
    return entries


def unscored_ids(entries: Sequence[CalibrationEntry]) -> list[str]:
    """The ids of entries the owner has not scored yet, in file order."""
    return [e.id for e in entries if e.human_score is None]


@dataclass(frozen=True)
class CalibrationRow:
    """One entry, its case category and the judge's verdict."""

    entry: CalibrationEntry
    category: Category
    judge: JudgeResult

    @property
    def diff(self) -> int | None:
        """Judge minus owner, or None on a judge error."""
        if self.judge.score is None or self.entry.human_score is None:
            return None
        return self.judge.score - self.entry.human_score

    @property
    def within_one(self) -> bool:
        """The judge is within one point of the owner (False on a judge error)."""
        return self.diff is not None and abs(self.diff) <= 1

    @property
    def exact(self) -> bool:
        """The judge gave the owner's score (False on a judge error)."""
        return self.diff == 0


@dataclass(frozen=True)
class CalibrationResult:
    """A calibration run: every row and what it used."""

    rows: list[CalibrationRow]
    judge_id: str
    judge_effort: str
    judge_prompt_sha256: str
    methods_sha256: str
    calibration_sha256: str = "unknown"
    server_sha: str = "unknown"
    input_tokens: int = field(default=0)
    output_tokens: int = field(default=0)

    @property
    def n(self) -> int:
        """Entries judged."""
        return len(self.rows)

    @property
    def within_one(self) -> int:
        """Entries where the judge is within one point of the owner."""
        return sum(r.within_one for r in self.rows)

    @property
    def exact(self) -> int:
        """Entries where the judge gave the owner's score."""
        return sum(r.exact for r in self.rows)

    @property
    def trusted(self) -> bool:
        """At most 20% of the entries are off by more than one point (judge errors count).

        Never true for zero entries: nothing was measured.
        """
        return self.n > 0 and self.n - self.within_one <= CALIBRATION_MAX_DISAGREE_SHARE * self.n

    @property
    def disagreements(self) -> list[CalibrationRow]:
        """Rows more than one point off, or with a judge error, in file order."""
        return [r for r in self.rows if not r.within_one]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _as_tool_calls(entry: CalibrationEntry) -> list[ToolCall]:
    """The entry's calls as run records: an error's text is its result, as in a run."""
    return [
        ToolCall(
            id=f"{entry.id}-{i}",
            name=call.name,
            arguments=dict(call.arguments),
            result_text=call.error or "",
            is_error=call.error is not None,
            latency_s=0.0,
        )
        for i, call in enumerate(entry.tool_calls, start=1)
    ]


async def calibrate(
    entries: Sequence[CalibrationEntry],
    cases: Sequence[Case],
    client: ModelClient,
    *,
    methods_text: str,
    judge_id: str,
) -> CalibrationResult:
    """Asks the judge to score every entry and compares it with the owner.

    Args:
        entries: The scored entries.
        cases: The cases (question, rubric and category per ``case_id``).
        client: The model client for the judge.
        methods_text: The ``describe_methods`` text.
        judge_id: The judge model id.

    Returns:
        The result; a judge error is recorded on its row and counts as a disagreement.

    Raises:
        EvalConfigError: There are no entries, some are unscored (all their ids named), or an
            entry names a case not in ``cases``;
            raised before any model call.
    """
    if not entries:
        raise EvalConfigError("the calibration file has no entries: nothing to calibrate")
    unscored = unscored_ids(entries)
    if unscored:
        raise EvalConfigError(
            f"unscored calibration entries (write their human_score first): {', '.join(unscored)}"
        )
    by_id = {c.id: c for c in cases}
    missing = [f"{e.id} -> {e.case_id}" for e in entries if e.case_id not in by_id]
    if missing:
        raise EvalConfigError(f"calibration entries name unknown cases: {', '.join(missing)}")
    rows: list[CalibrationRow] = []
    for entry in entries:
        case = by_id[entry.case_id]
        verdict = await judge(
            client,
            case=case,
            answer=entry.answer,
            methods_text=methods_text,
            judge_id=judge_id,
            tool_calls=_as_tool_calls(entry),
        )
        rows.append(CalibrationRow(entry=entry, category=case.category, judge=verdict))
    return CalibrationResult(
        rows=rows,
        judge_id=judge_id,
        judge_effort=JUDGE_EFFORT,
        judge_prompt_sha256=_sha256(JUDGE_PROMPT),
        methods_sha256=_sha256(methods_text),
        input_tokens=sum(r.judge.input_tokens for r in rows),
        output_tokens=sum(r.judge.output_tokens for r in rows),
    )


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_calibration_md(result: CalibrationResult) -> str:
    """The calibration report.

    Args:
        result: The calibration result.

    Returns:
        Markdown: settings, agreement, the trust verdict, every row and the disagreements.
    """
    n = result.n
    lines = [
        "# Judge calibration",
        "",
        "| Setting | Value |",
        "| --- | --- |",
        f"| Judge | `{result.judge_id}` (effort {result.judge_effort}) |",
        f"| Judge prompt sha256 | `{result.judge_prompt_sha256}` |",
        f"| Methods text sha256 | `{result.methods_sha256}` |",
        f"| Calibration file sha256 | `{result.calibration_sha256}` |",
        f"| MCP server git SHA | {result.server_sha} |",
        f"| Judge tokens | {result.input_tokens:,} in, {result.output_tokens:,} out |",
        "",
        "## Agreement",
        "",
        f"Judge vs owner on {n} answers: within ±1 {result.within_one}/{n}, "
        f"exact {result.exact}/{n}.",
        "",
    ]
    if result.trusted:
        lines.append(
            f"Trusted: at most {CALIBRATION_MAX_DISAGREE_SHARE:.0%} of the answers are more than "
            "one point off."
        )
    else:
        lines.append(
            f"**Judge NOT TRUSTED:** {n - result.within_one} of {n} answers are more than one "
            "point off (or the judge failed). Fix the judge prompt before using its scores."
        )
    lines += [
        "",
        "| Entry | Case | Category | Owner | Judge | Diff |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in result.rows:
        judged = str(r.judge.score) if r.judge.score is not None else "error"
        diff = f"{r.diff:+d}" if r.diff is not None else "n/a"
        lines.append(
            f"| {r.entry.id} | {r.entry.case_id} | {r.category.value} | "
            f"{r.entry.human_score} | {judged} | {diff} |"
        )
    lines += ["", "## Disagreements", ""]
    if not result.disagreements:
        lines.append("None.")
    for r in result.disagreements:
        detail = (
            f"judge error: {r.judge.error}"
            if r.judge.error is not None
            else f"owner {r.entry.human_score}, judge {r.judge.score}: {r.judge.reason}"
        )
        lines.append(f"- {r.entry.id} ({r.entry.case_id}): {_cell(detail)}")
    return "\n".join(lines) + "\n"


def write_calibration(out: Path, result: CalibrationResult) -> None:
    """Writes ``calibration.md`` atomically into ``out`` (which must exist)."""
    write_atomic(out / "calibration.md", render_calibration_md(result))
