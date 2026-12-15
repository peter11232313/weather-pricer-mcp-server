# 004 — A LangGraph agent over the pricer tools

_Status: approved by the owner (2026-12-10); decisions below; amendment B approved 2026-12-13. Scope: the agent only; retrieval
(LlamaIndex) is spec 005; Dify is deferred. Ready for /new-feature._

## Why
Step 4 of the roadmap. So far the "agent" is a bare loop in the eval runner: the model asks for
tools until it answers. The smoke run (`evals/reports/2026-12-10-ollama-smoke/`) shows where that
breaks: in 3 of 6 cases the model priced a several-month window when the question asked about
January, and nothing caught it before the pricer was called. A small LangGraph agent with an
explicit plan step and a guard on tool arguments targets that failure. Because it produces the
same transcripts as the plain loop, the existing graders can score both on the same cases. That
comparison is the evidence a portfolio reviewer wants, not just "uses LangGraph".

## Scope
In (new package `weather_pricer_mcp.agent`, optional extra `[agent]`):
- **A LangGraph `StateGraph` with three nodes:**
  1. **plan:** one model turn with structured output that reads the question and writes the
     contract terms it asks for: `city`, `contract_type`, `months` (e.g. `["01"]`),
     `strike_hdd_deg_c`, `tick_gbp_per_deg_c`, the training seasons, the target season, and
     `needs_ou` and `needs_backtest` flags. Any term the question does not give is `null`. If the
     question is out of scope (another subject, or a request to invent numbers), the plan says so
     and gives no terms. A city the pricer does not have stays in scope, so the pricer's error
     reaches the model (amendment B).
  2. **act:** the tool loop of the plain runner (the model asks, the MCP client calls), with the
     plan in the system prompt.
  3. **guard** (deterministic, no model call), run on every `price_contract` or `run_backtest`
     request before it reaches the MCP server. It compares the arguments with the plan's terms:
     city, month window, strike, tick and seasons. On a mismatch the pricer is **not** called. The
     model gets a tool error naming each difference (e.g. "the plan says months 01..01; the call
     asks 2024-01..2024-03"), so it can correct the call or explain why it differs. A term the
     plan left `null` is not checked. On `run_backtest` the only season term checked is
     `first_season_year` (decision 7).
- **The same transcripts and outcomes as the plain runner.** The plan turn is recorded as a model
  turn. A guarded call is recorded as a failed tool call with the guard's message and is marked
  as a guard rejection. It still counts towards the 8-call limit, so a model that keeps
  mismatching ends as `tool_limit`.
- **Runner integration:** `run --system {plain,agent}` (default `plain`, unchanged). It works
  with both providers, so `--provider ollama --system agent --no-judge` runs the agent locally.
  `summary.md` names the system, and the number of guard rejections per run.
- **Model access through the existing `ModelClient`.** The nodes call the same Ollama and Bedrock
  clients as the runner. LangGraph supplies the graph, the state and the control flow; no
  LangChain chat model (decision 2).
- **Ollama structured output:** the Ollama client sends `format` (the JSON schema) when a request
  has `output_schema`. This reverses the spec 003 mapping line "not sent: only a judge uses it";
  that decision's reason (no local judge) is unchanged (decision 3).
- **A small command for trying the agent by hand:**
  `python -m weather_pricer_mcp.agent "Price a London January call, strike 400, £20 a point"`.
  It prints the plan, each tool call (or guard rejection) and the answer.
- **A smoke comparison,** run manually and committed: the plain system and the agent on the same
  6 cases with the same model and options. See the acceptance criteria.

Out:
- Retrieval over docs, specs and decisions (spec 005), and Dify (deferred).
- Changes to the cases, graders, pass rule, judge or MCP server.
- Using the graders inside the agent. The guard checks the agent's own plan, never a case's
  `expect_tools`, so the agent cannot see the answers it is graded against.
- A web UI, memory across conversations, or several agents.

## Inputs & outputs
Graph (state: question, plan, messages, tool calls, outcome):
```
START → plan → act ⇄ guard → (MCP tool call) → act … → END (final answer)
                   └─ guard rejects → tool error back to act (pricer not called)
```

Plan (structured output, JSON schema; example for `num-jan-2024-ou`):
```json
{"city": "london", "contract_type": "call", "months": ["01"],
 "strike_hdd_deg_c": 400, "tick_gbp_per_deg_c": 20, "first_season_year": 1991,
 "last_season_year": 2023, "target_season_year": 2024, "needs_ou": true, "needs_backtest": false,
 "in_scope": true}
```

Guard rejection (the tool result the model sees):
```
agent guard: call not sent to the pricer. It differs from the plan:
- months: the plan says 01..01; the call asks 2024-01..2024-03
Correct the arguments, or say in your answer why they differ.
```

New dependency: `langgraph` (with its own dependencies) in an optional `[agent]` extra. The
server, the plain runner and CI's offline tests of everything else must not need it. Its reason
goes in the PR description.

## Acceptance criteria
- [x] **Graph shape.** The compiled graph has the nodes `plan`, `act` and `guard`, starts at
  `plan`, and ends from `act` with a final answer, `tool_limit` or a model error, or from `plan`
  when the plan fails (decision 6).
- [x] **Plan.** Given a fake model returning the example plan JSON, the plan state equals it
  (typed). Given invalid JSON, or a plan that breaks the schema, the run ends `model_error`
  naming the plan, with no tool call made.
- [x] **Guard rejects a mismatch.** Given the example plan and a `price_contract` request for
  2024-01..2024-03, the fake pricer gets no request. The model's next request holds a tool error
  naming `months` with both values. The transcript records the call as a guard rejection.
- [x] **Guard passes a match.** The same plan with a 2024-01..2024-01 request reaches the fake
  pricer unchanged, and the result goes back to the model.
- [x] **Unchecked terms.** A plan term that is `null` is never the reason for a rejection.
  `list_cities` and `describe_methods` are never guarded.
- [x] **Limits and errors.** A model that keeps mismatching ends `tool_limit` after 8 calls,
  rejected ones included. A model exception ends `model_error`, as in the plain runner.
- [x] **Same transcripts.** An agent transcript passes the existing `Transcript` validation, and
  the graders run on it unchanged. For the spec 002 example case (one correct `price_contract`,
  then an answer quoting £460.55), the agent case passes every deterministic grader.
- [x] **Runner.** `--system` defaults to `plain`, and every spec 002 and 003 test passes
  unchanged. `--system agent` runs offline end to end with a fake model and the fixture pricer.
  `summary.md` names the system and counts the guard rejections. (One spec 003 test was edited,
  with the owner's approval: decision 5.) A plain run's report is byte
  for byte unchanged (the golden files).
- [x] **Ollama `format`.** A request with `output_schema` sends it as `format`; one without
  sends no `format` key (the spec 003 request fixture still matches).
- [x] **No `[agent]` needed elsewhere.** With `langgraph` unimportable, the MCP server, a plain
  run and the test suite outside `tests/agent/` work. `--system agent` exits 1 naming the
  `[agent]` extra.
- [x] **Manual command.** `python -m weather_pricer_mcp.agent "<question>"` prints the plan, the
  calls and the answer, and exits 1 with a clear message if Ollama or the pricer is down.
- [x] **Smoke comparison (manual, `-m ollama`).** The agent runs on the same 6 cases as spec 003,
  with the same model, Ollama version, digest and options, twice. The result is committed beside
  the plain runs, with per-case verdicts for both systems, the guard rejections, and the wall
  clock. It is reported as what it is: 6 cases and 2 runs, on a model whose answers vary between
  runs with the same seed. A difference in verdicts is a direction, not a measured improvement.
  _Done 2026-12-15 (`evals/reports/2026-12-15-agent-smoke/`): agent 6/6 in both runs, plain 2/6;
  the two agent runs were identical word for word, so in effect one sample._
- [ ] Merge gate: `ruff check`, `ruff format --check`, `mypy` and `pytest` green with no network;
  README, CHANGELOG, PROGRESS and DEVELOPMENT-LOG updated; the new dependency justified in the PR.

## Decisions (owner, 2026-12-10)
1. **Plan plus a deterministic guard.** It targets the failure the smoke run showed and costs no
   model turn per call. A plain ReAct graph would add nothing to measure; a model self-review node
   would cost 5-15 minutes per call on this CPU.
2. **LangGraph with the existing `ModelClient`**, not LangChain chat models or
   `langchain-mcp-adapters`. One new dependency, the tested Ollama and Bedrock clients reused, and
   transcripts identical to the plain runner's, so the comparison is fair.
3. **The Ollama client sends `format`** when a request has `output_schema`, so the plan arrives as
   valid JSON. This reverses spec 003's mapping line for `output_schema`; there is still no local
   judge.
4. **Comparison budget: two agent runs on the 6 cases**, reusing spec 003's two plain runs
   (`evals/reports/2026-12-10-ollama-smoke/`) rather than repeating them. The report says that
   the plain runs come from an earlier session.

5. **Amendment (planning, 2026-12-10): one spec 003 test edited.**
   `test_build_chat_body_has_no_effort_format_or_thinking` sent an `output_schema` and asserted
   that no `format` was sent, which decision 3 reverses. The owner approved removing only the
   schema from that test's request; it still checks that effort, format and thinking are absent
   without a schema. A new test covers `format` with a schema. The request fixture is unchanged.
6. **Amendment: a failed plan ends the graph from `plan`.** The graph-shape criterion said "ends
   only from act", which contradicted the plan-failure criterion; a conditional edge from `plan`
   to the end is the direct form.
7. **Amendment: backtests are guarded on `first_season_year` only.** `run_backtest` takes a
   target range (`first_target_season_year`, `last_target_season_year`) that the plan does not
   have; the plan schema stays small for a 4B model. City and the price terms are still checked.

8. **Amendment B: thinking off for the Ollama plan call, and the plan fields described in the
   prompt** (see below). Decision 3 still holds: `format` keeps the key names and types right,
   and the prompt gives the keys their meaning.

## Amendment B — plan step fix (owner, 2026-12-13)

**Why.** The first agent smoke run (2026-12-11) stopped after 2 of 6 cases, both
`plan: Ollama did not answer within 1800 s`. Probes on 2026-12-13 (DEVELOPMENT-LOG 5.10):

| Plan call | Result |
| --- | --- |
| Current prompt, `format` on, thinking on | Over 15 min, no JSON: the model keeps re-reading the `in_scope` rule |
| Thinking off | About 35 s, valid JSON, but every term null and `in_scope: false`, even for the London January question |
| Thinking off, no `format` | Correct values under invented key names (`location`, `strike`, ...) |
| Thinking off, `format` on, fields described, `in_scope` last | About 40 s; both plans correct and valid under `parse_plan` |

Ollama's `format` only restricts which tokens the model may output; it doesn't show the model the
schema. The prompt never named the fields, so a forced but meaningless key got `null`. Evidence:
2 cases, 1 run each; the three changes were not tested one at a time.

**Changes**
1. **Plan prompt.** It names every plan field with its meaning, says when `in_scope` is true (any
   question the tools answer, listing cities included) and when it is false, and gives one worked
   example. The example's question is no eval case's question, and its city is in no case.
2. **Plan schema.** `in_scope` becomes the last property. Same fields, types and required set;
   `parse_plan` unchanged.
3. **Thinking off for the plan call.** A new `ModelRequest` field `thinking: bool = True`. The
   Ollama client sends `"think": false` only when it is False, and no `think` key otherwise. The
   Bedrock client ignores the field and keeps adaptive thinking (owner: the fix is for the small
   local model; Claude's plan step is untested until the paid phase). The plan node sets it to
   False; the act node and the plain runner do not set it.

**Acceptance criteria**
- [x] **Prompt names the fields.** Every `PLAN_SCHEMA` property appears in `PLAN_PROMPT`. The
  example plan in the prompt passes `parse_plan`. Its question matches no question in
  `evals/cases.jsonl`, and its city appears in no case.
- [x] **`in_scope` last.** It is the last key of `PLAN_SCHEMA["properties"]`. The property set and
  `required` set are unchanged, and the existing plan tests pass.
- [x] **Ollama `think`.** A request with `thinking=False` sends `"think": false`. A request with the
  default sends no `think` key; the spec 003 request fixture and every existing Ollama body test
  still match.
- [x] **Bedrock ignores it.** `build_message_params` gives identical parameters for
  `thinking=False` and the default (adaptive thinking kept).
- [x] **Plan node.** The plan request has `thinking=False`; act requests keep the default (a fake
  model records the requests).
- [x] **Plain runs unchanged.** The golden report files are byte for byte the same, and every spec
  002/003 test passes.
- [x] **Probe recorded.** DEVELOPMENT-LOG 5.10 holds the four probes and the reasoning above.

Review (code-reviewer, PASS) added one SHOULD, taken: the prompt says a city or season the pricer
may not have is still in scope, so `gr-paris` reaches the pricer's error (tested; the
`gr-paris` plan probed correct). The final prompt was re-probed on `tu-cities` and
`num-jan-2024-ou`: both plans correct, 58-67 s, with the test suite running at the same time.

The smoke comparison criterion above is unchanged and runs after this amendment; the 2026-12-11
partial run is not used.

## Open questions
- None.
