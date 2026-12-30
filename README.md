# weather-pricer-mcp-server

An MCP (Model Context Protocol) server that lets AI agents use a production weather-derivatives
pricer as tools: list the cities it can price, price an HDD contract with five methods, and run a
walk-forward backtest, with every number coming from the pricer, never from the model.

> Status: step 1 done, [spec 001](docs/specs/001-mcp-server.md). Built spec-first with tests
> written before the code (see [AGENTS.md](AGENTS.md)).

## How it fits together

```
MCP client (Claude Desktop, Claude Code, an agent)
        │  MCP: stdio or streamable HTTP
        ▼
weather-pricer-mcp-server  (this repo, Python)
        │  HTTP/JSON: GET /cities, POST /price, POST /backtest
        ▼
weather-derivatives-pricer (Java 21, Spring Boot, hexagonal)
        │
        ▼
ERA5 daily temperatures at the settlement station
```

## Tools

| Tool | Calls | What it returns |
| --- | --- | --- |
| `list_cities` | `GET /cities` | Configured cities with currency and data range (or why they have none). Call first. |
| `price_contract` | `POST /price` | Expected payoff in GBP from burn and normal; detrended burn and normal with a `target_season_year`; the OU daily simulation with an `ou_seed`. Diagnostics included. |
| `run_backtest` | `POST /backtest` | Walk-forward scores per method: bias, RMSE, 90% coverage, CRPS, paired CRPS difference against DETRENDED_NORMAL. Per-target detail only with `include_targets`. |
| `describe_methods` | (none) | How the five methods work and how to read the diagnostics and backtest measures. |
| `search_docs` | (none; only with `--docs-index`) | Passages from the pricer's design documents, verbatim, with source and heading, best match first (spec 005). |

Design rules: every number is the pricer's own value, passed through unchanged (a test checks
each one bit for bit); the schemas mirror the pricer's JSON and reject unknown fields, so API drift
fails loudly; pricer errors reach the model with their status and message
(`400 invalid_request: missing required field: city`); unknown or misspelt tool arguments are
rejected by name.

Example (live pricer, London, January call, strike 400 °C·day, tick £20, seasons 1991–2023,
target 2024, OU seed 42): burn £460.55, normal £464.90, detrended burn £463.76, detrended normal
£468.59, OU £346.61 ± 1.58 (variance ratio 1.123, yearly effect 0).

## Quick start

1. Run the pricer (repository `weather-derivatives-pricer`, from its root):
   `java -jar pricer/build/libs/pricer-0.1.0-SNAPSHOT.jar` (listens on `127.0.0.1:8080`). Use the
   jar rather than `./gradlew bootRun`: long backtests run about twice as fast, which matters
   because MCP clients time tool calls out.
2. Install this server: `python -m venv .venv`, activate it, `pip install -e .`
3. Add it to a client: copy [`examples/claude_desktop_config.json`](examples/claude_desktop_config.json)
   (Claude Desktop) or [`examples/claude_code_mcp.json`](examples/claude_code_mcp.json) (Claude
   Code, as `.mcp.json`) and set the path to `.venv/Scripts/weather-pricer-mcp.exe`
   (`.venv/bin/weather-pricer-mcp` on Linux and macOS). `PRICER_URL` defaults to
   `http://127.0.0.1:8080`.
4. Or serve over streamable HTTP: `weather-pricer-mcp --transport http --port 8765` (localhost only).

## Tests

- `pytest -q`: unit and eval-harness tests, no network, no AWS; the pricer is a fake built from
  real recorded responses (`tests/fixtures/`, re-recorded with `scripts/record_fixtures.py`).
- `PRICER_URL=http://127.0.0.1:8080 pytest -q -m integration`: against a running pricer.

## Evaluation (specs 002 and 003)
A fixed set of 42 questions (`evals/cases.jsonl`, 7 in each of six categories: tool use, numeric
fidelity, explanation, caveats, backtest reading, guardrails) is put to Claude on Amazon Bedrock,
which answers by calling this server's tools against the real pricer. Each answer is graded:

| Grader | Passes when |
| --- | --- |
| Trajectory | the expected tools were called with the right arguments, and no forbidden tool was |
| Traceability | every number in the answer appears in a tool result (rounding allowed; £ amounts must keep their sign), or is exempt (numbers from the question or tool arguments, years, small counts such as "5 targets", labels, and from grader version 3 date spans such as "34 years" between two dates of one tool call) |
| Mentions | required terms (with synonyms) are present and known-wrong claims are absent |
| Refusal | for out-of-scope or failing requests: no invented amount, and a clear decline |
| Judge | a different model (Claude Opus 5.5) scores the answer 4 or 5 out of 5 against the case rubric and `describe_methods` |

A case passes when every check passes and the outcome is a finished answer. The model under test
is Claude Sonnet 5.5 at effort `medium`; the judge runs at `high`. These models take no sampling
parameters, so runs vary: `--repeats 3` gives each case's pass count out of 3 and the spread.

Run it (needs the `[evals]` extra, AWS credentials with Bedrock access to both models, and the
pricer running):
```bash
pip install -e ".[dev,evals]"
export AWS_PROFILE=<profile> AWS_REGION=<region> PRICER_URL=http://127.0.0.1:8080
python -m weather_pricer_mcp.evals run --only tu-cities gr-paris --repeats 1   # smoke test
python -m weather_pricer_mcp.evals run --repeats 3 --pricer-version <pricer git SHA>  # baseline
```
Before any model call the run checks the AWS region and credentials, that the pricer answers,
and that the output folder is new. Each run is saved to `raw-transcripts.jsonl` as it finishes,
so a crash keeps the paid work. Results go to `evals/results/<time>-<model>/` (git-ignored):
`transcripts.jsonl` and `summary.md` (pass rates per category and case, failures by grader,
tokens, latency p50/p95, a cost estimate from `evals/prices.toml`). Chosen baselines are
committed under `evals/reports/`. CI never calls a model.

**Judge calibration.** `evals/calibration.jsonl` holds 10 fixed answers to cases (good, flawed
and wrong on purpose), each with the owner's 1-5 score (`human_score`, `null` until scored). Score
them by hand (before reading the intended labels in DEVELOPMENT-LOG 3.13 and
`docs/specs/002-plan.md`, so they do not anchor you), then:
```bash
python -m weather_pricer_mcp.evals calibrate        # no pricer needed; about US$0.50
```
The judge scores the same answers, and `calibration.md` reports agreement (within ±1 and exact)
and lists every disagreement. A judge more than one point off on more than 20% of the answers is
**not trusted** until its prompt is fixed. The command refuses to call any model while an answer
is unscored.

Known limits of the deterministic checks (the judge does not check numbers either):
- A number is traced to *some* tool value, not to the right field: quoting the burn standard
  error as the OU one passes if the values agree.
- Derived arithmetic fails visibly: "21 of 24 = 87.5%" is untraceable unless the pricer
  returned 0.875. The one exception (grader version 3, spec 007) is a whole number of years,
  months or days that is the span, inclusive or exclusive, between two dates of one tool call's
  result or of its arguments: "34 years" for 1991-01-01 to 2024-12-31. The question's dates and
  the prose tools (`describe_methods`, `search_docs`) give none.
- Mention checks match words, not meaning; negative-sign cues are a short word list.

Baseline: _not yet run_ (deferred to the paid phase; a full baseline is estimated at about US$10).

### Local runs with Ollama (spec 003, free)
The same cases can run against a local model served by [Ollama](https://ollama.com), at no cost
and without the `[evals]` extra or AWS:
```bash
ollama pull qwen3.5:4b                       # any model that lists "tools" in `ollama show`
export PRICER_URL=http://127.0.0.1:8080
python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge \
    --only tu-cities num-jan-2024-ou ex-ou-lower cv-variance-ratio bt-which-best gr-paris
```
- **No judge** (`--no-judge`, required for local runs): a case passes when the model answered and
  every deterministic grader passed. The report calls this the *deterministic-only pass rate*. It
  is not comparable with a judged run's rate.
- **Near-repeatable, not identical:** requests send `temperature: 0` and `--seed` (default 42),
  with `--num-ctx` (default 32768; Ollama's default context is too short for the tool results).
  Two runs with the same seed, machine, Ollama version and model digest still differed in 3 of 6
  answers (2 took different tool paths), though every pass/fail verdict matched. Compare runs by
  their verdicts, and run more than once before reading anything into a difference.
- **Before any case runs**, the preflight checks that Ollama answers (`--ollama-url`, else
  `OLLAMA_HOST`, else `http://localhost:11434`), that the model is pulled, and that it supports
  tools. Then it checks the pricer.
- **The report** names the provider, Ollama version, model digest and options, and says
  "cost: none (local)".
- **Slow on a CPU:** on a 4-core 2017 laptop CPU with no GPU, a two-turn case took 2.5 to 16
  minutes in the smoke run, and a seven-turn case 37 minutes; raise `--request-timeout` (default
  1800 s) if turns time out.

A local result is a **smoke result, never a baseline**: a 4B model on a laptop says the loop works
end to end, not how well Claude uses the tools. Smoke results are in `evals/reports/`.

## Agent (spec 004)
A small [LangGraph](https://langchain-ai.github.io/langgraph/) agent over the same tools, aimed at
the failure the plain loop showed in the smoke run (a several-month window priced for a January
question):
```
START → plan → act ⇄ guard → … → END          (plan → END when the plan is not valid)
```
1. **plan:** one model turn with structured output writes the contract terms the question asks
   for (city, months, strike, tick, season years; `null` where the question gives none).
2. **act:** the plain runner's tool loop, with the plan in the system prompt.
3. **guard:** plain code, no model. Before a `price_contract` or `run_backtest` call reaches the
   MCP server, it compares the arguments with the plan. On a difference the pricer is **not**
   called and the model gets an error naming each one ("months: the plan says 01..01; the call
   asks 2024-01..2024-03"), so it can correct the call. The guard never sees a case's
   expectations, and adds no numbers of its own.

Models still go through this package's Ollama and Bedrock clients (LangGraph supplies only the
graph and state), so an agent run writes the same transcripts as a plain one and the same
graders score both:
```bash
pip install -e ".[agent]"                    # langgraph; the server and plain runs never need it
python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge \
    --system agent --only tu-cities num-jan-2024-ou ...
python -m weather_pricer_mcp.agent "Price a London January call, strike 400, £20 a point"
```
The second command asks one question on the local model and prints the plan, each tool call
(`ok`, `error` or `GUARD REJECTED`) and the answer. Agent reports add a System row and the number
of guard rejections; a rejected call still counts towards the 8-call limit.

**Smoke comparison** (`evals/reports/2026-12-15-agent-smoke/`): on the same 6 cases and local
model, the plain loop passed 2/6 in both runs and the agent 6/6 in both. Three of the four plain
failures were the wrong month window, which did not recur with the plan and guard; the fourth
was a grader limit that the agent's wording happened to avoid. The two agent runs were identical word for
word, so this is in effect 6 cases once: a direction, not a measured improvement.

## Retrieval (spec 005)
"Why" and "how" questions about the pricer's design ("why is London's value taken at Heathrow
and not the nearest grid cell?") have answers in its documents, about 34,000 words, more than fits
in the local model's context. A fifth tool, `search_docs`, finds the passages with
[LlamaIndex](https://www.llamaindex.ai/) and a local embedding model:
- **Corpus:** the pricer's `README.md`, `docs/architecture.md`, `docs/decisions/*.md` and
  `docs/specs/*.md` (not the template), plus this package's `methods.md`. Not its development
  log or code.
- **Passages:** one Markdown section each, returned verbatim with its source path and heading,
  best first, no scores. The tool adds, summarises and rewrites nothing and never calls the pricer.
- **Only with an index:** without `--docs-index` the server has exactly the four tools above,
  so existing runs and reports are unchanged.
```bash
pip install -e ".[retrieval]"                # llama-index-core + the Ollama embedder (44 packages)
ollama pull nomic-embed-text                 # about 270 MB
python -m weather_pricer_mcp.retrieval build --pricer-repo ../weather-derivatives-pricer \
    --out .docs-index                        # about 4 minutes on a laptop CPU; git-ignored
python -m weather_pricer_mcp.retrieval check --index .docs-index   # retriever alone, seconds
weather-pricer-mcp --docs-index .docs-index  # or WEATHER_PRICER_DOCS_INDEX
python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge \
    --cases evals/docs-cases.jsonl --docs-index .docs-index
```
- **Manifest:** `build` writes `manifest.json` beside the index: the pricer commit, each file's
  sha256 (with LF line endings, so Windows and Linux agree), the embedding model and its digest,
  and the chunking settings. Reports name the index's pricer commit and model.
- **Start-up checks:** a missing or unreadable index, or one built with another embedding model
  (`WEATHER_PRICER_EMBED_MODEL` or `--embed-model`, default `nomic-embed-text`), stops the server
  or the run before it starts. Ollama is not contacted at start-up; if it is down, `search_docs`
  returns a tool error. A Bedrock run with `--docs-index` still needs local Ollama for the query
  embeddings.
- **Grading:** 8 `docs` cases (`evals/docs-cases.jsonl`, their own file, so the 42-case set is
  untouched) whose answers are only in the pricer's documents. A new retrieval grader passes when
  a `search_docs` call returned a passage from an expected source. Numbers in `search_docs`
  results count for traceability like `describe_methods` (non-currency only), so a £ figure from
  a document example is still untraceable. Mention terms may end in `*` to match word starts
  (`interpolat*`). Grader version 2 (version 3 adds the date-span exemption, spec 007).
- **`retrieval check`** runs each docs question through the retriever alone and reports whether
  an expected source is in the top k: on the real index 7 of 8 in the top 4
  (`evals/reports/2026-12-16-docs-smoke/`).

**Smoke comparison** (`evals/reports/2026-12-16-docs-smoke/`): the 8 `docs` cases on the local
model, plain system, once without and once with `search_docs`: 0/8 and 6/8 passed. Without the
tool the trajectory and retrieval graders fail by design, so the comparison is the mentions
grader: 8 failures without, 1 with. With the tool every call returned an expected source; the
two failures were an answer that took the wrong one of the passages it was given (no "422") and
an invented "07" the traceability grader caught. One plain run each way: a direction, not a
measured improvement.

## Observability (spec 009)
OpenTelemetry traces and metrics, viewed in a local Grafana, show where a slow case spent its
time (the model, the tool or the pricer) and how the plain model and the agent differ.
```bash
pip install -e ".[observability]"            # the OpenTelemetry SDK and OTLP/HTTP exporter
docker compose -f observability/docker-compose.yml up -d   # grafana/otel-lgtm, pinned
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318   # PowerShell: $env:OTEL_EXPORTER_OTLP_ENDPOINT="http://localhost:4318"
python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge \
    --system agent --only tu-cities
# open http://localhost:3000 → Dashboards → "weather-pricer-mcp: eval runs"
```
- **Off by default.** Without `OTEL_EXPORTER_OTLP_ENDPOINT` nothing is exported, the SDK is not
  imported, and runs, transcripts and reports are unchanged. With it set but without the
  `[observability]` extra, every command stops with exit code 2 and names the extra.
  `OTEL_SERVICE_NAME` defaults to `weather-pricer-mcp`. The server, `evals`, `agent` and
  `retrieval` commands all honour the variable.
- **Spans:** `eval.run` › `eval.case` › `chat {model}` (with token counts) and
  `execute_tool {tool}` › `tools/call {tool}` › `GET /cities` or `POST /price`; agent runs add
  `agent.plan` and one `agent.guard` per call (`agent.guard_rejected`). The `tools/call` span is
  written by the MCP SDK itself. Pass/fail is known only after grading, so it is on a short
  `eval.grade` span per result, linked to its case. Errors carry `error.type` (`422`,
  `ConnectError`, `tool_error`, `invalid_arguments`, `plan_invalid`…).
- **Metrics:** `gen_ai.client.token.usage`, `gen_ai.client.operation.duration`,
  `mcp.server.operation.duration`, `eval.case.count` (by outcome and passed),
  `agent.guard.rejections`, and `eval.cost_estimate_usd` for priced (Bedrock) runs only. All eval
  metrics carry `eval.system`, the model and `eval.run.id` (the output directory's name).
- **No content.** Prompts, answers, tool arguments and results, pricer messages and document
  passages never go into telemetry: only ids, names, counts, durations and status. Error spans
  have no status message and record no exception. Pricer numbers stay in the git-ignored
  transcripts.
- **Dashboard** (`observability/grafana/dashboards/eval-runs.json`, provisioned): model-turn and
  tool latency (p50, p95), tokens per case, pass rate by system, cases by outcome, guard
  rejections and cost per run, each linking to the traces in Tempo. Each run is its own process,
  so the panels read each series' last value over the time range rather than a rate. The
  judge's model calls get no spans, so "tokens per case" leaves out judge tokens.
- **Limits:** if the collector is down, export errors are only logged and exit waits up to about
  5 s per exporter. On Windows, if `localhost` does not reach the container, use
  `http://127.0.0.1:4318`. Both ports bind to 127.0.0.1: Grafana in this image signs you in
  anonymously as an admin. Metrics are exported every 60 s and at exit
  (`OTEL_METRIC_EXPORT_INTERVAL` in ms changes that).

## Roadmap
Free first: everything is built and tested at no cost, and the paid runs happen together at the
end.
1. **MCP server** over `/cities`, `/price`, `/backtest` (spec 001).
2. **Evaluation set** (spec 002): graded questions, a Bedrock runner and judge calibration, all
   tested offline.
3. **Local model backend** (spec 003): Ollama as a second model client and `--no-judge`, so evals
   run end to end for free.
4. **Agent and retrieval**: a LangGraph agent with a plan step and an argument guard (spec 004),
   then LlamaIndex retrieval over specs and decisions (spec 005), developed against the local
   model. A Dify version is deferred: it may not fit on the development laptop beside Ollama.
5. **Observability**: OpenTelemetry traces and Grafana dashboards (latency, tokens, cost), run
   locally (spec 009).
6. **Cloud as code**: container, Terraform for AWS (ECS and Bedrock), validated and planned only.
7. **Paid phase**: Bedrock calibration and baselines (plain model and agent), then a short
   deployment, recorded and destroyed. About US$25-40 in total.

## Development
```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows Git Bash; or .venv/bin/activate
pip install -e ".[dev,evals,agent,retrieval,observability]"
ruff check . && ruff format --check . && mypy && pytest -q
```
CI runs the same checks with `uv` on every push and pull request.

## Licence
[MIT](LICENSE).
