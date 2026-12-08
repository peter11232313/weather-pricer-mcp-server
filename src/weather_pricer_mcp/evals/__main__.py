"""Command line: ``python -m weather_pricer_mcp.evals run [options]`` (spec 002 "Runner").

The only evals module that reads the environment, prints or exits. The Bedrock client (and the
``anthropic`` SDK) is imported only when a run starts.
"""

import argparse
import hashlib
import os
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import anyio
from mcp.client import Client
from mcp.types import TextContent

from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.evals.cases import Case, load_cases
from weather_pricer_mcp.evals.errors import EvalError
from weather_pricer_mcp.evals.graders import GRADER_VERSION, case_passed, grade_all
from weather_pricer_mcp.evals.judge import JUDGE_EFFORT, JUDGE_PROMPT, judge
from weather_pricer_mcp.evals.model import ModelClient
from weather_pricer_mcp.evals.report import (
    CaseResult,
    PriceTable,
    RunMeta,
    load_prices,
    summarise,
    write_run,
)
from weather_pricer_mcp.evals.runner import MAX_TOOL_CALLS, run_all
from weather_pricer_mcp.evals.transcript import Transcript
from weather_pricer_mcp.server import build_server

DEFAULT_MODEL = "anthropic.claude-sonnet-5-5"
DEFAULT_JUDGE = "anthropic.claude-opus-5-5"
DEFAULT_EFFORT = "medium"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses the command line.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The parsed arguments.
    """
    parser = argparse.ArgumentParser(
        prog="python -m weather_pricer_mcp.evals",
        description="Run the spec 002 evaluation set on Amazon Bedrock against the pricer.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the cases, grade them and write a report")
    run.add_argument("--model", default=DEFAULT_MODEL, help="model under test (Bedrock id)")
    run.add_argument("--judge", default=DEFAULT_JUDGE, help="judge model (Bedrock id)")
    run.add_argument("--effort", default=DEFAULT_EFFORT, help="effort for the model under test")
    run.add_argument("--repeats", type=int, default=1, help="runs per case (3 for a baseline)")
    run.add_argument("--cases", type=Path, default=Path("evals/cases.jsonl"))
    run.add_argument("--prices", type=Path, default=Path("evals/prices.toml"))
    run.add_argument("--out", type=Path, default=None, help="default evals/results/<time>-<model>")
    run.add_argument("--only", nargs="*", default=None, help="run only these case ids")
    run.add_argument("--max-tool-calls", type=int, default=MAX_TOOL_CALLS)
    run.add_argument("--pricer-version", default="unknown", help="recorded in the report")
    return parser.parse_args(argv)


def _server_sha() -> str:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return done.stdout.strip() or "unknown"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _methods_text(settings: Settings) -> str:
    async with Client(build_server(HttpPricerClient(settings))) as mcp:
        result = await mcp.call_tool("describe_methods", {})
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def _progress(transcript: Transcript) -> None:
    print(
        f"  {transcript.case_id} #{transcript.repeat}: {transcript.outcome.value} "
        f"({len(transcript.tool_calls)} tool calls, {transcript.latency_s:.1f} s)",
        file=sys.stderr,
    )


async def _run(
    args: argparse.Namespace,
    cases: list[Case],
    prices: PriceTable,
    settings: Settings,
    client: ModelClient,
    region: str,
    out: Path,
) -> int:
    methods = await _methods_text(settings)
    print(f"running {len(cases)} cases x {args.repeats} on {args.model}", file=sys.stderr)
    transcripts = await run_all(
        cases,
        client,
        HttpPricerClient(settings),
        model_id=args.model,
        effort=args.effort,
        repeats=args.repeats,
        max_tool_calls=args.max_tool_calls,
        on_transcript=_progress,
    )
    by_id = {c.id: c for c in cases}
    results: list[CaseResult] = []
    print(f"judging with {args.judge}", file=sys.stderr)
    for transcript in transcripts:
        case = by_id[transcript.case_id]
        graders = grade_all(case, transcript, methods_text=methods)
        verdict = await judge(
            client,
            case=case,
            answer=transcript.final_answer,
            methods_text=methods,
            judge_id=args.judge,
            tool_calls=transcript.tool_calls,
        )
        passed = case_passed(case, transcript, graders, verdict)
        results.append(CaseResult(case, transcript, graders, verdict, passed))
    meta = RunMeta(
        model_id=args.model,
        judge_id=args.judge,
        model_effort=args.effort,
        judge_effort=JUDGE_EFFORT,
        region=region,
        repeats=args.repeats,
        pricer_version=args.pricer_version,
        server_sha=_server_sha(),
        judge_prompt_sha256=_sha256(JUDGE_PROMPT),
        methods_sha256=_sha256(methods),
        grader_version=GRADER_VERSION,
    )
    summary = summarise(results, meta, prices)
    write_run(out, results, summary)
    print(
        f"passed {summary.n_passed}/{summary.n_results}; report: {out / 'summary.md'}",
        file=sys.stderr,
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the command.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The exit code: 0, or 1 when the run cannot start (region, credentials, files, SDK).
    """
    args = parse_args(argv)
    try:
        from weather_pricer_mcp.evals import bedrock
    except ImportError as e:
        print(f"error: the [evals] extra is not installed ({e})", file=sys.stderr)
        return 1
    try:
        aws = bedrock.bedrock_preflight(os.environ)
        settings = Settings.from_env(os.environ)
        cases = load_cases(args.cases)
        if args.only:
            cases = [c for c in cases if c.id in set(args.only)]
        prices = load_prices(args.prices)
    except (EvalError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.repeats < 1:
        print("error: --repeats must be at least 1", file=sys.stderr)
        return 1
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = args.out or Path("evals/results") / f"{stamp}-{args.model.rsplit('.', 1)[-1]}"
    client = bedrock.client_from_settings(aws)
    return anyio.run(_run, args, cases, prices, settings, client, aws.region, out)


if __name__ == "__main__":
    sys.exit(main())
