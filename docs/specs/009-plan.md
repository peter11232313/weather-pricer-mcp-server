# 009 plan — Observability

_Planner output, approved by the owner 2026-12-20 with both recommended answers:_
_Q1 `passed` goes on an `eval.grade` span linked to its `eval.case`; Q2 `mcp.server.operation.duration`_
_plus an `agent.guard.rejections` counter. The OTel test fixtures go in the shared `tests/conftest.py` (approved)._


**Q1. Where does `passed` go?** The spec puts `passed` on the `eval.case` span. `passed` is only known in `grade_and_judge`, which runs after `run_all` has ended every case span. Recommended: `eval.case` keeps `outcome`. After grading, write a short `eval.grade` span per result (child of `eval.run`, with a link to its `eval.case` span) carrying `eval.case.id`, `eval.case.repeat` and `eval.case.passed`. Record `eval.case.count` at the same point. The alternative is to keep each case span open and end it after grading with an explicit end time. That adds state and loses the case spans if the run crashes.

**Q2. Metric names.** The spec says `mcp.tool.duration`. The MCP semantic conventions name this `mcp.server.operation.duration` (seconds). Recommended: use the convention name. Also add an `agent.guard.rejections` counter: the dashboard's "guard rejections" panel needs a metric, and querying Tempo for it is less sure to work. I'm not certain the MCP convention name is current; I'll check it when building.

**Main finding: mcp 2.3.0 already instruments MCP.** I checked the installed package (`mcp/server/_otel.py`, `mcp/shared/_otel.py`, `server/lowlevel/server.py:451`). Every server has an `OpenTelemetryMiddleware`, on by default. For each request it writes a `tools/call {tool}` server span with `mcp.method.name`, `gen_ai.tool.name` and `gen_ai.operation.name`. When a tool fails, `error.type="tool_error"`, with no status message. Our `ToolError` reaches it as `CallToolResult(is_error=True)`.
- So we write no `tools/call` span ourselves; a second one would duplicate it.
- Over stdio or HTTP, the client puts the trace context (`traceparent`) in the request's `_meta` and the server reads it back. Remote clients also add an `MCP send …` span.
- **Nesting in-process (AC2):** `Client(server)` defaults to mode "auto", which uses `DirectDispatcher`. That dispatcher calls the server's handler directly in the caller's task, so the async context is the caller's. The SDK span therefore nests under `execute_tool` with no link or `_meta` needed. Our `GET /cities` span nests under it the same way. The AC2 test proves both.
- `opentelemetry-api` 1.46.1 is already in `uv.lock`, pulled in by `mcp`.

**Code layout** (new `src/weather_pricer_mcp/telemetry.py`):
- One place for every name: span names, attribute keys, and metric names with their units.
- Tracer and meter from the API at import time. They are proxies that pick up a provider set later.
- `run_labels(system, provider, model, run_id)`: a context manager over a contextvar, so `model_turn` and `run_all` know the run without new parameters.
- `TelemetryConfigError(PricerMcpError)`.
- `build_providers(env)`: pure, so it can be tested. It sets `service.name` from `OTEL_SERVICE_NAME`, else `weather-pricer-mcp`. It builds a `TracerProvider` with `BatchSpanProcessor` and an OTLP HTTP exporter to `{endpoint}/v1/traces`, and a `MeterProvider` with `PeriodicExportingMetricReader` to `{endpoint}/v1/metrics`.
- `configure_telemetry(env) -> Handle | None`: returns None without importing the SDK when the endpoint is unset or blank. If the SDK is missing, it raises `TelemetryConfigError` whose message names `pip install -e ".[observability]"`. `Handle.shutdown()` flushes, then shuts down both providers.

**Spans** (all set `record_exception=False`; status ERROR never carries a message):
- `eval.run`, in `evals/__main__._run`, after `_prepare_out`. Attributes: `gen_ai.request.model`, `gen_ai.provider.name` (`ollama` or `aws.bedrock`), `eval.system`, `eval.run.case_count`, `eval.run.repeats`, `eval.run.judged`, `eval.run.id` (the out directory's name).
- `eval.case`, in `run_all` around `case_runner`, so one place covers plain and agent. Attributes: `eval.case.id`, `eval.case.category`, `eval.case.repeat`, `eval.case.outcome`; `error.type=model_error` when the model failed.
- `chat {model}`, kind CLIENT, in `model_turn`. Attributes: `gen_ai.operation.name=chat`, `gen_ai.request.model`, `gen_ai.provider.name`, `gen_ai.response.finish_reasons`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`; `error.type` is the exception's class name.
- `execute_tool {name}`, in runner `call_tool`. Attributes: `gen_ai.operation.name=execute_tool`, `gen_ai.tool.name` (cut to 64 characters), `gen_ai.tool.call.id`; `error.type` is `invalid_arguments` or `tool_error`.
- `agent.plan`. Attributes: `agent.plan.in_scope`; `error.type` is `model_error`, `plan_invalid` or `stop_reason`.
- `agent.guard`, one per checked call, with `execute_tool` inside it. Attributes: `gen_ai.tool.name`, `agent.guard_rejected`, `agent.guard.differences` (a count).
- `{METHOD} {path}`, kind CLIENT, in `HttpPricerClient._call`. Attributes: `http.request.method`, `url.path`, `server.address`, `server.port`, `http.response.status_code`.
  - `error.type` follows the HTTP conventions: the status code as text (`"422"`) for an error response; the httpx exception class (`ConnectError`, `ReadTimeout`) when the pricer cannot be reached; `PricerResponseInvalid` for a bad body. The spec says "unavailable, 4xx, 5xx"; this is the convention form of the same thing.
- The judge's model calls get no spans (out of scope).

**Metrics** (Prometheus names in brackets: dots become underscores, `s` adds `_seconds`, `{…}` units add nothing, counters add `_total`):
- `gen_ai.client.token.usage`, unit `{token}`, histogram, split by `gen_ai.token.type` (input or output) [`gen_ai_client_token_usage_bucket`, `_sum`, `_count`].
- `gen_ai.client.operation.duration`, unit `s` [`gen_ai_client_operation_duration_seconds_*`]. Bucket boundaries are set explicitly up to 1800 s, because local model turns take minutes.
- `mcp.server.operation.duration`, unit `s`, recorded in `_StrictMCPServer.call_tool` with try/finally so stdio, HTTP and in-process all count. Attributes: `gen_ai.tool.name`, `error.type`.
- `eval.case.count`, unit `{case}`, counter, with outcome, passed, category and system [`eval_case_count_total`].
- `agent.guard.rejections`, unit `{call}` [`agent_guard_rejections_total`].
- `eval.cost_estimate_usd`, unit `{USD}`, a gauge recorded only when `summary.cost_estimate_usd` is not None and the run is not local [`eval_cost_estimate_usd`].
- All eval metrics carry `eval.system`, `gen_ai.request.model` and `eval.run.id`.

**Where telemetry starts and stops** (start-up failure: print `error: …`, return 2; every path calls `shutdown()` in `finally`, Ctrl-C included):
- server `__main__.main`: after `Settings`.
- `evals/__main__.main`: after the `--repeats` check, before any preflight.
- `agent/__main__.main`: after the `[agent]` import check.
- `retrieval/__main__.main`: start and stop only, no spans.

**Test fixtures**, added to `tests/conftest.py`. This changes an existing shared test file; approved by the owner.
- A session fixture skips when the SDK is missing. It sets the global tracer and meter providers once and checks they took. Traces go to a `SimpleSpanProcessor(InMemorySpanExporter)`. Metrics go to an `InMemoryMetricReader` set to DELTA temporality for every instrument kind.
- Per-test fixtures `otel_spans` and `otel_metrics` clear the exporter and drain the reader first. With DELTA, each test sees only its own data points, even though the global provider can be set only once.
- An autouse fixture removes `OTEL_EXPORTER_OTLP_ENDPOINT` from the environment, so a developer's shell can never make tests export, including the subprocess tests.
- `configure_telemetry` is only ever called for real in subprocess tests.

**Tests for test-writer** (written first, must fail). The spans that test 3 must chain are drawn after this list.
1. AC1: in a subprocess, an Ollama eval run with no endpoint exits 0, never imports `opentelemetry.sdk`, and the tracer provider is still the proxy.
2. AC1: with the in-memory provider active, the `test_eval_no_judge` golden scenario still produces identical transcripts and `summary.md`. The golden files are not changed.
3. AC2: a plain case on `HttpPricerClient` with a `MockTransport` and the scripted model. Checks the nesting through parent span ids, and the token attributes on the `chat` span.
4. AC3: a plan, then a call the guard rejects. Its `agent.guard` span has `agent.guard_rejected=True` and no `execute_tool` or `tools/call` child. An accepted call gets False with an `execute_tool` child. `agent.plan` has `agent.plan.in_scope`.
5. AC4: a pricer 422 gives `http.response.status_code=422` and `error.type="422"`. ConnectError and timeout (one parametrized test) give `error.type` with no status code. A tool error, including an unknown argument, gives `error.type` on the `tools/call` span.
6. AC5: plain and agent runs, with the 422, invalid-argument and guard-rejection paths. Known values: a city name, a price taken from the fixture, an answer sentence, the question, and a word from the pricer's 422 message.
   - Scanned: every span's name, attribute values (sequences included), events, link attributes and status message, plus all metric data-point attributes. The SDK's own spans are included.
   - None may contain a known value. Allowed: the case id, tool name and model name.
7. AC6: token usage by input and output; chat and tool durations; `eval.case.count` by outcome and passed; the guard counter.
8. AC6: the cost gauge is recorded for a Bedrock summary with a price-table entry, and not for an Ollama run.
9. AC7: parametrized over the 4 entry points, in subprocesses with the endpoint set and `sys.modules["opentelemetry.sdk"]=None`. Exit code 2, stderr names `pip install -e ".[observability]"`, no "Traceback". Unit tests of `build_providers`: the default and overridden service name, and the `/v1/traces` and `/v1/metrics` paths.
10. AC8: the compose file's image tag is a version, not `latest`. It maps 3000 and 4318. Checked by regex: there is no YAML dependency.
11. AC8: the dashboard JSON parses. Every Prometheus name in its panel queries (`gen_ai_`, `mcp_`, `eval_`, `agent_` prefixes) is in the names translated from the `telemetry.py` constants. Every panel has a link to traces.
12. The `eval.run` and `eval.grade` attributes, and `run_labels` getting into the chat spans.

AC2 nesting (test 3):
```
eval.case
├─ chat {model}
└─ execute_tool list_cities
   └─ tools/call list_cities
      └─ GET /cities
```

**Implementation steps** (one commit each):
1. `pyproject.toml`:
   - core dependency `opentelemetry-api>=1.46,<2`;
   - new `[observability]` extra: `opentelemetry-sdk>=1.46,<2` and `opentelemetry-exporter-otlp-proto-http>=1.46,<2` (1.46.1 matches the API already locked);
   - `uv lock`; `--extra observability` in the CI sync line and the AGENTS.md install line.
2. `telemetry.py` and the conftest fixtures. Turns test 9's unit tests green.
3. Start and stop telemetry in the 4 entry points. Turns 1 and 9 green.
4. The HTTP span in `HttpPricerClient._call`. Turns 5 (HTTP) green.
5. The tool-duration metric in `_StrictMCPServer.call_tool`. Turns 5 (tool) green.
6. Runner spans and metrics in `model_turn`, `call_tool` and `run_all`. Turns 3 and part of 7 green.
7. Agent `agent.plan` and `agent.guard` spans and the guard counter. Turns 4 green.
8. `eval.run`, `run_labels` and `eval.grade` in `_run`, then case counts and cost after `summarise`. Turns 7, 8 and 12 green.
9. Check 6 and 2 are green; fix any leak found.
10. `observability/`:
    - `docker-compose.yml`;
    - `grafana/provisioning/dashboards/eval-runs.yaml`, the provider file;
    - `grafana/dashboards/eval-runs.json`, mounted read-only.
    Turns 10 and 11 green.
11. Docs.

Public `telemetry.py` functions get docstrings.

**Docs:**
- README "Observability" section: start the container, set the variable (bash and PowerShell), run an eval, open :3000.
- CHANGELOG.
- DEVELOPMENT-LOG section 10: the SDK's built-in middleware and in-process nesting, the Prometheus name translation, the Q1 and Q2 answers.
- Tick the spec's criteria; update PROGRESS. The smoke run and screenshots in `docs/observability/` are yours.

**Reviewers:** code-reviewer.

**Risks:**
- **New packages.** The SDK and exporter bring in `opentelemetry-proto`, `protobuf`, `googleapis-common-protos`, `requests` and `opentelemetry-semantic-conventions`; the PR must say why. We don't import the semconv package's names, which may still change. mypy may need an override if a package has no type information.
- **SDK spans are outside our control.** A future mcp 2.x may rename or remove the middleware (it is marked provisional). Tests 3, 5 and 6 would catch it. The no-content test also covers its status messages.
- **Short runs may lose counter data.** Each run is a process that starts its counters at 0. Prometheus `increase()` misses the first sample, so a short run can show nothing. Panels should use `last_over_time` grouped by `eval_run_id`; the smoke run confirms. `OTEL_METRIC_EXPORT_INTERVAL` is honoured.
- **Name translation may differ.** The Prometheus inside otel-lgtm may translate names differently from what I assumed (unit suffixes, `_total`). The translation table lives in test 11; the smoke run confirms.
- **Image tag.** The `grafana/otel-lgtm` tag must be checked on Docker Hub when building. Pin the newest release tag, plus its digest. I don't know the current version; 0.11.x was current in 2025.
- **Unconfirmed container paths.** The datasource uids (`prometheus`, `tempo`) and the dashboard provisioning path inside the container must be checked against that tag.
- **Slow exit.** Shutdown can hang up to the exporter timeout (about 10 s) when Grafana is down. Export errors are only logged; a run never fails because of them.
- **Windows.** `localhost` may resolve to `::1`; if export fails, the README suggests `127.0.0.1`.
- **LangGraph context.** It should carry the trace context into the agent's nodes; test 4 is the guard.
- **Performance.** Without the SDK, spans are no-ops costing microseconds next to model turns of seconds. With it, the export runs in a background thread.
- **Golden files** should not change; test 2 enforces that.

**Out of scope:** judge spans, `traceparent` headers to the Java pricer, logs/Loki, HTTP client metrics, exemplars (welcome if otel-lgtm shows them unasked), alerting, cloud backends.

Key files:
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\docs\specs\009-observability.md
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\src\weather_pricer_mcp\server.py
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\src\weather_pricer_mcp\client.py
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\src\weather_pricer_mcp\evals\runner.py
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\src\weather_pricer_mcp\evals\__main__.py
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\src\weather_pricer_mcp\agent\graph.py
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\tests\conftest.py
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\.venv\Lib\site-packages\mcp\server\_otel.py
- C:\Users\T480S\weather_der\weather-pricer-mcp-server\.venv\Lib\site-packages\mcp\shared\direct_dispatcher.py