# 008 — Plan (planner, approved by the owner 2026-12-18)

Owner answers: invalid arguments in the agent go to `call_tool` (format error, not a guard
rejection); the helper lives in `evals/runner.py`; `""` (blank) is "no arguments" (`{}`); the
test helper `tool_use_response` in `tests/evals/eval_support.py` takes `input: Any` (type only).

## Helper (`evals/runner.py`)
`block_arguments(block) -> tuple[dict[str, Any], str | None]`: `(arguments, None)` when valid
(always a new dict), `({}, error)` when not. Error text: `"tool arguments must be a JSON
object; got " + kind`, kind one of "a string that is not JSON", "a string whose JSON is an
array" / "a number" / "a string" / "a boolean", "a list", "a boolean", "a number",
f"a {type.__name__}". Missing, `None` or blank string: `({}, None)`. JSON `"null"` is invalid
("a string whose JSON is null").

## Changes
- `call_tool`: on error, no MCP call; error result with the text; record `arguments={}`.
- `agent/graph.py` `guard_node`: same helper; error skips `check_call` and goes to `call_tool`;
  `_rejected` records the parsed arguments.
- `ollama_url`: a bare value with an empty host gets `127.0.0.1`.

## Tests (first, red)
`tests/evals/test_eval_runner_arguments.py` (helper table, `call_tool` with a JSON string, with
invalid inputs and the MCP call forbidden, missing/None/"" input, `run_case` invalid then valid);
`tests/agent/test_agent_guard_arguments.py` (JSON-string call passes the guard; invalid is a
format error with `guard_rejected` false); `tests/unit/test_ollama_url.py` (`:11434`, `:8080`).

## Steps (one commit each)
1. Tests + `eval_support` type. 2. Helper. 3. `call_tool`. 4. Agent guard. 5. `ollama_url`.
6. Docs: CHANGELOG Fixed, DEVELOPMENT-LOG 9, spec ticks, PROGRESS.

## Risks
- Valid calls record what they did before; raw `turns` keep the block, so reports do not move.
- `[]` was silently `{}` before and is now invalid (DEVELOPMENT-LOG 9).
- A string `input` stays in the history sent back to Ollama (`evals/ollama.py:76`); out of scope.
