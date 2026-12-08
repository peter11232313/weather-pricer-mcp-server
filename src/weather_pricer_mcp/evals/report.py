"""Run results, the summary and the run directory (spec 002 "Report" and "Judge calibration")."""

import json
import math
import os
import tempfile
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.errors import EvalConfigError
from weather_pricer_mcp.evals.graders import GraderResult
from weather_pricer_mcp.evals.judge import PASS_SCORE, JudgeResult
from weather_pricer_mcp.evals.transcript import Outcome, Transcript

CALIBRATION_MAX_DISAGREE_SHARE = 0.2
"""Spec: a judge disagreeing (beyond ±1) with the owner on more than 2 of 10 is not trusted."""


@dataclass(frozen=True)
class ModelPrice:
    """USD per million tokens."""

    input_usd_per_mtok: float
    output_usd_per_mtok: float


@dataclass(frozen=True)
class PriceTable:
    """The dated price table the cost estimate uses (``evals/prices.toml``)."""

    source_url: str
    retrieved: str
    models: dict[str, ModelPrice]


def load_prices(path: Path) -> PriceTable:
    """Loads ``[source] url, retrieved`` and ``[models."<id>"]`` prices from a TOML file.

    Args:
        path: The TOML file.

    Returns:
        The table.

    Raises:
        EvalConfigError: The file is missing or malformed; the message names the path.
    """
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        source = data["source"]
        models = {
            model_id: ModelPrice(
                float(values["input_usd_per_mtok"]), float(values["output_usd_per_mtok"])
            )
            for model_id, values in data.get("models", {}).items()
        }
        return PriceTable(str(source["url"]), str(source["retrieved"]), models)
    except OSError as e:
        raise EvalConfigError(f"cannot read price table {path}: {e.strerror or e}") from e
    except (tomllib.TOMLDecodeError, KeyError, TypeError, ValueError) as e:
        raise EvalConfigError(f"malformed price table {path}: {e}") from e


@dataclass(frozen=True)
class RunMeta:
    """What a run used; printed in the summary so runs can be compared."""

    model_id: str
    judge_id: str
    model_effort: str
    judge_effort: str
    region: str
    repeats: int
    pricer_version: str
    server_sha: str
    judge_prompt_sha256: str
    methods_sha256: str
    grader_version: str


@dataclass(frozen=True)
class CaseResult:
    """One graded (case, repeat)."""

    case: Case
    transcript: Transcript
    graders: list[GraderResult]
    judge: JudgeResult
    passed: bool

    def to_result_line(self) -> dict[str, Any]:
        """The spec's result-line shape (JSON-serialisable)."""
        graders: dict[str, Any] = {
            g.name: "pass" if g.passed else "fail: " + "; ".join(g.reasons) for g in self.graders
        }
        graders["judge"] = {
            "score": self.judge.score,
            "reason": self.judge.reason,
            "error": self.judge.error,
            "skipped": self.judge.skipped,
        }
        t = self.transcript
        return {
            "id": self.case.id,
            "repeat": t.repeat,
            "category": self.case.category.value,
            "passed": self.passed,
            "outcome": t.outcome.value,
            "graders": graders,
            "tool_calls": len(t.tool_calls),
            "input_tokens": t.input_tokens,
            "output_tokens": t.output_tokens,
            "judge_input_tokens": self.judge.input_tokens,
            "judge_output_tokens": self.judge.output_tokens,
            "latency_s": round(t.latency_s, 3),
        }

    def failure_reasons(self) -> list[str]:
        """Why the case failed, one entry per failing grader or outcome; empty on a pass."""
        reasons = []
        if self.transcript.outcome != Outcome.ANSWERED:
            detail = f" ({self.transcript.error})" if self.transcript.error else ""
            reasons.append(f"outcome: {self.transcript.outcome.value}{detail}")
        reasons += [f"{g.name}: {'; '.join(g.reasons)}" for g in self.graders if not g.passed]
        if self.judge.skipped:
            pass  # the outcome above already says why; the judge was not asked
        elif self.judge.error is not None:
            reasons.append(f"judge: error: {self.judge.error}")
        elif self.judge.score is not None and self.judge.score < PASS_SCORE:
            reasons.append(f"judge: score {self.judge.score}: {self.judge.reason}")
        return reasons


@dataclass(frozen=True)
class Calibration:
    """Judge–human agreement on the cases with an owner score."""

    n: int
    within_one: int
    exact: int

    @property
    def trusted(self) -> bool:
        """At most 20% of the scored runs disagree by more than one point."""
        return self.n - self.within_one <= CALIBRATION_MAX_DISAGREE_SHARE * self.n


@dataclass(frozen=True)
class RunSummary:
    """The numbers in ``summary.md``."""

    meta: RunMeta
    prices: PriceTable
    n_results: int
    n_passed: int
    pass_rate: float
    repeat_pass_rates: list[float]
    category_counts: dict[str, tuple[int, int]]
    case_counts: dict[str, tuple[str, int, int]]
    grader_failures: dict[str, int]
    outcomes: dict[str, int]
    input_tokens: int
    output_tokens: int
    judge_input_tokens: int
    judge_output_tokens: int
    latency_p50_s: float
    latency_p95_s: float
    cost_estimate_usd: float | None
    calibration: Calibration | None
    failures: list[tuple[str, int, list[str]]] = field(default_factory=list)


def _nearest_rank(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def _counts(pairs: Sequence[tuple[str, bool]]) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for key, passed in pairs:
        p, n = out.get(key, (0, 0))
        out[key] = (p + passed, n + 1)
    return out


def summarise(results: Sequence[CaseResult], meta: RunMeta, prices: PriceTable) -> RunSummary:
    """Computes the run summary.

    Args:
        results: Every graded (case, repeat).
        meta: The run metadata.
        prices: The price table for the cost estimate.

    Returns:
        The summary. Latency percentiles are nearest-rank over runs (judge time excluded). The
        cost is None when the model or the judge is missing from the price table.
    """
    n = len(results)
    n_passed = sum(r.passed for r in results)
    by_repeat = _counts([(str(r.transcript.repeat), r.passed) for r in results])
    repeat_rates = [p / t for _, (p, t) in sorted(by_repeat.items(), key=lambda kv: int(kv[0]))]
    case_counts: dict[str, tuple[str, int, int]] = {}
    for r in results:
        _, p, t = case_counts.get(r.case.id, (r.case.category.value, 0, 0))
        case_counts[r.case.id] = (r.case.category.value, p + r.passed, t + 1)
    failures: Counter[str] = Counter()
    for r in results:
        failures.update(g.name for g in r.graders if not g.passed)
        if not r.judge.skipped and (r.judge.error is not None or (r.judge.score or 0) < PASS_SCORE):
            failures["judge"] += 1
    tokens = (
        sum(r.transcript.input_tokens for r in results),
        sum(r.transcript.output_tokens for r in results),
        sum(r.judge.input_tokens for r in results),
        sum(r.judge.output_tokens for r in results),
    )
    model_price = prices.models.get(meta.model_id)
    judge_price = prices.models.get(meta.judge_id)
    cost = None
    if model_price is not None and judge_price is not None:
        cost = (
            tokens[0] * model_price.input_usd_per_mtok
            + tokens[1] * model_price.output_usd_per_mtok
            + tokens[2] * judge_price.input_usd_per_mtok
            + tokens[3] * judge_price.output_usd_per_mtok
        ) / 1_000_000
    scored = [r for r in results if r.case.human_score is not None and not r.judge.skipped]
    calibration = None
    if scored:
        calibration = Calibration(
            n=len(scored),
            within_one=sum(
                r.judge.score is not None and abs(r.judge.score - (r.case.human_score or 0)) <= 1
                for r in scored
            ),
            exact=sum(r.judge.score == r.case.human_score for r in scored),
        )
    latencies = [r.transcript.latency_s for r in results]
    return RunSummary(
        meta=meta,
        prices=prices,
        n_results=n,
        n_passed=n_passed,
        pass_rate=n_passed / n if n else 0.0,
        repeat_pass_rates=repeat_rates,
        category_counts=_counts([(r.case.category.value, r.passed) for r in results]),
        case_counts=case_counts,
        grader_failures=dict(failures),
        outcomes=dict(Counter(r.transcript.outcome.value for r in results)),
        input_tokens=tokens[0],
        output_tokens=tokens[1],
        judge_input_tokens=tokens[2],
        judge_output_tokens=tokens[3],
        latency_p50_s=_nearest_rank(latencies, 0.50),
        latency_p95_s=_nearest_rank(latencies, 0.95),
        cost_estimate_usd=cost,
        calibration=calibration,
        failures=[
            (r.case.id, r.transcript.repeat, r.failure_reasons()) for r in results if not r.passed
        ],
    )


def _pct(passed: int, total: int) -> str:
    return f"{100 * passed / total:.0f}%" if total else "n/a"


def render_summary_md(summary: RunSummary) -> str:
    """The run's ``summary.md``.

    Args:
        summary: The summary.

    Returns:
        Markdown.
    """
    m = summary.meta
    rates = summary.repeat_pass_rates
    spread = f" (spread {100 * (max(rates) - min(rates)):.0f} points)." if rates else "."
    lines = [
        "# Eval run summary",
        "",
        "| Setting | Value |",
        "| --- | --- |",
        f"| Model under test | `{m.model_id}` (effort {m.model_effort}) |",
        f"| Judge | `{m.judge_id}` (effort {m.judge_effort}) |",
        f"| AWS region | {m.region} |",
        f"| Repeats | {m.repeats} |",
        f"| Pricer version | {m.pricer_version} |",
        f"| MCP server git SHA | {m.server_sha} |",
        f"| Judge prompt sha256 | `{m.judge_prompt_sha256}` |",
        f"| Methods text sha256 | `{m.methods_sha256}` |",
        f"| Grader version | {m.grader_version} |",
        "",
        "## Pass rate",
        "",
        f"Overall: **{summary.n_passed}/{summary.n_results}** "
        f"({_pct(summary.n_passed, summary.n_results)}).",
        "",
        "Per repeat: " + ", ".join(f"{100 * rate:.0f}%" for rate in rates) + spread,
        "",
        "| Category | Passed | Rate |",
        "| --- | --- | --- |",
    ]
    for category, (p, t) in sorted(summary.category_counts.items()):
        lines.append(f"| {category} | {p}/{t} | {_pct(p, t)} |")
    lines += ["", "| Case | Category | Passed |", "| --- | --- | --- |"]
    for case_id, (category, p, t) in summary.case_counts.items():
        lines.append(f"| {case_id} | {category} | {p}/{t} |")
    lines += ["", "## Failures by grader", "", "| Grader | Failures |", "| --- | --- |"]
    for name in ("trajectory", "traceability", "mentions", "refusal", "judge"):
        lines.append(f"| {name} | {summary.grader_failures.get(name, 0)} |")
    lines += ["", "Outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(summary.outcomes.items()))]
    cost = f"US${summary.cost_estimate_usd:.2f}" if summary.cost_estimate_usd is not None else "n/a"
    lines += [
        "",
        "## Tokens, latency and cost",
        "",
        f"- Model tokens: {summary.input_tokens:,} in, {summary.output_tokens:,} out.",
        f"- Judge tokens: {summary.judge_input_tokens:,} in, {summary.judge_output_tokens:,} out.",
        f"- Latency per run (judge excluded): p50 {summary.latency_p50_s:.1f} s, "
        f"p95 {summary.latency_p95_s:.1f} s.",
        f"- Cost: {cost}. This is an estimate from the price table ({summary.prices.source_url}, "
        f"retrieved {summary.prices.retrieved}); the AWS bill is the authority.",
        "",
        "## Judge calibration",
        "",
    ]
    cal = summary.calibration
    if cal is None:
        lines.append("No case in this run has an owner score.")
    else:
        lines.append(
            f"Judge vs owner on {cal.n} scored runs: within ±1 {cal.within_one}/{cal.n}, "
            f"exact {cal.exact}/{cal.n}."
        )
        if not cal.trusted:
            lines.append("")
            lines.append(
                "**Judge NOT TRUSTED:** it disagrees with the owner by more than one point on "
                f"{cal.n - cal.within_one} of {cal.n}. Fix the judge prompt before using its "
                "scores."
            )
    lines += ["", "## Failed runs", ""]
    if not summary.failures:
        lines.append("None.")
    for case_id, repeat, reasons in summary.failures:
        lines.append(f"- {case_id} (repeat {repeat}): " + " | ".join(reasons))
    return "\n".join(lines) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_run(out: Path, results: Sequence[CaseResult], summary: RunSummary) -> None:
    """Writes ``transcripts.jsonl`` (one line per case and repeat) and ``summary.md``.

    Each file is written to a temporary file and renamed, so a crash leaves no half file.

    Args:
        out: The run directory (created).
        results: Every graded (case, repeat).
        summary: The summary.
    """
    out.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(
            {**r.transcript.model_dump(mode="json"), "result": r.to_result_line()},
            ensure_ascii=False,
        )
        for r in results
    ]
    _write_atomic(out / "transcripts.jsonl", "".join(line + "\n" for line in lines))
    _write_atomic(out / "summary.md", render_summary_md(summary))
