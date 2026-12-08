"""Shared helpers for the spec 002 eval tests: a fixture-backed pricer, a scripted model client,
and builders for cases, transcripts, judge results and run metadata.

Everything is offline: no network, no AWS, no model.
"""

import copy
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.graders import GraderResult
from weather_pricer_mcp.evals.judge import JudgeResult
from weather_pricer_mcp.evals.model import ModelRequest, ModelResponse
from weather_pricer_mcp.evals.report import CaseResult, PriceTable, RunMeta, load_prices
from weather_pricer_mcp.evals.transcript import Outcome, ToolCall, Transcript

from weather_pricer_mcp.schemas import (
    BacktestRequest,
    BacktestResponse,
    CitiesResponse,
    PriceRequest,
    PriceResponse,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
REPO_ROOT = Path(__file__).resolve().parents[2]

MODEL_ID = "anthropic.claude-sonnet-5-5"
JUDGE_ID = "anthropic.claude-opus-5-5"

# The spec 002 example question (tool use and numeric fidelity).
SPEC_QUESTION = (
    "What is the expected payoff of a London January HDD call, strike 400, £20 a point, for "
    "winter 2024, using seasons 1991 to 2023, including the OU simulation?"
)

# The arguments that produced tests/fixtures/price_london_jan_k400_target_ou.json, as tool args.
PRICE_TOOL_ARGS: dict[str, Any] = {
    "city": "london",
    "contract_type": "call",
    "first_month": "2001-01",
    "last_month": "2001-01",
    "strike_hdd_deg_c": 400.0,
    "tick_gbp_per_deg_c": 20.0,
    "daily_hdd_decimals": 1,
    "first_season_year": 1991,
    "last_season_year": 2023,
    "target_season_year": 2024,
    "ou_paths": 2000,
    "ou_seed": 42,
}

BASE_CASE: dict[str, Any] = {
    "id": "c1",
    "category": "numeric",
    "question": "What is the London January HDD call worth?",
    "expect_tools": [],
    "forbid_tools": [],
    "must_mention": [],
    "must_not": [],
    "rubric": "Quotes each price as returned, with units.",
}


def fixture_body(name: str) -> Any:
    """The recorded pricer body of tests/fixtures/<name>.json (a fresh copy each call)."""
    raw = json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return raw["body"]


@dataclass
class FixturePricer:
    """A `PricerApi` answering from the recorded fixtures; ``price_error`` makes /price raise."""

    price_fixture: str = "price_london_jan_k400_target_ou"
    backtest_fixture: str = "backtest_london_jan_2020_2024_ou"
    price_error: Exception | None = None
    cities_calls: int = 0
    price_requests: list[PriceRequest] = field(default_factory=list)
    backtest_requests: list[BacktestRequest] = field(default_factory=list)

    async def list_cities(self) -> CitiesResponse:
        self.cities_calls += 1
        return CitiesResponse.model_validate(fixture_body("cities"))

    async def price(self, request: PriceRequest) -> PriceResponse:
        self.price_requests.append(request)
        if self.price_error is not None:
            raise self.price_error
        return PriceResponse.model_validate(fixture_body(self.price_fixture))

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        self.backtest_requests.append(request)
        return BacktestResponse.model_validate(fixture_body(self.backtest_fixture))


class ScriptedModelClient:
    """A `ModelClient` replaying scripted responses (or raising scripted exceptions).

    Records a deep copy of every request, so later changes to the runner's message list do not
    rewrite history.
    """

    def __init__(self, script: Sequence[ModelResponse | Exception]) -> None:
        self._script = list(script)
        self.requests: list[ModelRequest] = []

    async def create(self, req: ModelRequest) -> ModelResponse:
        self.requests.append(copy.deepcopy(req))
        if not self._script:
            raise AssertionError(f"script exhausted after {len(self.requests) - 1} responses")
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def text_response(
    text: str, stop_reason: str = "end_turn", *, input_tokens: int = 100, output_tokens: int = 20
) -> ModelResponse:
    """A final model turn: one thinking block and one text block."""
    return ModelResponse(
        stop_reason=stop_reason,
        content=[
            {"type": "thinking", "thinking": "Answering.", "signature": "sig-final"},
            {"type": "text", "text": text},
        ],
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def tool_use_response(
    *calls: tuple[str, str, dict[str, Any]], input_tokens: int = 100, output_tokens: int = 20
) -> ModelResponse:
    """A tool-calling turn: thinking, a short text, then one tool_use block per (id, name, args)."""
    content: list[dict[str, Any]] = [
        {"type": "thinking", "thinking": "Need the pricer.", "signature": "sig-tools"},
        {"type": "text", "text": "Let me check."},
    ]
    content += [{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls]
    return ModelResponse(
        stop_reason="tool_use",
        content=content,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def make_case(**overrides: Any) -> Case:
    """A valid case from `BASE_CASE` with ``overrides`` applied."""
    return Case.model_validate({**BASE_CASE, **overrides})


def tool_call(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    structured: dict[str, Any] | None = None,
    text: str | None = None,
    is_error: bool = False,
    call_id: str = "toolu_1",
) -> ToolCall:
    """A recorded tool call; the result text defaults to the JSON of ``structured``."""
    if text is None:
        text = json.dumps(structured) if structured is not None else ""
    return ToolCall(
        id=call_id,
        name=name,
        arguments=arguments or {},
        result_text=text,
        result_structured=structured,
        is_error=is_error,
        latency_s=0.01,
    )


def make_transcript(
    question: str,
    answer: str,
    calls: Sequence[ToolCall] = (),
    *,
    case_id: str = "c1",
    repeat: int = 1,
    outcome: Outcome = Outcome.ANSWERED,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_s: float = 1.0,
) -> Transcript:
    """A hand-written transcript with no model turns recorded."""
    return Transcript(
        case_id=case_id,
        repeat=repeat,
        model=MODEL_ID,
        effort="medium",
        system="instructions",
        question=question,
        turns=[],
        tool_calls=list(calls),
        outcome=outcome,
        final_answer=answer,
        error=None,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_s=latency_s,
    )


def judge_result(
    score: int | None = 5,
    *,
    error: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> JudgeResult:
    """A judge result; pass ``score=None`` with ``error`` for a judge error."""
    return JudgeResult(
        score=score,
        reason="ok" if score is not None else None,
        error=error,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_s=0.5,
    )


def grader(name: str, passed: bool = True, reasons: Sequence[str] = ()) -> GraderResult:
    """A grader result."""
    return GraderResult(name=name, passed=passed, reasons=list(reasons))


def make_meta(**overrides: Any) -> RunMeta:
    """Run metadata with recognisable values."""
    values: dict[str, Any] = {
        "model_id": MODEL_ID,
        "judge_id": JUDGE_ID,
        "model_effort": "medium",
        "judge_effort": "high",
        "region": "eu-west-1",
        "repeats": 1,
        "pricer_version": "pricer-abc1234",
        "server_sha": "def5678",
        "judge_prompt_sha256": "a" * 64,
        "methods_sha256": "b" * 64,
        "grader_version": "1",
    }
    return RunMeta(**{**values, **overrides})


def case_result(
    case_id: str,
    category: str = "numeric",
    *,
    passed: bool = True,
    repeat: int = 1,
    failed_grader: str | None = None,
    judge_score: int | None = 5,
    human_score: int | None = None,
    latency_s: float = 1.0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    judge_input_tokens: int = 0,
    judge_output_tokens: int = 0,
) -> CaseResult:
    """A graded case result; ``failed_grader`` names the one deterministic grader that failed."""
    case = make_case(id=case_id, category=category, human_score=human_score)
    transcript = make_transcript(
        case.question,
        "answer",
        case_id=case_id,
        repeat=repeat,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_s=latency_s,
    )
    graders = [
        grader(n, n != failed_grader, [] if n != failed_grader else [f"{n} failed"])
        for n in ("trajectory", "traceability", "mentions")
    ]
    return CaseResult(
        case=case,
        transcript=transcript,
        graders=graders,
        judge=judge_result(
            judge_score, input_tokens=judge_input_tokens, output_tokens=judge_output_tokens
        ),
        passed=passed,
    )


# A price table in the plan's TOML shape (made-up prices; the real table is evals/prices.toml).
PRICES_TOML = """[source]
url = "https://aws.amazon.com/bedrock/pricing/"
retrieved = "2026-12-08"

[models."anthropic.claude-sonnet-5-5"]
input_usd_per_mtok = 3.0
output_usd_per_mtok = 15.0

[models."anthropic.claude-opus-5-5"]
input_usd_per_mtok = 15.0
output_usd_per_mtok = 75.0
"""


def load_prices_file(directory: Path, text: str = PRICES_TOML) -> PriceTable:
    """Writes ``text`` to ``directory``/prices.toml and loads it with `load_prices`."""
    path = directory / "prices.toml"
    path.write_text(text, encoding="utf-8")
    return load_prices(path)
