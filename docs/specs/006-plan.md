# 006 — plan (approved by the owner, 2026-12-16)

Spec: [006-spec-004-cleanups.md](006-spec-004-cleanups.md). Planner questions answered by the
owner: Q1, the five Ollama constants move to `evals/ollama.py`; Q2, `_route_httpx` becomes
`route_httpx` at all 19 call sites.

## Tests first (new; each fails before its step)
- T1 `tests/unit/test_pricer_check.py`: `pricer_check.check_pricer_and_read_methods.__module__`
  is `weather_pricer_mcp.pricer_check`; its docstring starts "Checks the pricer answers".
- T2: `evals.__main__.check_pricer_and_read_methods is pricer_check.check_pricer_and_read_methods`.
- T3: `agent/__main__.py`, parsed with `ast`, imports nothing from `weather_pricer_mcp.evals.__main__`
  (including `from weather_pricer_mcp.evals import __main__`).
- T4: `evals.__main__` still exposes `DEFAULT_SEED`, `DEFAULT_NUM_CTX`,
  `DEFAULT_REQUEST_TIMEOUT_S`, `OLLAMA_PREFLIGHT_TIMEOUT_S`, `OLLAMA_EFFORT`, each the same
  object as in `evals.ollama`.
- T5 `tests/agent/test_agent_guard.py`: plan `["01"]`, call `"01"`/`"01"` gives exactly
  `months: the plan says 01..01; the call asks 01..01; first_month and last_month must be YYYY-MM`.
- T6: `first_month=None` and `last_month=202401` each end with the hint.
- T7: plan `["01"]`, call 2024-01..2024-03 gives today's message, no hint.
- T8: the hint has no digit.
- T9: each of the 7 values of the malformed-month test gets the hint; nothing raises (the
  existing test stays as it is).
- T10 `tests/unit/test_test_layout.py`: no `tests/**/*.py` line matches
  `^\s*(from|import)\s+test_`.
- T11: `Router`, `route_httpx`, `AWS_VARS` import from `ollama_support`.

## Steps (one commit each)
1. `src/weather_pricer_mcp/pricer_check.py`: the function moved unchanged; `evals/__main__.py`
   re-exports it (`... as check_pricer_and_read_methods`). Green: T1, T2.
2. The five constants move, with their docstrings, to `evals/ollama.py`; `evals/__main__.py`
   re-exports them. Green: T4.
3. `agent/__main__.py` imports from `pricer_check`, `ollama_url` and `evals.ollama`. Green: T3.
4. `agent/guard.py`: `_MONTH_FORMAT_HINT`, appended when `_month_index` of either month is None;
   one docstring line. Green: T5-T9.
5. `tests/evals/ollama_support.py` takes `AWS_VARS`, `Router`, `route_httpx`; definitions
   deleted from `test_eval_ollama_cli.py`; imports switched in it, `test_agent_cli.py`,
   `test_retrieval_runner.py`, `test_retrieval_server_main.py`; 19 calls renamed;
   `tests/agent/conftest.py` docstring updated. Green: T10, T11.
6. Drop the self-comparison assert in `tests/evals/test_eval_agent_report.py`.
7. Docs: CHANGELOG (Changed); spec 006 decisions 4-5 and ticks; PROGRESS; DEVELOPMENT-LOG
   section 7. README unchanged (it quotes only the wrong-window message).

## Existing test lines that change (all approved)
The self-comparison assert; the four import lines; the 19 call sites; the deleted definitions in
`test_eval_ollama_cli.py`; the `tests/agent/conftest.py` docstring. No assertion changes.

## Risks
- `pricer_check` imports `evals.errors`, so the `evals` package still loads (allowed: only
  `evals.__main__` is forbidden). Moving the tool loop is out of scope.
- No test patches the moved function or constants (seams are at httpx).
- A regex month check would need `re.fullmatch` (`$` accepts `"2024-01\n"`); `_month_index` is used instead.
- No new dependency.
