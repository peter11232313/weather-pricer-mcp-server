# AGENTS.md — weather-pricer-mcp-server

MCP server exposing the weather-derivatives pricer (separate repository
`weather-derivatives-pricer`, Java) to AI agents as tools. Portfolio project: code quality,
honesty of numbers and tests matter more than features.

## Commands
- Install: `pip install -e ".[dev,evals,agent,retrieval,observability]"` (or `uv sync --extra dev --extra evals --extra agent --extra retrieval --extra observability`); the eval tests need the `[evals]` extra, the agent tests the `[agent]` extra, the retrieval tests (`tests/retrieval/`) the `[retrieval]` extra, the telemetry tests the `[observability]` extra. CI installs exactly `uv.lock`: `uv sync --locked --extra dev --extra evals --extra agent --extra retrieval --extra observability` reproduces it locally (pip ignores the lock); after changing dependencies run `uv lock` and commit it
- Lint and format: `ruff check --fix . && ruff format .`
- Types: `mypy`
- Tests: `pytest -q` (unit tests only; no network)
- Integration tests: `pytest -q -m integration` (needs the pricer running; see the test's docstring)

## Structure
- `src/weather_pricer_mcp/` the package: the MCP server, its tools, the pricer client, schemas
- `tests/unit/` fast tests against a fake pricer; `tests/integration/` against a real pricer
- Specs: `docs/specs/NNN-*.md` · Decisions: `docs/decisions/` · Progress: `docs/PROGRESS.md`

## Rules
- Read the relevant spec before coding; if none exists, stop and ask for one.
- Python code follows `docs/python-style.md`.
- Write or update tests first; never weaken or delete a failing test to make it pass.
- **Numbers come from the pricer.** A tool returns the pricer's values unchanged (units in field
  names, as the pricer names them); it never computes, rounds or invents a price.
- The pricer's API is the contract: request and response schemas mirror its JSON exactly
  (strict: unknown fields rejected). A pricer API change is a spec change here too.
- Errors from the pricer (400/404/422/500) become clear tool errors that keep the pricer's message.
- No new dependencies without saying why in the PR description.
- Never commit secrets, API keys, `.env` files or data files.

## Definition of done
- `ruff check`, `ruff format --check`, `mypy` and `pytest` green; public API has docstrings.
- Spec's acceptance criteria ticked; README updated if behaviour changed; CHANGELOG entry.
