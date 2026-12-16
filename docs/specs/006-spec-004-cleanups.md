# 006 — Spec 004 cleanups

_Status: approved by the owner (2026-12-16); decisions below. Scope: the cleanups deferred from spec 004 (PROGRESS
Next 1; DEVELOPMENT-LOG 5.9 and 5.11). No new feature, no new dependency._

## Why
The spec 004 reviews and smoke run left four small debts:
- the agent's command imports the pricer check from the evals CLI;
- the guard's month message is unreadable when a call sends `"01"`;
- one test asserts a value equals itself;
- three test modules import helpers from another test module.

None changes what a user sees from the MCP server.

## Scope
In:
- **Shared pricer check.** `check_pricer_and_read_methods` moves from `evals/__main__.py` to a
  new module `weather_pricer_mcp/pricer_check.py`. `evals/__main__.py` re-exports it, as it
  did for `ollama_url` in spec 005. `agent/__main__.py` imports it from the new module.
- **Guard month format.** When `first_month` or `last_month` is not a `YYYY-MM` string, the
  guard's months difference adds that it must be. The hint contains no digits, so the guard
  still adds no new numbers (spec 004).
- **Self-comparison.** Drop `assert md == _md(results, tmp_path)` in
  `tests/evals/test_eval_agent_report.py` (`test_summary_md_plain_run_has_no_system_row_or_guard_line`).
  It compares a value with itself. The golden files in `test_eval_no_judge` already prove that
  plain output is unchanged. This is a test edit, so it needs the owner's approval of this spec.
- **Test helpers.** Move `Router`, `_route_httpx` and `AWS_VARS` from
  `tests/evals/test_eval_ollama_cli.py` to `tests/evals/ollama_support.py`, renaming
  `_route_httpx` to `route_httpx`. The importers switch to the support module: the spec 003 CLI
  test, `tests/agent/test_agent_cli.py`, `tests/retrieval/test_retrieval_runner.py` and
  `tests/retrieval/test_retrieval_server_main.py`. No assertion changes.

Out:
- Moving the tool loop (`evals/runner.py`'s `model_turn` and `call_tool`) out of `evals/`. That
  matters only if the agent is ever served, so it stays in PROGRESS as a condition.
- PROGRESS Next 2 to 4: the derived-number grader, `run_case` with string arguments,
  `OLLAMA_HOST=":11434"`, and the spec 005 follow-ups.
- Showing the plan's months as names ("January") in guard messages (see Open questions).

## Inputs & outputs
- Guard, months difference, today, for the plan `["01"]` and the call `first_month="01"`,
  `last_month="01"`:
  `months: the plan says 01..01; the call asks 01..01`
- After the change:
  `months: the plan says 01..01; the call asks 01..01; first_month and last_month must be YYYY-MM`
- A call in the right format but with the wrong window (plan `["01"]`, call `2024-01..2024-03`)
  keeps today's message exactly: `months: the plan says 01..01; the call asks 2024-01..2024-03`.
- The hint is added when either month is not a string matching `^[0-9]{4}-(0[1-9]|1[0-2])$`
  (ASCII digits only, so `"２０２４-01"` gets the hint), including a missing month or a number.

## Acceptance criteria
- [ ] **Pricer check moved.** `weather_pricer_mcp.pricer_check.check_pricer_and_read_methods`
  exists with today's behaviour and docstring. `weather_pricer_mcp.evals.__main__` still exposes
  the same object (`is`). `agent/__main__.py` no longer imports `weather_pricer_mcp.evals.__main__`;
  a test checks this from the module's source. Existing tests of the pricer check pass unchanged.
- [ ] **Month hint.** Given the plan `["01"]`, when a `price_contract` call sends
  `first_month="01"` and `last_month="01"`, then the guard returns exactly
  `months: the plan says 01..01; the call asks 01..01; first_month and last_month must be YYYY-MM`.
  The same hint appears for `first_month=None` and for `last_month=202401` (an int). A
  `YYYY-MM` window that differs from the plan gives today's message with no hint. The hint has
  no digit (checked).
- [ ] **Malformed months.** Every value in the existing malformed-month test (`"2024-0²"`,
  `"２０２４-01"`, `"2024-1"`, `"2024/01"`, `""`, `202401`, `None`) gets the hint, and the guard
  still never raises.
- [ ] **Self-comparison dropped.** The assert is gone; the test keeps its other three asserts.
- [ ] **Helpers moved.** `Router`, `route_httpx` and `AWS_VARS` live in
  `tests/evals/ollama_support.py`. No test module imports from another `test_*` module (a test
  scans `tests/` for `from test_` and `import test_`). The spec 003 CLI tests that used them
  still pass unchanged apart from the import line.
- [ ] Merge gate: `ruff check`, `ruff format --check`, `mypy` and `pytest` green with no
  network; CHANGELOG (Changed: the guard hint; the pricer check's new home), PROGRESS and
  DEVELOPMENT-LOG updated. README changes only if it names the guard's message.

## Decisions (owner, 2026-12-16)
1. **Month names:** no. The guard keeps showing the plan's months as `01..01`; the `YYYY-MM`
   hint is enough, and every existing months message stays as it is.
2. **Module name:** `weather_pricer_mcp/pricer_check.py`, beside `ollama_url.py`.
3. **Test edit approved:** dropping the self-comparison assert in
   `tests/evals/test_eval_agent_report.py`, and the import lines of the tests that use the moved
   helpers.
4. **Ollama run defaults** (planner question, owner 2026-12-16): the agent command also imported
   five constants and `ollama_url` from the evals CLI, so the "no import" criterion needed them
   moved too: the constants go to `evals/ollama.py` (re-exported by the evals CLI), `ollama_url`
   is imported from its spec 005 module.
5. **Rename at the call sites** (planner question, owner 2026-12-16): `_route_httpx` becomes
   `route_httpx` at all 19 calls; the old definitions in `test_eval_ollama_cli.py` are deleted
   and `tests/agent/conftest.py`'s docstring updated.

## Open questions
- None.
