# 008 — Runner robustness: string tool arguments and `OLLAMA_HOST=":port"`

_Status: approved by the owner (2026-12-18); open questions answered as proposed. Scope: PROGRESS Next 2 (DEVELOPMENT-LOG 4.5). Two
small fixes in the eval runner and the shared Ollama URL. No new dependency._

## Why
- **String arguments.** `evals/runner.py`'s `call_tool` takes a `tool_use` block's `input` as
  the arguments and records `dict(arguments)`.
  - If a model client hands over the arguments as a JSON **string** (some OpenAI-style
    back-ends do; Ollama's native API sends an object today), `dict("…")` raises outside the
    `try`. The whole case run then crashes instead of the model getting a tool error.
  - The agent's guard reads a non-object `input` as `{}`, so it would reject a correct call
    sent as a string with a misleading "differs from the plan" message.
- **`OLLAMA_HOST=":11434"`.** `ollama_url` turns it into `http://:11434`, a URL with no host.
  Ollama's own client reads an empty host as `127.0.0.1`. Today this would give a confusing
  connection error in the eval runner, the agent command, the server's `--docs-index` and the
  retrieval commands, which all share `ollama_url`.

## Scope
In:
- **One helper for a block's arguments.** It lives in `evals/runner.py` and is public, because
  the agent graph imports it.
  - An object is used as is.
  - A missing or `null` `input`, or an empty (or blank) string, gives `{}`. Some OpenAI-style
    back-ends send `""` for a tool without arguments (owner, 2026-12-18).
  - A string is parsed as JSON, and used when it parses to an object.
  - Anything else (a non-JSON string, a JSON array or number, a list) is **invalid**.
- **`call_tool` with invalid arguments.** It does not call the MCP server.
  - It returns an error tool result: "tool arguments must be a JSON object", with the type
    received (e.g. "got a string that is not JSON", "got a list").
  - It records `arguments` as `{}` and `is_error: true`.
  - The run goes on, so the model can retry.
- **Agent guard.**
  - The guard node uses the same helper, so arguments sent as a JSON string are checked
    against the plan like an object.
  - Invalid arguments skip the plan check and go to `call_tool`, which reports them as above.
    A format error is not a plan difference.
- **`ollama_url`.** A bare value whose host is empty (`":11434"`, `":8080"`) gets the host
  `127.0.0.1`, as in Ollama's client. The other rules are unchanged: an explicit scheme keeps
  its port, a bare value without a port gets 11434, and `0.0.0.0` becomes `127.0.0.1`.

Out:
- Decoding inside the Ollama client (`evals/ollama.py`). The runner is the one place every
  model client's blocks pass through, and Ollama sends objects today.
- Changing what a valid call records, or the transcript's raw `turns`, which keep the block as
  the model sent it.
- Other `OLLAMA_HOST` forms: IPv6 `[::]`, a path, or an explicit scheme with an empty host
  (`http://:11434`), which is left to fail as written.
- Prefixing failed tool results with "Error: " (an earlier owner's call, DEVELOPMENT-LOG 4.5).

## Inputs & outputs
| `input` in the block | Arguments used | MCP called |
| --- | --- | --- |
| `{"city": "london"}` | `{"city": "london"}` | yes |
| missing, `null` or `""` | `{}` | yes |
| `"{\"city\": \"london\"}"` | `{"city": "london"}` | yes |
| `"city=london"` | invalid: error result, recorded `{}` | no |
| `"[1, 2]"` or `[1, 2]` | invalid: error result, recorded `{}` | no |

| `OLLAMA_HOST` | URL |
| --- | --- |
| `:11434` | `http://127.0.0.1:11434` |
| `:8080` | `http://127.0.0.1:8080` |
| `localhost` | `http://localhost:11434` (unchanged) |
| `0.0.0.0:11434` | `http://127.0.0.1:11434` (unchanged) |

## Acceptance criteria
- [ ] Given a `tool_use` block whose `input` is the string `"{\"city\": \"london\"}"`, when
  `call_tool` runs it against the fake pricer, then the MCP server gets `{"city": "london"}` and
  the record's `arguments` is `{"city": "london"}`.
- [ ] Given `input` `"city=london"`, when `call_tool` runs, then no MCP call is made. The result
  is an error whose text says the arguments must be a JSON object, the record has `arguments`
  `{}` and `is_error` true, and nothing raises.
- [ ] The same holds for `input` `"[1, 2]"`, `[1, 2]` and `42`. A missing or `null` `input`,
  or `""`, still calls the tool with `{}`, as today.
- [ ] Given a plain run (`run_case` with a scripted model) whose first turn sends invalid
  arguments and whose second turn sends a valid call, the case finishes with both calls
  recorded and an answer. It does not crash.
- [ ] Agent: given a plan for London and a `price_contract` call whose `input` is a JSON string
  matching the plan, the guard sends it to the pricer, not a rejection. Given `"city=london"`,
  the record is the format error from `call_tool`, and `guard_rejected` is false.
- [ ] `ollama_url(None, {"OLLAMA_HOST": ":11434"}) == "http://127.0.0.1:11434"` and `":8080"`
  gives `"http://127.0.0.1:8080"`. The existing `ollama_url` tests pass unchanged.
- [ ] Docs: CHANGELOG "Fixed" entries, and DEVELOPMENT-LOG section 9 with the decisions.
  README changes only if it describes `OLLAMA_HOST` forms.

## Open questions
Answered by the owner (2026-12-18): 1 `call_tool`, 2 `runner.py`.

1. Should invalid arguments in the agent go to the guard (a rejection) or to `call_tool` (a
   format error)? Proposed: `call_tool`. The model needs to hear that the format is wrong, not
   that its call differs from the plan.
2. Should the helper be in `evals/runner.py`, which the agent already imports, or in a new
   module? Proposed: `runner.py`. Moving the tool loop out of `evals/` is its own roadmap item
   (PROGRESS Next 1).
