# 009 — Observability: OpenTelemetry traces and metrics, local Grafana

_Status: approved by the owner (2026-12-19); open questions answered as proposed. Plan approved
2026-12-20 (`009-plan.md`): `passed` on an `eval.grade` span, MCP convention metric names, a
guard counter, and the `tools/call` span comes from the mcp SDK's built-in middleware. Scope: PROGRESS Next 3, README roadmap step 5. Owner
decision (2026-12-19): the owner installs Docker with its data on D: (C: is full), and Grafana
runs locally in one container._

## Why
Today a run's latency, tokens and cost appear only in its finished `summary.md`. Nothing shows
where a slow case spent its time: the model, the MCP tool, or the pricer. Nothing shows how the
plain model and the agent differ turn by turn. Standard OpenTelemetry traces and metrics, viewed
in Grafana, answer that. They are also what an AI-engineering reader expects to see.

## Scope
In:
- **Instrumentation** with the OpenTelemetry API. Span and attribute names follow the
  OpenTelemetry GenAI and MCP semantic conventions where they exist; the rest use an `eval.` or
  `agent.` prefix.
  - **MCP server**: one span per tool call (`tools/call {tool}`), with `mcp.method.name`,
    `gen_ai.tool.name`, and `error.type` when the tool fails. This covers the stdio and HTTP
    server as well as in-process runs. The span is written by the mcp SDK's built-in
    `OpenTelemetryMiddleware` (mcp 2.3.0); we write no second one.
  - **Pricer client**: one span per HTTP request (`{METHOD} {path}`), with
    `http.request.method`, `url.path`, `http.response.status_code` and `error.type`
    (unavailable, 4xx, 5xx).
  - **Eval runner**:
    - `eval.run`: model, system (plain or agent), case count, judge on or off;
    - `eval.case`: case id, category, repeat, outcome;
    - `eval.grade` per graded result, after grading, linked to its `eval.case`: case id,
      repeat, passed (pass/fail is known only after the case spans have ended);
    - `chat {model}` per model turn: `gen_ai.request.model`, `gen_ai.provider.name` (ollama
      or aws.bedrock), `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`;
    - `execute_tool {name}` per tool call.
  - **Agent**: spans for the plan and guard nodes, with `agent.guard_rejected` and the
    plan's `in_scope`.
  - **Metrics**:
    - token usage (`gen_ai.client.token.usage`), split into input and output;
    - model and tool durations (`gen_ai.client.operation.duration`,
      `mcp.server.operation.duration`);
    - case results (`eval.case.count` by outcome and passed);
    - guard rejections (`agent.guard.rejections`);
    - `eval.cost_estimate_usd` per run, recorded only when the price table has the model,
      which means Bedrock.
- **No content in telemetry.** Prompts, answers, tool arguments, tool results and document
  passages are never recorded: only ids, names, counts, durations and status. Pricer numbers
  stay in the git-ignored transcripts.
- **Off by default.**
  - The servers and CLIs (`python -m weather_pricer_mcp`, `evals run`, `agent`, `retrieval`)
    export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (the standard variable).
  - `OTEL_SERVICE_NAME` defaults to `weather-pricer-mcp`.
  - Without the variable the API is a no-op, and behaviour and output are unchanged.
  - With the variable but without the SDK installed, start-up stops with a clear message
    naming the `[observability]` extra.
- **Dependencies.**
  - `opentelemetry-api` becomes a core dependency. It is small, pure Python and a no-op
    without an SDK, so the code needs no `try: import`.
  - A new `[observability]` extra holds `opentelemetry-sdk` and
    `opentelemetry-exporter-otlp-proto-http`.
  - CI and the AGENTS.md install line add the extra; `uv.lock` is updated.
- **Local Grafana.**
  - `observability/docker-compose.yml` runs `grafana/otel-lgtm`, with the image pinned by
    version. It holds an OTLP endpoint, Tempo, Prometheus and Grafana, on ports 4318 (OTLP
    over HTTP) and 3000 (Grafana).
  - A provisioned dashboard, `observability/grafana/dashboards/eval-runs.json`, shows:
    - latency per tool and per model turn (p50 and p95);
    - tokens per case;
    - pass rate by system;
    - guard rejections;
    - cost per run (Bedrock only);
    - and links from each panel to the traces.
  - The README gets an "Observability" section: start the container, set the variable, run
    an eval, open Grafana.
- **Smoke run (owner, with Docker).**
  - Two runs of the 6-case set with the local model, one plain and one agent, are viewed in
    Grafana.
  - Screenshots of the dashboard and of one agent trace go in
    `docs/observability/2026-12-xx-smoke/`, with a short README. Screenshots only: they show no
    pricer data beyond what a `summary.md` already shows.

Out:
- Logs to Loki (the CLIs print to the terminal; a log pipeline adds little here).
- Recording prompts or completions, even as an option.
- Cloud observability (CloudWatch, X-Ray, Grafana Cloud). That belongs to the cloud-as-code
  and paid steps.
- LangSmith (LangGraph's own tracing stays off unless its variables are set, as today).
- Auto-instrumentation packages (httpx, the MCP SDK). A few hand-written spans keep the names
  and the "no content" rule under our control.
- Alerting.

## Inputs & outputs
Run with Grafana:
```bash
docker compose -f observability/docker-compose.yml up -d        # Grafana on :3000
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge \
  --system agent --only <the 6 smoke cases>
```
Example trace (agent, one case):
```
eval.run (system=agent, model=qwen3.5:4b)
└─ eval.case (id=tu-cities, outcome=answered, passed=true)
   ├─ agent.plan  └─ chat qwen3.5:4b (input_tokens=546, output_tokens=101)
   ├─ chat qwen3.5:4b
   ├─ agent.guard (rejected=false)
   │  └─ execute_tool list_cities
   │     └─ tools/call list_cities
   │        └─ GET /cities (status 200)
   └─ chat qwen3.5:4b
```

## Acceptance criteria
- [x] Off by default: with `OTEL_EXPORTER_OTLP_ENDPOINT` unset, an existing eval run (fake
  pricer, scripted model) produces the same transcripts and `summary.md` as before (golden
  files unchanged), and no exporter is created.
- [x] Given an in-memory span exporter, when a plain case runs with one `list_cities` call,
  then the spans are `eval.case` > `chat {model}`, `execute_tool list_cities` >
  `tools/call list_cities` > `GET /cities`, nested in that order, with the token attributes on
  the chat span.
- [x] Agent: given a plan and a call the guard rejects, the `agent.guard` span has
  `agent.guard_rejected=true`, and no `tools/call` span follows it.
- [x] Errors: a pricer 422 sets the HTTP span's `http.response.status_code=422` and
  `error.type`; a tool error sets `error.type` on the `tools/call` span; an unreachable pricer
  sets `error.type` on the HTTP span.
- [x] No content: across all spans of a run whose answer, arguments and results contain known
  strings (a city name, a price, an answer sentence), no attribute value contains them, except
  the case id, the tool name and the model name.
- [x] Metrics: an in-memory metric reader sees token usage by direction, tool and model
  durations, the case count by outcome and passed, and the guard rejections. `eval.cost_estimate_usd` is recorded for a Bedrock
  run with a price-table entry, and not recorded for an Ollama run.
- [x] Endpoint set without the SDK: start-up exits with code 2 and a message naming
  `pip install -e ".[observability]"`, with no traceback.
- [x] The compose file pins the image version and exposes 3000 and 4318. The dashboard JSON
  parses, and every metric name its panels query is one the code emits (a unit test reads both).
- [ ] Owner smoke run (open; the docs, AGENTS.md, CI and `uv.lock` parts are done): both runs show up in Grafana, and screenshots plus a README are in
  `docs/observability/`. README, CHANGELOG, DEVELOPMENT-LOG section 10, AGENTS.md install line,
  CI extras and `uv.lock` are updated.

## Open questions
Answered by the owner (2026-12-19): 1 core, 2 both, 3 the 6-case set.

1. Should `opentelemetry-api` be core or optional? Proposed: core. It is a no-op without the
   SDK, and making it optional would put a `try: import` guard in every instrumented module.
2. Traces and metrics, or traces only, deriving metrics in Tempo? Proposed: both. Explicit
   metrics keep the dashboard independent of Tempo's metrics generator, and cost and pass rate
   are not span timings anyway.
3. Should the smoke run use the 6-case smoke set (about 1–2 hours per system on this laptop) or
   a smaller 3-case subset? Proposed: the 6-case set, so the screenshots match the existing
   comparison in `evals/reports/2026-12-15-agent-smoke/`.
