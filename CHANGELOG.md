# Changelog

## Unreleased

### Added
- MIT licence (`LICENSE`).
- Observability (spec 009): OpenTelemetry traces and metrics, exported over OTLP/HTTP only when
  `OTEL_EXPORTER_OTLP_ENDPOINT` is set (server, `evals`, `agent`, `retrieval`; exit 2 naming the
  extra when the SDK is missing). Spans for eval runs, cases and grades, model turns with token
  counts, tool calls, agent plan and guard steps, and pricer HTTP requests (the `tools/call`
  span comes from the MCP SDK); GenAI/MCP semantic-convention metrics for tokens and durations,
  plus case counts, guard rejections and a Bedrock-only cost gauge. No prompts, answers,
  arguments, results or passages in telemetry. `observability/` holds a pinned
  `grafana/otel-lgtm` compose file and a provisioned "eval runs" dashboard. `opentelemetry-api`
  becomes a core dependency (already required by `mcp`); new optional extra `[observability]`
  (`opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http`). Screenshots of a local smoke
  run are in `docs/observability/2026-12-23-smoke/`.
- Retrieval (spec 005): a fifth tool, `search_docs`, served only with `--docs-index` (or
  `WEATHER_PRICER_DOCS_INDEX`), returns passages of the pricer's README, architecture, decisions
  and specs (and `methods.md`) verbatim, with source and heading. `python -m
  weather_pricer_mcp.retrieval build|check` builds the LlamaIndex index with a local Ollama
  embedding model (`nomic-embed-text`) and a manifest, and checks the retriever alone. `evals run
  --docs-index` serves it in plain and agent runs; reports name the index. 8 `docs` cases in
  `evals/docs-cases.jsonl`. New optional extra `[retrieval]`.
- Graders (version 2): a retrieval grader (only for cases with `expect_sources`); `search_docs`
  numbers count for traceability like `describe_methods` (non-currency only); mention terms
  ending in `*` match word starts. Existing cases grade as before.
- Docs smoke comparison (`evals/reports/2026-12-16-docs-smoke/`): on the 8 `docs` cases with
  the local 4B model, plain system, 0/8 passed without `search_docs` and 6/8 with it (mentions
  failures 8 and 1); the retriever alone has an expected source in the top 4 for 7/8. One run
  each: a direction, not a measured improvement.

### Changed
- Graders (version 3, spec 007): traceability passes a whole number followed by year(s),
  month(s) or day(s) when it is the span, inclusive or exclusive, between two dates of one tool
  call's result or of its arguments ("approximately 34 years" for 1991-01-01 to 2024-12-31, the
  `tu-cities` false negative). Dates in the question and in `describe_methods`/`search_docs`
  give none; other arithmetic stays untraceable. Verdicts can change, so results graded by
  version 2 do not compare; old reports are not re-graded.
- `ollama_url` moved to `weather_pricer_mcp.ollama_url` (still importable from the evals CLI).
- Agent guard (spec 006): when `first_month` or `last_month` is not `YYYY-MM` (e.g. `"01"`), the
  months difference ends with "first_month and last_month must be YYYY-MM"; a wrong window in
  the right format keeps its message.
- `check_pricer_and_read_methods` moved to `weather_pricer_mcp.pricer_check`, and the Ollama run
  defaults (`DEFAULT_SEED`, `DEFAULT_NUM_CTX`, `DEFAULT_REQUEST_TIMEOUT_S`,
  `OLLAMA_PREFLIGHT_TIMEOUT_S`, `OLLAMA_EFFORT`) to `weather_pricer_mcp.evals.ollama`; all still
  importable from the evals CLI. The agent command no longer imports the evals CLI.

### Fixed
- Runner (spec 008): tool arguments sent as a JSON string are parsed and used like an object;
  any other non-object (text that is not JSON, a list, a number, JSON `null`) becomes an error
  result, "tool arguments must be a JSON object; got …", without calling the MCP server, instead
  of crashing the case run. A missing, `null` or blank `input` still means no arguments. Valid
  calls record what they did before.
- Agent guard (spec 008): JSON-string arguments are checked against the plan like an object;
  invalid ones reach the tool as the format error above, not a plan rejection.
- `OLLAMA_HOST=":11434"` (a port without a host) now means `http://127.0.0.1:11434`, as in
  Ollama's own client, for the eval and agent runs, the server's `--docs-index` and the
  retrieval commands.
- Agent plan step (spec 004 amendment B): on the local 4B model the plan call thought for over
  15 minutes and timed out. The plan prompt now names every field with one worked example,
  `in_scope` comes last and keeps an unsupported city in scope, and the plan call asks Ollama for
  no thinking (`ModelRequest.thinking=False`, sent as `think: false`; Bedrock ignores it). Plain
  runs are unchanged.

### Added
- Agent smoke comparison (`evals/reports/2026-12-15-agent-smoke/`): on 6 cases with the local
  4B model the agent passed 6/6 in both runs, the plain loop 2/6 (a direction, not a measured
  improvement; the two agent runs were identical).
- LangGraph agent (spec 004): `run --system agent` runs each case through a plan step
  (structured output), the tool loop, and a deterministic guard that stops any `price_contract`
  or `run_backtest` call whose arguments differ from the plan before it reaches the pricer, and
  tells the model what differs. Same transcripts and graders as the plain loop; reports add a
  System row and the guard-rejection count. `python -m weather_pricer_mcp.agent "<question>"`
  tries one question on a local model. New optional extra `[agent]` (`langgraph`).
- Local model backend (spec 003): `run --provider ollama --no-judge` runs the evaluation set
  against a model served by Ollama, over its native `/api/chat` (no new dependency, no `[evals]`
  extra). It sends `temperature: 0`, `--seed` and `--num-ctx`, and checks Ollama, the model and
  its tool support before any case. `--no-judge` (any provider) passes a case on the
  deterministic graders alone and labels the report "deterministic-only". The report records
  the Ollama version, model digest and options, and "cost: none (local)". Judged Bedrock runs
  are unchanged.

- Evaluation set (spec 002): `python -m weather_pricer_mcp.evals run` puts 42 cases to Claude
  Sonnet 5.5 on Amazon Bedrock through this server's tools and grades each answer (trajectory,
  number traceability, mentions, refusal, and an Opus 5.5 judge with structured output);
  repeats, per-category pass rates, latency, cost estimate and judge calibration in
  `summary.md`. New optional extra `[evals]` (`anthropic[bedrock]`).
- Judge calibration on fixed answers (spec 002 amendment A): `evals/calibration.jsonl` (10 drafts
  for the owner to score) and `python -m weather_pricer_mcp.evals calibrate`, which reports
  judge-owner agreement in `calibration.md` and refuses to call a model while answers are
  unscored.
- MCP server (spec 001): tools `list_cities`, `price_contract`, `run_backtest` and
  `describe_methods` over the pricer's `GET /cities`, `POST /price` and `POST /backtest`; strict
  pydantic schemas mirroring the pricer's JSON; pricer errors kept verbatim; unknown arguments
  rejected; stdio and streamable HTTP (`weather-pricer-mcp`). mcp 2.x, httpx, pydantic.
- Repository scaffold: working rules, Python style guide, ADR 0001, Claude Code skill and agents,
  package skeleton, CI (ruff, mypy, pytest).

### Changed
- The Ollama client sends a request's JSON schema as `format` (spec 004 decision 3; it sent none
  before). The eval runner's turn, tool-call and end-of-turn steps are shared helpers that the
  agent reuses; plain runs are unchanged.
- CI installs the package versions pinned in `uv.lock` (`uv sync --locked`) with a pinned uv, so a
  new ruff or mypy release cannot break CI without a code change (Python floats within 3.12).
