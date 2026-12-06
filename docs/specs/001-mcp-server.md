# 001 — MCP server over the pricer

Approved 2026-12-06 (owner OK, all recommendations; see Decision).

## Why
AI agents should be able to price HDD weather contracts and judge the pricing methods with the
real pricer, not with numbers a model makes up. An MCP server turns the pricer's API into tools
any MCP client can call (Claude Desktop, Claude Code, a LangGraph agent later): pick a valid city
and season window, price a contract with all methods, and run a walk-forward backtest.

## Scope
In (package `weather_pricer_mcp`, official MCP Python SDK 2.x, `MCPServer`):
- **Pricer client** (`client.py`): async `httpx` client for the pricer's `GET /cities`,
  `POST /price` and `POST /backtest`, behind a `PricerApi` `Protocol` so tests use a fake.
  - Base URL from `PRICER_URL` (default `http://127.0.0.1:8080`).
  - Timeouts: 10 s for `/cities`, 60 s for `/price`, 120 s for `/backtest` (London Nov–Mar takes
    about 30 s from the jar).
  - A pricer error body `{"error", "message"}` with status 400, 404, 422 or 500 raises
    `PricerError(status, error, message)`, keeping the pricer's message. A connection failure or a
    timeout raises `PricerUnavailable`, naming the URL and the endpoint.
- **Schemas** (`schemas.py`): pydantic v2 models mirroring the pricer's JSON exactly. They follow
  pricer spec 006 and its amendments C–F.
  - Request and response models use `extra="forbid"` and are frozen.
  - Field names are snake_case in Python and the pricer's camelCase on the wire (aliases).
  - Optional request fields are omitted when unset, never sent as null.
  - Response fields that the pricer sends as null (for example `ou`, `detrended`,
    `varianceRatio`) are `X | None`.
- **Tools**: each a function with a docstring written for the model (what it does, units, when to
  use it).
  - `list_cities()` → the `/cities` result. Each city carries its data range or an
    `unavailable_reason`.
  - `price_contract(...)` → the `/price` result.
    - Inputs: `city`, `contract_type` (call, put, swap), `first_month`, `last_month` (`YYYY-MM`),
      `strike_hdd_deg_c`, `tick_gbp_per_deg_c`, `first_season_year`, `last_season_year`.
    - Optional: `cap_gbp`, `daily_hdd_decimals`, `base_c`, `target_season_year`, and
      `ou_paths` with `ou_seed`. OU is requested when `ou_seed` is given.
  - `run_backtest(...)` → the `/backtest` result.
    - Inputs: the contract terms, `first_season_year`, `first_target_season_year`,
      `last_target_season_year`, optional `ou_paths` / `ou_seed`, and `include_targets`.
    - `include_targets` defaults to false, in which case the per-target list is dropped to keep
      the model's context small. The summaries are always returned.
  - `describe_methods()` → static text: what burn, normal, detrended burn, detrended normal and
    OU mean, and how to read the variance ratio, CRPS, coverage and paired difference. It is
    taken from the pricer README's "How to read" sections and kept in this repository.
- **The numbers rule:** every tool returns the pricer's values unchanged. No tool computes,
  rounds or reformats a number.
- **Errors:** a `PricerError` becomes an MCP tool error whose text keeps the pricer's status code,
  `error` code and message (for example `400 invalid_request: missing required field: city`). A
  `PricerUnavailable` becomes a tool error that says the pricer is not reachable at the URL.
- **Transports:**
  - `weather-pricer-mcp` console script, stdio by default;
  - `--transport http --port 8765` for streamable HTTP, bound to `127.0.0.1`.
- **Examples:** `examples/claude_desktop_config.json`, `examples/claude_code_mcp.json`.
- **README:** quick start (run the pricer jar, install, add to Claude Desktop), a tools table, and
  an example transcript.

Out:
- Resources (specs and ADRs) and prompts. Specs and ADRs move to step 3 (retrieval); prompts come
  with the evals.
- Docker and compose (step 4, cloud). Authentication (localhost only for now).
- An agent, evals or an LLM call of any kind: this server only exposes tools.
- Any change to the pricer.

## Inputs & outputs
- **Example:** `price_contract(city="london", contract_type="call", first_month="2001-01",
  last_month="2001-01", strike_hdd_deg_c=400, tick_gbp_per_deg_c=20, daily_hdd_decimals=1,
  first_season_year=1991, last_season_year=2023, target_season_year=2024, ou_seed=42)`.
  - It sends `{"city":"london","type":"CALL","firstMonth":"2001-01",…,"ou":{"seed":42}}`
    (`paths` omitted, so the pricer's 100,000 default applies).
  - It returns the pricer's response unchanged: burn, normal, detrended, and OU with
    `model.yearlyEffect`.
- **Units:** as the pricer names them. °C·day for indices, GBP for payoffs, °C for temperatures.

## Acceptance criteria
- [x] **Client, happy path.** With an `httpx.MockTransport` returning the pricer's recorded
  `/cities`, `/price` and `/backtest` bodies (fixtures captured from the real pricer and committed
  under `tests/fixtures/`), the client returns models equal to the parsed bodies. Serialising them
  back with aliases gives the same JSON, field for field.
- [x] **Client, errors.** Given a 400 `{"error":"invalid_request","message":"missing required
  field: city"}`, then `PricerError` with status 400 and that message. The same holds for 404,
  422 and 500. A connection refused gives `PricerUnavailable` naming the URL and endpoint. A
  timeout gives `PricerUnavailable` naming the timeout.
- [x] **Schemas are strict.** An unknown field in a pricer response raises a validation error
  naming the field, so API drift is caught. A tool call with an unknown argument is rejected by
  the tool schema.
- [x] **Request mapping.** `price_contract` with the example above sends exactly the JSON shown:
  optional fields omitted when unset, `contract_type` upper-cased, and `ou` only when `ou_seed`
  is given (`ou_paths` without `ou_seed` is a tool error naming both). `run_backtest` maps to the
  amendment E fields in the same way.
- [x] **Numbers unchanged.** For each tool, every number in the result equals the fake pricer's
  value bit for bit. A test walks every numeric field.
- [x] **`run_backtest` context.** With `include_targets=false` the result has the summaries and no
  `targets`; with true it has both, unchanged.
- [x] **Errors through MCP.** Calling each tool through an in-memory MCP client session against a
  fake pricer:
  - a pricer 400 gives a tool error whose text contains `400`, `invalid_request` and the message;
  - an unreachable pricer gives a tool error naming the URL.
- [x] **Tool listing.** The server lists exactly `list_cities`, `price_contract`, `run_backtest`
  and `describe_methods`, each with a non-empty description and a JSON schema. Required arguments
  are marked required.
- [x] **Integration (marked `integration`, skipped without a pricer).** Against a running pricer
  (`PRICER_URL`):
  - `list_cities` includes london;
  - `price_contract` London Jan K400 1991–2023, target 2024 returns a burn price equal to the
    pricer's own `/price` response for the same request.
  - Documented in README; recorded once in PROGRESS with the real numbers.
- [ ] **Manual check, recorded:** the server added to Claude Desktop or Claude Code prices London
  Jan K400 and explains why the OU price differs, with every number traceable to a tool result. A
  short transcript goes in `docs/` and the README.
- [x] ruff, ruff format, mypy strict and pytest green; docstrings on public API; CHANGELOG.

## Open questions
1. **SDK.** Recommended: the official `mcp` Python SDK, the reference implementation (2.x: `MCPServer`).
   Alternative: `fastmcp` 2.x (third-party; more features, one more dependency to justify).
2. **Async.** Recommended: async tools with `httpx.AsyncClient`, since the SDK is async and
   backtests are slow. Alternative: sync tools in a thread.
3. **Fixtures.** Recommended: record real pricer responses once (London, small windows) and commit
   them as JSON fixtures. They hold no raw data, only derived prices. Alternative: hand-written
   fixtures.
4. **Tool argument style.** Recommended: flat, typed arguments with snake_case names (best for the
   model's tool-calling). Alternative: one nested `contract` object.
5. **Licence and visibility.** Private for now; choose a licence (MIT?) before making it public.

## Decision
Owner OK 2026-12-06, all recommendations: the official `mcp` Python SDK (`FastMCP`); async tools
with `httpx.AsyncClient`; fixtures recorded once from the real pricer and committed; flat, typed
snake_case tool arguments; private for now, licence chosen before going public. The pricer's
`GET /cities` is merged (pricer PR #38).

SDK decision (owner OK 2026-12-06): `mcp` 2.x (2.3.0 installed), where `FastMCP` is renamed
`MCPServer`. Checked against the installed version before tests: tools are registered with
`add_tool`; pydantic return values give `structuredContent` with the models' camelCase aliases plus
a JSON text block; a plain exception reaches the client only as "Error executing tool X", so pricer
errors are raised as `ToolError` (the client then sees "Error executing tool X: 400 invalid_request:
…"); unknown arguments are ignored by default, so a `call_tool` override rejects them, naming them;
`Client(server)` gives an in-memory session for tests; the HTTP host and port go to the transport run.

Recorded 2026-12-07: the integration tests pass against the pricer jar (`list_cities` gives london
1991-01-01..2024-12-31, 12,419 days; `price_contract` burn equals a direct `POST /price`). Through
the tools, London Jan K400 1991–2023, target 2024, OU seed 42: burn £460.55, normal £464.90,
detrended burn £463.76, detrended normal £468.59, OU £346.61 ± 1.58 (variance ratio 1.123, σ_U 0).
The manual client check (AC10) is pending the owner.
