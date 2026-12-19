"""Command line: ``python -m weather_pricer_mcp.evals run [options]`` (spec 002 "Runner").

The only evals module that reads the environment, prints or exits. The Bedrock client (and the
``anthropic`` SDK) is imported only when a Bedrock run or ``calibrate`` starts; a local Ollama run
(spec 003) does not need the ``[evals]`` extra.
"""

import argparse
import hashlib
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import anyio
from opentelemetry.trace import Link

from weather_pricer_mcp import telemetry
from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.evals.calibration import (
    CalibrationEntry,
    CalibrationResult,
    calibrate,
    load_calibration,
    unscored_ids,
    write_calibration,
)
from weather_pricer_mcp.evals.cases import Case, load_cases
from weather_pricer_mcp.evals.errors import EvalConfigError, EvalError
from weather_pricer_mcp.evals.graders import GRADER_VERSION, case_passed, grade_all
from weather_pricer_mcp.evals.judge import JUDGE_EFFORT, JUDGE_PROMPT, JudgeResult, judge
from weather_pricer_mcp.evals.model import ModelClient
from weather_pricer_mcp.evals.ollama import (  # the run defaults: re-exported (moved, spec 006)
    DEFAULT_NUM_CTX as DEFAULT_NUM_CTX,
)
from weather_pricer_mcp.evals.ollama import (
    DEFAULT_OLLAMA_URL,
    OllamaModelClient,
    ollama_preflight,
)
from weather_pricer_mcp.evals.ollama import (
    DEFAULT_REQUEST_TIMEOUT_S as DEFAULT_REQUEST_TIMEOUT_S,
)
from weather_pricer_mcp.evals.ollama import (
    DEFAULT_SEED as DEFAULT_SEED,
)
from weather_pricer_mcp.evals.ollama import (
    OLLAMA_EFFORT as OLLAMA_EFFORT,
)
from weather_pricer_mcp.evals.ollama import (
    OLLAMA_PREFLIGHT_TIMEOUT_S as OLLAMA_PREFLIGHT_TIMEOUT_S,
)
from weather_pricer_mcp.evals.report import (
    CaseResult,
    DocsIndexMeta,
    PriceTable,
    RunMeta,
    load_prices,
    summarise,
    write_run,
)
from weather_pricer_mcp.evals.runner import MAX_TOOL_CALLS, CaseRunner, run_all, run_case
from weather_pricer_mcp.evals.transcript import Outcome, Transcript
from weather_pricer_mcp.ollama_url import ollama_url as ollama_url  # re-export (moved, spec 005)
from weather_pricer_mcp.pricer_check import (  # re-export (moved, spec 006)
    check_pricer_and_read_methods as check_pricer_and_read_methods,
)
from weather_pricer_mcp.retrieval.ollama_embed import DEFAULT_EMBED_MODEL, make_embedder
from weather_pricer_mcp.retrieval.passages import DocsIndexError, DocsSearch
from weather_pricer_mcp.tools import read_methods_text

RAW_TRANSCRIPTS = "raw-transcripts.jsonl"
"""Written as each run finishes, before grading, so a crash or Ctrl-C keeps the paid work.

A recovery journal, appended without atomic writes: a reader should tolerate a truncated last
line."""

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
    run.add_argument(
        "--provider",
        choices=("bedrock", "ollama"),
        default="bedrock",
        help="where the model under test runs (ollama: local, needs --no-judge)",
    )
    run.add_argument(
        "--system",
        choices=("plain", "agent"),
        default="plain",
        help="plain: the tool loop; agent: the spec 004 plan + guard graph ([agent] extra)",
    )
    run.add_argument(
        "--no-judge",
        action="store_true",
        help="call no judge: a case passes on the deterministic graders alone",
    )
    run.add_argument("--seed", type=int, default=DEFAULT_SEED, help="ollama: sampling seed")
    run.add_argument(
        "--num-ctx", type=int, default=DEFAULT_NUM_CTX, help="ollama: context window (tokens)"
    )
    run.add_argument(
        "--request-timeout",
        type=float,
        default=DEFAULT_REQUEST_TIMEOUT_S,
        help="ollama: seconds to wait for one model reply",
    )
    run.add_argument(
        "--ollama-url",
        default=None,
        help=f"ollama: server URL (default: OLLAMA_HOST, else {DEFAULT_OLLAMA_URL})",
    )
    run.add_argument(
        "--docs-index",
        type=Path,
        default=None,
        help="serve search_docs from this docs index (spec 005; [retrieval] extra; the query "
        "embeddings need a local Ollama, also for Bedrock runs)",
    )
    run.add_argument(
        "--embed-model",
        default=None,
        help="the index's Ollama embedding model (default: WEATHER_PRICER_EMBED_MODEL, else "
        f"{DEFAULT_EMBED_MODEL})",
    )
    cal = sub.add_parser(
        "calibrate", help="judge the owner-scored answers and report agreement (no pricer)"
    )
    cal.add_argument("--calibration", type=Path, default=Path("evals/calibration.jsonl"))
    cal.add_argument("--cases", type=Path, default=Path("evals/cases.jsonl"))
    cal.add_argument("--judge", default=DEFAULT_JUDGE, help="judge model (Bedrock id)")
    cal.add_argument(
        "--out", type=Path, default=None, help="default evals/results/<time>-calibrate-<judge>"
    )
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


def _progress_writer(raw: Path) -> Callable[[Transcript], None]:
    """Prints progress and appends each finished transcript to ``raw`` (kept if the run dies)."""

    def on_transcript(transcript: Transcript) -> None:
        with raw.open("a", encoding="utf-8", newline="\n") as f:
            f.write(transcript.model_dump_json() + "\n")
        print(
            f"  {transcript.case_id} #{transcript.repeat}: {transcript.outcome.value} "
            f"({len(transcript.tool_calls)} tool calls, {transcript.latency_s:.1f} s)",
            file=sys.stderr,
        )

    return on_transcript


def _default_out(model: str, label: str = "", *, strip_prefix: bool = True) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    # Bedrock ids drop their "anthropic." prefix; local names such as qwen3.5:4b are kept whole.
    name = re.sub(r"[^A-Za-z0-9._-]", "-", model.rsplit(".", 1)[-1] if strip_prefix else model)
    return Path("evals/results") / f"{stamp}-{label + '-' if label else ''}{name}"


def _prepare_out(out: Path) -> None:
    """Creates the run directory before any paid call; refuses a non-empty one.

    Raises:
        EvalConfigError: The directory cannot be created, or already holds files.
    """
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise EvalConfigError(f"cannot create output directory {out}: {e}") from e
    if any(out.iterdir()):
        raise EvalConfigError(f"output directory {out} is not empty; choose another --out")


async def grade_and_judge(
    transcripts: Sequence[Transcript],
    cases: Sequence[Case],
    client: ModelClient,
    methods_text: str,
    judge_id: str,
    *,
    no_judge: bool = False,
) -> list[CaseResult]:
    """Grades every transcript and asks the judge about the answered ones.

    Runs that did not end with an answer have already failed; judging them would only spend
    tokens, so they get `JudgeResult.not_judged`. With ``no_judge`` (spec 003) no run is judged
    and the deterministic-only pass rule applies.

    Args:
        transcripts: The runs.
        cases: The cases they came from.
        client: The model client for the judge.
        methods_text: The ``describe_methods`` text.
        judge_id: The judge model id.
        no_judge: Never call the judge (``--no-judge``).

    Returns:
        One result per transcript, in order.
    """
    by_id = {c.id: c for c in cases}
    results: list[CaseResult] = []
    for transcript in transcripts:
        case = by_id[transcript.case_id]
        graders = grade_all(case, transcript, methods_text=methods_text)
        if no_judge or transcript.outcome != Outcome.ANSWERED:
            verdict = JudgeResult.not_judged()
        else:
            verdict = await judge(
                client,
                case=case,
                answer=transcript.final_answer,
                methods_text=methods_text,
                judge_id=judge_id,
                tool_calls=transcript.tool_calls,
            )
        passed = case_passed(case, transcript, graders, verdict, deterministic_only=no_judge)
        results.append(CaseResult(case, transcript, graders, verdict, passed))
    return results


async def _run(
    args: argparse.Namespace,
    cases: list[Case],
    prices: PriceTable,
    settings: Settings,
    client: ModelClient,
    out: Path,
    *,
    effort: str,
    meta_fields: dict[str, Any],
    case_runner: CaseRunner = run_case,
    docs: DocsSearch | None = None,
) -> int:
    try:
        methods = await check_pricer_and_read_methods(settings)
        _prepare_out(out)
    except EvalConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"running {len(cases)} cases x {args.repeats} on {args.model}", file=sys.stderr)
    with telemetry.run_labels(
        system=args.system, provider=args.provider, model=args.model, run_id=out.name
    ) as labels:
        run_attributes = {
            telemetry.GEN_AI_REQUEST_MODEL: args.model,
            telemetry.GEN_AI_PROVIDER_NAME: labels.provider,
            telemetry.EVAL_SYSTEM: args.system,
            telemetry.EVAL_RUN_CASE_COUNT: len(cases),
            telemetry.EVAL_RUN_REPEATS: args.repeats,
            telemetry.EVAL_RUN_JUDGED: not args.no_judge,
            telemetry.EVAL_RUN_ID: out.name,
        }
        with telemetry.span(telemetry.SPAN_EVAL_RUN, attributes=run_attributes):
            return await _run_and_report(
                args,
                cases,
                prices,
                settings,
                client,
                out,
                methods,
                labels,
                effort=effort,
                meta_fields=meta_fields,
                case_runner=case_runner,
                docs=docs,
            )


async def _run_and_report(
    args: argparse.Namespace,
    cases: list[Case],
    prices: PriceTable,
    settings: Settings,
    client: ModelClient,
    out: Path,
    methods: str,
    labels: telemetry.RunLabels,
    *,
    effort: str,
    meta_fields: dict[str, Any],
    case_runner: CaseRunner,
    docs: DocsSearch | None,
) -> int:
    """Runs, grades and writes the run, inside its ``eval.run`` span (spec 009)."""
    transcripts = await run_all(
        cases,
        client,
        HttpPricerClient(settings),
        model_id=args.model,
        effort=effort,
        repeats=args.repeats,
        max_tool_calls=args.max_tool_calls,
        on_transcript=_progress_writer(out / RAW_TRANSCRIPTS),
        case_runner=case_runner,
        docs=docs,
    )
    if args.no_judge:
        print("no judge: deterministic-only pass rule", file=sys.stderr)
    else:
        print(f"judging with {args.judge}", file=sys.stderr)
    results = await grade_and_judge(
        transcripts, cases, client, methods, args.judge, no_judge=args.no_judge
    )
    meta = RunMeta(
        model_id=args.model,
        judge_id=args.judge,
        model_effort=effort,
        judge_effort=JUDGE_EFFORT,
        repeats=args.repeats,
        pricer_version=args.pricer_version,
        server_sha=_server_sha(),
        judge_prompt_sha256=_sha256(JUDGE_PROMPT),
        methods_sha256=_sha256(methods),
        grader_version=GRADER_VERSION,
        judged=not args.no_judge,
        system=args.system,
        **meta_fields,
    )
    summary = summarise(results, meta, prices)
    _record_results(results, labels)
    # Only priced models get a cost; a local run records none even if the table names it.
    if summary.cost_estimate_usd is not None and args.provider != "ollama":
        telemetry.cost_estimate.set(summary.cost_estimate_usd, labels.metric_attributes())
    write_run(out, results, summary)
    print(
        f"passed {summary.n_passed}/{summary.n_results}; report: {out / 'summary.md'}",
        file=sys.stderr,
    )
    return 0


def _record_results(results: Sequence[CaseResult], labels: telemetry.RunLabels) -> None:
    """One ``eval.grade`` span per result, linked to its ``eval.case`` span, and the case count.

    Pass/fail is known only after grading, when the case spans have ended (plan 009, Q1).
    """
    for result in results:
        case_id, repeat = result.case.id, result.transcript.repeat
        case_span = labels.case_spans.get((case_id, repeat))
        with telemetry.span(
            telemetry.SPAN_EVAL_GRADE,
            attributes={
                telemetry.EVAL_CASE_ID: case_id,
                telemetry.EVAL_CASE_REPEAT: repeat,
                telemetry.EVAL_CASE_PASSED: result.passed,
            },
            links=[Link(case_span)] if case_span is not None else None,
        ):
            pass
        telemetry.case_count.add(
            1,
            {
                **labels.metric_attributes(),
                telemetry.EVAL_CASE_OUTCOME: result.transcript.outcome.value,
                telemetry.EVAL_CASE_PASSED: result.passed,
                telemetry.EVAL_CASE_CATEGORY: result.case.category.value,
            },
        )


def _load_run_inputs(args: argparse.Namespace) -> tuple[Settings, list[Case], PriceTable]:
    """The pricer settings, the selected cases and the price table (no network).

    Raises:
        EvalError: A missing setting, a bad case file or price table, or an unknown ``--only``.
        ValueError: A malformed setting.
    """
    settings = Settings.from_env(os.environ)
    cases = load_cases(args.cases)
    if args.only:
        unknown = sorted(set(args.only) - {c.id for c in cases})
        if unknown:
            raise EvalConfigError(f"unknown case id(s) in --only: {', '.join(unknown)}")
        cases = [c for c in cases if c.id in set(args.only)]
    return settings, cases, load_prices(args.prices)


def _open_docs(args: argparse.Namespace) -> tuple[DocsSearch, DocsIndexMeta]:
    """Opens ``--docs-index`` with the configured embedding model (no Ollama request).

    Raises:
        ImportError: The ``[retrieval]`` extra is not installed.
        DocsIndexError: The index is missing or unreadable, or was built with another model.
    """
    from weather_pricer_mcp.retrieval.index import open_docs_index

    model = args.embed_model or os.environ.get("WEATHER_PRICER_EMBED_MODEL") or DEFAULT_EMBED_MODEL
    embedder = make_embedder(ollama_url(args.ollama_url, os.environ), model)
    docs = open_docs_index(args.docs_index, embedder=embedder, expected_model=model)
    m = docs.manifest
    return docs, DocsIndexMeta(m.pricer_commit, m.embedding_model, m.embedding_digest)


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the command.

    Args:
        argv: Arguments without the program name; ``None`` reads ``sys.argv``.

    Returns:
        The exit code: 0, or 1 when the run cannot start (region, credentials, Ollama, files,
        SDK), or 2 when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set without the ``[observability]``
        extra.
    """
    args = parse_args(argv)
    if args.command == "run" and args.repeats < 1:
        # Checked before any preflight, so a bad argument costs no request (either provider).
        print("error: --repeats must be at least 1", file=sys.stderr)
        return 1
    return telemetry.with_telemetry(os.environ, lambda: _main(args))


def _main(args: argparse.Namespace) -> int:
    case_runner: CaseRunner = run_case
    if args.command == "run" and args.system == "agent":
        # Imported before any preflight, so a missing extra costs no request.
        try:
            from weather_pricer_mcp.agent.graph import run_agent_case
        except ImportError as e:
            print(f"error: --system agent needs the [agent] extra ({e})", file=sys.stderr)
            return 1
        case_runner = run_agent_case
    docs: DocsSearch | None = None
    docs_fields: dict[str, Any] = {}
    if args.command == "run" and args.docs_index is not None:
        # Checked before any preflight, so a bad index or a missing extra costs no request.
        try:
            docs, docs_meta = _open_docs(args)
        except ImportError as e:
            print(f"error: --docs-index needs the [retrieval] extra ({e})", file=sys.stderr)
            return 1
        except DocsIndexError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        docs_fields = {"docs_index": docs_meta}
    if args.command == "run" and args.provider == "ollama":
        return _main_ollama(args, case_runner, docs, docs_fields)
    try:
        from weather_pricer_mcp.evals import bedrock
    except ImportError as e:
        print(f"error: the [evals] extra is not installed ({e})", file=sys.stderr)
        return 1
    if args.command == "calibrate":
        return _main_calibrate(args, bedrock)
    try:
        aws = bedrock.bedrock_preflight(os.environ)
        settings, cases, prices = _load_run_inputs(args)
    except (EvalError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = args.out or _default_out(args.model)
    client = bedrock.client_from_settings(aws)
    return anyio.run(
        partial(
            _run,
            args,
            cases,
            prices,
            settings,
            client,
            out,
            effort=args.effort,
            meta_fields={"region": aws.region, **docs_fields},
            case_runner=case_runner,
            docs=docs,
        )
    )


def _main_ollama(
    args: argparse.Namespace,
    case_runner: CaseRunner = run_case,
    docs: DocsSearch | None = None,
    docs_fields: dict[str, Any] | None = None,
) -> int:
    """``run --provider ollama`` (spec 003): the Ollama preflight first, then the shared run.

    Args:
        args: The parsed arguments.
        case_runner: Runs one case: the plain loop, or the agent (``--system agent``).
        docs: The docs index (``--docs-index``), or None.
        docs_fields: Its ``RunMeta`` field, or empty.

    Returns:
        The exit code: 0, or 1 without ``--no-judge`` (decision 9), when the preflight fails, or
        when the files or settings are invalid.
    """
    if not args.no_judge:
        print(
            "error: local runs need --no-judge (spec 003 decision 4): the judge is a Bedrock model",
            file=sys.stderr,
        )
        return 1
    url = ollama_url(args.ollama_url, os.environ)
    try:
        info = ollama_preflight(url, args.model, timeout_s=OLLAMA_PREFLIGHT_TIMEOUT_S)
        settings, cases, prices = _load_run_inputs(args)
    except (EvalError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = args.out or _default_out(args.model, "ollama", strip_prefix=False)
    client = OllamaModelClient(
        url, seed=args.seed, num_ctx=args.num_ctx, timeout_s=args.request_timeout
    )
    meta_fields: dict[str, Any] = {
        "region": "",
        "provider": "ollama",
        "ollama_version": info.version,
        "model_digest": info.digest,
        "options": client.options,
        **(docs_fields or {}),
    }
    return anyio.run(
        partial(
            _run,
            args,
            cases,
            prices,
            settings,
            client,
            out,
            effort=OLLAMA_EFFORT,
            meta_fields=meta_fields,
            case_runner=case_runner,
            docs=docs,
        )
    )


def _main_calibrate(args: argparse.Namespace, bedrock: ModuleType) -> int:
    """The ``calibrate`` command: free checks first, then AWS, then the judge (no pricer).

    Args:
        args: The parsed arguments.
        bedrock: The ``weather_pricer_mcp.evals.bedrock`` module (imported lazily by `main`).

    Returns:
        The exit code: 0, or 1 when the files are invalid, an entry is unscored, or AWS or the
        output folder is not usable.
    """
    try:
        cases = load_cases(args.cases)
        entries = load_calibration(args.calibration, cases)
        if not entries:
            raise EvalConfigError(f"{args.calibration} has no entries: nothing to calibrate")
        unscored = unscored_ids(entries)
        if unscored:
            raise EvalConfigError(
                f"write the human_score of these calibration entries first: {', '.join(unscored)}"
            )
        # Hashed now: the report must name the file that was judged, even if it changes later.
        file_sha256 = hashlib.sha256(args.calibration.read_bytes()).hexdigest()
        aws = bedrock.bedrock_preflight(os.environ)
        out = args.out or _default_out(args.judge, "calibrate")
        _prepare_out(out)
    except (EvalError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    methods = read_methods_text()
    client = bedrock.client_from_settings(aws)
    print(f"judging {len(entries)} calibration answers with {args.judge}", file=sys.stderr)
    result = anyio.run(_calibrate, entries, cases, client, methods, args.judge)
    result = replace(result, calibration_sha256=file_sha256, server_sha=_server_sha())
    try:
        write_calibration(out, result)
    except OSError as e:
        print(f"error: could not write {out / 'calibration.md'}: {e}", file=sys.stderr)
        return 1
    verdict = "trusted" if result.trusted else "NOT TRUSTED"
    print(
        f"judge within ±1 on {result.within_one}/{result.n} ({verdict}); "
        f"report: {out / 'calibration.md'}",
        file=sys.stderr,
    )
    return 0


async def _calibrate(
    entries: Sequence[CalibrationEntry],
    cases: Sequence[Case],
    client: ModelClient,
    methods: str,
    judge_id: str,
) -> CalibrationResult:
    return await calibrate(entries, cases, client, methods_text=methods, judge_id=judge_id)


if __name__ == "__main__":
    sys.exit(main())
