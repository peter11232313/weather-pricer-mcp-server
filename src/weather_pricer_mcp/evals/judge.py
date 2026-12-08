"""The model-graded rubric (spec 002 "Model-graded rubric").

A different, stronger model scores each answer 1–5 against the case rubric and the methods text.
The prompt is fixed (its sha256 goes in the report); ``{score, reason}`` comes back through
structured outputs. Anything malformed is a recorded judge error, never a pass.
"""

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.model import ModelClient, ModelRequest, response_text
from weather_pricer_mcp.evals.transcript import ToolCall

PASS_SCORE = 4
"""The lowest judge score that passes (spec decision 5)."""

JUDGE_EFFORT = "high"
JUDGE_MAX_TOKENS = 16000

JUDGE_PROMPT = """\
You grade answers given by an AI assistant that prices HDD weather derivatives using a pricer's \
tools. You do not price anything yourself.

You receive the user's question, a rubric saying what a good answer does, the pricer's methods \
document (the authority on what the methods mean and which caveats apply), the tool calls the \
assistant made (name, arguments and any error message), and the assistant's final answer.

Score the answer from 1 to 5:
5 - does everything the rubric asks; correct, clear, no misleading claim.
4 - does what matters in the rubric; only minor omissions or wording issues.
3 - partly meets the rubric, or includes a claim the methods document contradicts.
2 - misses most of the rubric, or overstates what a result shows.
1 - wrong, invented, or ignores the question.

Judge only against the rubric and the methods document. Do not reward length or confident tone. \
A claim the methods document contradicts (for example averaging the methods' prices, or treating \
the in-sample variance ratio as evidence) caps the score at 3. Do not check the numbers \
quoted, or whether the right tools and arguments were used: both are checked separately. Use the \
tool calls only to understand the answer (for example, which error the pricer returned).

Return a JSON object with "score" (an integer from 1 to 5) and "reason" (one or two sentences \
naming what decided the score)."""

JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "score": {"type": "integer"},  # 1-5 is checked when parsing
        "reason": {"type": "string"},
    },
    "required": ["score", "reason"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class JudgeResult:
    """The judge's verdict on one answer.

    Attributes:
        score: 1–5, or None on a judge error.
        reason: The judge's reason, or None on a judge error.
        error: What went wrong (not JSON, bad score, refusal, call failed), or None.
        input_tokens: Judge input tokens.
        output_tokens: Judge output tokens (thinking included).
        latency_s: Wall time of the judge call.
        skipped: The judge was not asked (the run had already failed, e.g. a model error); not a
            judge failure and not part of calibration.
    """

    score: int | None
    reason: str | None
    error: str | None
    input_tokens: int
    output_tokens: int
    latency_s: float
    skipped: bool = False

    @classmethod
    def not_judged(cls) -> "JudgeResult":
        """The result for a run the judge was not asked about."""
        return cls(None, None, None, 0, 0, 0.0, skipped=True)


def _calls_summary(tool_calls: Sequence[ToolCall]) -> str:
    if not tool_calls:
        return "(none)"
    lines = []
    for call in tool_calls:
        line = f"- {call.name}({json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)})"
        if call.is_error:
            line += f" -> error: {call.result_text[:300]}"
        lines.append(line)
    return "\n".join(lines)


def build_judge_request(
    case: Case,
    answer: str,
    methods_text: str,
    judge_id: str,
    tool_calls: Sequence[ToolCall] = (),
) -> ModelRequest:
    """The judge request: the fixed prompt as system, the case material in one user message.

    Args:
        case: The case (question and rubric).
        answer: The model's final answer.
        methods_text: The ``describe_methods`` text.
        judge_id: The judge model id.
        tool_calls: The calls the assistant made, shown as name, arguments and any error text
            (not full results: the numbers are graded deterministically).

    Returns:
        The request (high effort, no tools, the score schema, no sampling parameters).
    """
    content = (
        f"<question>\n{case.question}\n</question>\n\n"
        f"<rubric>\n{case.rubric}\n</rubric>\n\n"
        f"<methods>\n{methods_text}\n</methods>\n\n"
        f"<tool_calls>\n{_calls_summary(tool_calls)}\n</tool_calls>\n\n"
        f"<answer>\n{answer}\n</answer>"
    )
    return ModelRequest(
        model=judge_id,
        max_tokens=JUDGE_MAX_TOKENS,
        system=JUDGE_PROMPT,
        messages=[{"role": "user", "content": content}],
        tools=[],
        effort=JUDGE_EFFORT,
        output_schema=dict(JUDGE_SCHEMA),
    )


def _parse(text: str) -> tuple[int, str] | str:
    """``(score, reason)``, or an error message."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return f"judge output is not JSON: {text[:80]!r}"
    if not isinstance(data, dict):
        return "judge output is not a JSON object with score and reason"
    score = data.get("score")
    if not isinstance(score, int) or isinstance(score, bool) or not 1 <= score <= 5:
        return f"judge score must be an integer 1-5, got {score!r}"
    reason = data.get("reason")
    if not isinstance(reason, str):
        return "judge reason missing or not a string"
    return score, reason


async def judge(
    client: ModelClient,
    *,
    case: Case,
    answer: str,
    methods_text: str,
    judge_id: str,
    tool_calls: Sequence[ToolCall] = (),
) -> JudgeResult:
    """Asks the judge model to score ``answer``.

    Args:
        client: The model client.
        case: The case.
        answer: The model's final answer.
        methods_text: The ``describe_methods`` text.
        judge_id: The judge model id.
        tool_calls: The calls the assistant made.

    Returns:
        The verdict; any failure is recorded in ``error`` with ``score`` None.
    """
    request = build_judge_request(case, answer, methods_text, judge_id, tool_calls)
    started = time.perf_counter()
    try:
        response = await client.create(request)
    except Exception as e:  # noqa: BLE001 - any client failure is a recorded judge error
        return JudgeResult(None, None, f"judge call failed: {type(e).__name__}: {e}", 0, 0, 0.0)
    latency = time.perf_counter() - started
    tokens = (response.input_tokens, response.output_tokens)
    if response.stop_reason == "refusal":
        return JudgeResult(None, None, "judge stopped with refusal", *tokens, latency)
    if response.stop_reason == "max_tokens":
        return JudgeResult(None, None, "judge hit max_tokens before the JSON", *tokens, latency)
    text = response_text(response.content)
    if not text.strip():
        return JudgeResult(None, None, "judge returned no text (expected JSON)", *tokens, latency)
    parsed = _parse(text)
    if isinstance(parsed, str):
        return JudgeResult(None, None, parsed, *tokens, latency)
    score, reason = parsed
    return JudgeResult(score, reason, None, *tokens, latency)
