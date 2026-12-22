"""``python -m weather_pricer_mcp.agent "<question>"``: one question through the agent, by hand.

Runs on a local Ollama model (spec 003's client and options) against the pricer at
``PRICER_URL``, then prints the plan, each tool call (``ok``, ``error`` or ``GUARD REJECTED``)
and the answer. Nothing is graded or written. Needs the ``[agent]`` extra.
"""

import argparse
import json
import os
import sys
from collections.abc import Sequence

import anyio

from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.evals.cases import Case
from weather_pricer_mcp.evals.errors import EvalError
from weather_pricer_mcp.evals.model import response_text
from weather_pricer_mcp.evals.ollama import (
    DEFAULT_NUM_CTX,
    DEFAULT_REQUEST_TIMEOUT_S,
    DEFAULT_SEED,
    OLLAMA_EFFORT,
    OLLAMA_PREFLIGHT_TIMEOUT_S,
    OllamaModelClient,
    ollama_preflight,
)
from weather_pricer_mcp.evals.transcript import Transcript
from weather_pricer_mcp.ollama_url import ollama_url
from weather_pricer_mcp.pricer_check import check_pricer_and_read_methods
from weather_pricer_mcp.server import build_server
from weather_pricer_mcp.telemetry import with_telemetry

DEFAULT_LOCAL_MODEL = "qwen3.5:4b"
"""The model of the spec 003 smoke runs."""


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parses the command line.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The question and the Ollama options.
    """
    parser = argparse.ArgumentParser(
        prog="python -m weather_pricer_mcp.agent",
        description="Ask the spec 004 agent one question, on a local Ollama model.",
    )
    parser.add_argument("question", help="the question, in quotes")
    parser.add_argument("--model", default=DEFAULT_LOCAL_MODEL, help="Ollama model")
    parser.add_argument("--ollama-url", default=None, help="default OLLAMA_HOST, else localhost")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--num-ctx", type=int, default=DEFAULT_NUM_CTX)
    parser.add_argument("--request-timeout", type=float, default=DEFAULT_REQUEST_TIMEOUT_S)
    return parser.parse_args(argv)


def render(transcript: Transcript) -> str:
    """The plan, the calls and the answer of an agent run, for a terminal."""
    lines = ["Plan:"]
    plan_text = response_text(transcript.turns[0].content) if transcript.turns else ""
    try:
        lines.append(json.dumps(json.loads(plan_text), indent=2, ensure_ascii=False))
    except json.JSONDecodeError:
        lines.append(plan_text or "(none)")
    lines += ["", "Tool calls:"]
    for call in transcript.tool_calls:
        arguments = json.dumps(call.arguments, ensure_ascii=False)
        if call.guard_rejected:
            lines.append(f"- {call.name} {arguments}: GUARD REJECTED")
            lines += [f"    {line}" for line in call.result_text.splitlines()]
        elif call.is_error:
            lines.append(f"- {call.name} {arguments}: error: {call.result_text}")
        else:
            lines.append(f"- {call.name} {arguments}: ok")
    if not transcript.tool_calls:
        lines.append("(none)")
    lines += ["", f"Outcome: {transcript.outcome.value}"]
    if transcript.error:
        lines.append(f"Error: {transcript.error}")
    lines += ["", "Answer:", transcript.final_answer or "(none)"]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the command.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        0 when the agent ran (whatever its outcome), 1 when the ``[agent]`` extra is missing or
        Ollama, the model or the pricer is not usable (no question is sent then), 2 when
        ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set without the ``[observability]`` extra.
    """
    args = parse_args(argv)
    return with_telemetry(os.environ, lambda: _ask(args))


def _ask(args: argparse.Namespace) -> int:
    try:
        from weather_pricer_mcp.agent.graph import run_agent_case
    except ImportError as e:
        print(f"error: the agent needs the [agent] extra ({e})", file=sys.stderr)
        return 1
    url = ollama_url(args.ollama_url, os.environ)
    try:
        ollama_preflight(url, args.model, timeout_s=OLLAMA_PREFLIGHT_TIMEOUT_S)
        settings = Settings.from_env(os.environ)
        anyio.run(check_pricer_and_read_methods, settings)
    except (EvalError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    case = Case(id="manual", category="numeric", question=args.question, rubric="not graded")
    client = OllamaModelClient(
        url, seed=args.seed, num_ctx=args.num_ctx, timeout_s=args.request_timeout
    )

    async def run() -> Transcript:
        return await run_agent_case(
            case,
            client,
            build_server(HttpPricerClient(settings)),
            model_id=args.model,
            effort=OLLAMA_EFFORT,
            repeat=1,
        )

    if hasattr(sys.stdout, "reconfigure"):
        # A redirected Windows console may not encode every character of a model's answer.
        sys.stdout.reconfigure(errors="replace")
    print(render(anyio.run(run)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
