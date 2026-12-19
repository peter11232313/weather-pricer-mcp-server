# Progress

_Last updated: 2026-12-20_

## Done
- Repository created and scaffolded (made public on GitHub 2026-12-11): working rules (AGENTS.md, CLAUDE.md, Python
  style), Claude Code skill and agents, package skeleton, CI (ruff, mypy, pytest).
- **Spec 001 — MCP server** (merged, PR #1): four tools over the pricer, strict schemas, unknown
  arguments rejected, stdio and HTTP. AC10 (owner's manual check in Claude Desktop or Claude
  Code) still open.
- **Spec 002 — evaluation set** (merged, PR #2; offline-complete):
  - harness: case model, number-traceability, trajectory, mention and refusal graders, Opus 5.5
    judge with structured output, Bedrock client (`AsyncAnthropicBedrockMantle`), runner over the
    in-process MCP server, report with repeats, latency and a cost estimate;
  - 42 cases (7 per category), checked against the pricer jar;
  - amendment A: judge calibration on 10 fixed answers (`evals/calibration.jsonl`) and a
    `calibrate` command; the live baseline is deferred to the paid phase;
  - owner's scores in `evals/calibration.jsonl` (2026-12-09): the four wrong-on-purpose answers
    (cal-02, 03, 05, 07) 1, the rest 4;
  - quant review and code review PASS on the harness; all tests green.
- **Spec 003 — local model backend** (merged, PR #5):
  - `OllamaModelClient` over Ollama's native `/api/chat` (httpx, no new dependency), preflight,
    `--provider ollama`, `--no-judge` (deterministic-only pass rule, any provider), `--seed`,
    `--num-ctx`, `--request-timeout`, `--ollama-url`; report metadata and "cost: none (local)";
  - step 0 probe and amendment A (num_ctx 32768, timeout 1800 s, digest from `/api/tags`);
  - Ollama 0.40.21 and `qwen3.5:4b` on D: (`OLLAMA_MODELS=D:\ollama-models`);
  - smoke result committed (`evals/reports/2026-12-10-ollama-smoke/`): 2/6 in both runs; the same
    seed did not give identical runs (3 of 6 answers differed), and the spec now says so;
  - 561 tests; two code review rounds PASS, their SHOULDs taken.
- **Spec 004 — LangGraph agent** (merged, PR #8, 2026-12-15):
  - plan node (structured output, strict plan model), act node over the shared runner helpers,
    deterministic argument guard (months, strike, cities; backtests on `first_season_year` only);
    LangGraph over the existing `ModelClient`, optional `[agent]` extra;
  - `evals run --system {plain,agent}`, guard rejections in `summary.md`;
    `python -m weather_pricer_mcp.agent "<question>"` for one question by hand;
  - Ollama client sends `output_schema` as `format`; `ToolCall.guard_rejected` (left out of
    plain dumps, so plain transcripts are unchanged);
  - 704 tests; ruff, format and mypy green (2026-12-11); mid-way and final reviews PASS;
  - 11 of 13 acceptance criteria ticked on 2026-12-11; the smoke comparison on 2026-12-15 (below).
  - The first agent smoke run (2026-12-11) stopped after 2 of 6 cases: the plan call timed out
    (the 4B model thought for over 15 minutes). Probes found the cause (DEVELOPMENT-LOG 5.10).
    **Amendment B** (approved 2026-12-13, built, review PASS): the plan prompt names its fields
    with one example, `in_scope` last and an unsupported city kept in scope, thinking off on the
    Ollama plan call (Bedrock ignores the flag). 716 tests; plans probed correct on `tu-cities`,
    `num-jan-2024-ou` and `gr-paris` in about 40-70 s.
  - An architecture overview page (context and sequence diagrams, every API call, design
    rationale) was published as a private claude.ai artifact on 2026-12-13.
  - **Smoke comparison done** (`evals/reports/2026-12-15-agent-smoke/`): agent 6/6 in both
    runs, plain 2/6; the two agent runs were identical word for word, so in effect one sample
    (DEVELOPMENT-LOG 5.11). All 13 acceptance criteria and amendment B's 7 ticked; the merge
    gate with the PR, whose description justifies `langgraph`.
- **Spec 005 — retrieval** (merged, PR #10, 2026-12-16):
  - `search_docs`, a fifth tool served only with `--docs-index` / `WEATHER_PRICER_DOCS_INDEX`:
    passages of the pricer's README, architecture, decisions and specs (and `methods.md`)
    verbatim with source and heading; LlamaIndex 0.14 with `nomic-embed-text` on local Ollama,
    optional `[retrieval]` extra (44 packages, justified in the PR);
  - `python -m weather_pricer_mcp.retrieval build|check`; a manifest with the pricer commit, LF
    sha256 per file, embedding model and digest; a bad index or another model stops the server
    or the run before it starts;
  - graders version 2: a retrieval grader, `search_docs` numbers traceable like
    `describe_methods` (non-currency only), prefix mention terms (`interpolat*`); `evals run
    --docs-index` for plain and agent; 8 `docs` cases in `evals/docs-cases.jsonl`;
  - `ollama_url` moved to `weather_pricer_mcp.ollama_url`;
  - retriever alone 7/8 in the top 4; smoke comparison (`evals/reports/2026-12-16-docs-smoke/`)
    plain qwen3.5:4b 0/8 without, 6/8 with (mentions failures 8 and 1), one run each: a
    direction (DEVELOPMENT-LOG 6.8, 6.9);
  - 918 tests; ruff, format and mypy green; mid-way and final reviews PASS, SHOULDs taken; all
    12 acceptance criteria ticked.

- **Spec 006 — spec 004 cleanups** (merged, PR #12, 2026-12-17):
  the pricer check moved to `weather_pricer_mcp.pricer_check` and the Ollama run defaults to
  `evals.ollama` (both re-exported), so the agent command no longer imports the evals CLI; the
  guard's months difference adds "first_month and last_month must be YYYY-MM" when a month is
  not `YYYY-MM`; test helpers moved to `ollama_support` with a layout test against cross-test
  imports; a self-comparison assert dropped. 948 tests; review PASS, its SHOULD taken.

- **Spec 007 — date spans in traceability** (merged, PR #14, 2026-12-18):
  grader version 3 traces "34 years" and the like when the number is the span between two dates
  of one tool call (result or arguments, inclusive or exclusive); the question and prose tools
  give no dates; other arithmetic stays strict (DEVELOPMENT-LOG 8). 1,004 tests; review PASS,
  its SHOULD on whole-word units taken; all 8 acceptance criteria ticked.

- **Spec 008 — runner robustness** (merged, PR #16, 2026-12-19):
  `block_arguments` in the runner parses tool arguments sent as a JSON string and turns any
  other non-object into an error result instead of a crash; the agent guard uses it, sending
  invalid arguments to the tool as a format error; `OLLAMA_HOST=":port"` means `127.0.0.1`
  (DEVELOPMENT-LOG 9). 1,061 tests; review PASS, its NIT on deeply nested JSON taken; all 7
  acceptance criteria ticked.

- **Spec 009 — observability** (branch `feat/009-observability`, 2026-12-20, not merged yet):
  OpenTelemetry spans and metrics behind `OTEL_EXPORTER_OTLP_ENDPOINT` (server, evals, agent,
  retrieval), no content in telemetry, the `[observability]` extra, and a pinned otel-lgtm
  compose file with a provisioned dashboard (DEVELOPMENT-LOG 10). 1,118 tests; review PASS, its
  NITs on the export timeout and notes taken. Criteria 1–8 ticked; AC9 (the owner's smoke run
  with Docker, screenshots in `docs/observability/`) is open.

## Next (free-first order, DEVELOPMENT-LOG 3.12)
1. If the agent is ever served, move the tool loop out of `evals/` (production code should not
   depend on the test harness); `pricer_check` would then also need its own error type instead
   of `EvalConfigError`.
2. Spec 005 follow-ups: `repo_commit` does not flag a dirty pricer checkout;
   `open_docs_index` checks the model name, not its digest; `doc-season-label` is a retriever
   miss with the raw question (not tuned: the cases are the test set); the retrieval CLI imports
   `evals.cases` for `check`; run the judge on the `docs` cases in the paid phase (the smoke run
   showed answers that misread a right passage, which only the judge would catch); note in the
   next 42-case report that graders versions 1 and 2 give the same verdicts there, and which
   verdicts version 3 (date spans) changes. Dify deferred.
3. Observability smoke run (owner, Docker on D:): start `observability/docker-compose.yml`, run
   the 6-case set plain and agent with the endpoint set, check every panel shows data (if not,
   the Prometheus name translation differs: DEVELOPMENT-LOG 10.6), save screenshots and a short
   README in `docs/observability/2026-12-xx-smoke/`, then tick spec 009 AC9.
4. Cloud as code (Dockerfile, Terraform for ECS and Bedrock), validated and planned only.
5. Paid phase: AWS and Bedrock access, prices in `evals/prices.toml`, `calibrate`, smoke run,
   baselines for the plain model and the agent, a short deployment, then destroy.
6. Spec 001 AC10 (manual check, transcript to `docs/transcripts/`).
7. Pricer repo follow-up: the σ_U "±£60-70" figure in its README, PROGRESS and DEVELOPMENT-LOG
   should read "roughly £450 to £680" for the Nov-Mar 2024 call, strike 1,800.
8. Since the repo is now public: check whether the pricer repo linked from the README should be
   public too (owner's call).

## Open questions
- None.
