# 003 — Local model backend (Ollama) and runs without a judge

_Status: approved by the owner (2026-12-09); decisions below. Ready for /new-feature._

## Why
The free-first roadmap (DEVELOPMENT-LOG 3.12) puts every paid call into one phase at the end. Until
then, the spec 002 evaluation set can only be tested with fakes: no real model has ever answered a
case through this server. A local model served by Ollama lets the whole loop run end to end
(a real model, real tool calls, the real pricer, the deterministic graders) at no cost. It also
gives later steps (agent, retrieval, observability) a free model to develop against. Local
pass rates are **not** a substitute for the Sonnet 5.5 baseline, and the report must say so.

## Scope
In:
- **`OllamaModelClient`** (new module `weather_pricer_mcp.evals.ollama`). It implements the
  existing `ModelClient` protocol over Ollama's native chat endpoint (`POST /api/chat`,
  `stream: false`) using `httpx`, which is already a core dependency. It converts the neutral
  Messages-format request (system, messages, tools, `tool_use`/`tool_result` blocks) to Ollama's
  shape and back. So the runner, graders and report do not change.
- **`--provider {bedrock,ollama}`** on `run`, default `bedrock` (unchanged behaviour). Also:
  - `--ollama-url`, default `http://localhost:11434`, or `OLLAMA_HOST` when set;
  - `--request-timeout` in seconds, default 1800 (decision 7);
  - `--num-ctx`, default 32768 (decision 6);
  - `--seed`, default 42 (decision 3).
  - `--provider ollama` without `--no-judge` exits 1 before the preflight, with "local runs need
    --no-judge (spec 003 decision 4)" (decision 9).
- **`--no-judge`** on `run`, for any provider. No judge model is called; every result gets
  `JudgeResult.not_judged()`. Today `case_passed` fails such a result because it has no score,
  so in this mode the pass rule becomes "answered and every deterministic grader
  passed", labelled everywhere as **deterministic-only**.
- **Preflight for Ollama**, before any case runs. It fails clearly (exit 1, no traceback) if:
  - the server is unreachable;
  - the model is not pulled (it names `ollama pull <model>`); the digest is read from `/api/tags`
    (decision 8);
  - the model does not report tool support (`/api/show` capabilities, when present).
- **Run metadata for reproducibility**, in `summary.md`:
  - the provider, the Ollama version (`/api/version`) and the model's digest (`/api/tags`);
  - the options sent (`num_ctx`, `temperature`, `seed`; decisions 3 and 6);
  - "judge: none (deterministic-only)" when `--no-judge` is used.
- **Cost:** a local run reports "cost: none (local)", not "unknown" or US$0.00 from the price
  table. Wall-clock latency is reported as now.
- **No `[evals]` extra needed for Ollama runs.** `anthropic` is imported only when
  `--provider bedrock`, so `pip install -e ".[dev]"` is enough for a local run.
- README "Evaluation": how to run locally (install Ollama, pull a model, run), and what a local
  result does and does not show.

Out:
- A local **judge** (decision 4). The judge is trusted only after `calibrate` passes; a local
  judge would need its own calibration run.
- `calibrate` on Ollama (follows from the above).
- Ollama's Anthropic-compatible and OpenAI-compatible endpoints as the transport (decision 2).
- Running Ollama in CI. CI stays offline: unit tests use `httpx.MockTransport`.
- Any change to the cases, graders, pass rule for judged runs, or the MCP server.
- Docker or compose files for Ollama (the cloud-as-code step owns containers).

## Inputs & outputs
Command (`<model>` is the tool-calling model chosen in step 0, decision 1):
```bash
ollama pull <model>
python -m weather_pricer_mcp.evals run --provider ollama --model <model> --no-judge --repeats 1
```

Request mapping (neutral → Ollama `/api/chat`):

| Neutral (`ModelRequest`) | Ollama |
| --- | --- |
| `model` | `model` |
| `system` | first message `{"role": "system", "content": ...}` |
| user text | `{"role": "user", "content": ...}` |
| assistant `text` + `tool_use` blocks | `{"role": "assistant", "content": text, "tool_calls": [{"function": {"name", "arguments"}}]}` |
| `tool_result` blocks (one user turn) | one `{"role": "tool", "tool_name": ..., "content": ...}` per result, in order |
| `tools` (`name`, `description`, `input_schema`) | `[{"type": "function", "function": {"name", "description", "parameters"}}]` |
| `max_tokens` | `options.num_predict` |
| (none: local only) | `options.num_ctx = --num-ctx` (decision 6) |
| (none: local only) | `options.temperature = 0`, `options.seed = --seed` (decision 3) |
| `effort` | not sent; recorded in metadata as "n/a (ollama)" |
| `output_schema` | not sent: only a judge uses it, and a local judge is out of scope (decision 4). **Changed by spec 004 decision 3:** sent as `format`, for the agent's plan step |

Response mapping (Ollama → `ModelResponse`):
- `message.content` → one `text` block, when it is not empty.
- Each `message.tool_calls[i]` → a `tool_use` block. Ollama gives no call ids, so the client
  assigns `ollama-<turn>-<i>`, which is deterministic. Arguments are kept exactly as received:
  the server's strict schemas, not the client, decide whether they are valid.
- `message.thinking`, if present, → a `thinking` block. It is kept in the transcript for
  debugging, is not sent back on the next turn, and is not graded (decision 5).
- `stop_reason`: `tool_use` if there are tool calls; otherwise `max_tokens` when
  `done_reason == "length"`; otherwise `end_turn`.
- `input_tokens` / `output_tokens` ← `prompt_eval_count` / `eval_count` (0 when absent).

Errors: a non-2xx response or a transport error raises a new `EvalModelError` (a subclass of
`EvalError`), naming the status and
Ollama's `error` text. It never retries silently. A timeout names `--request-timeout`.
A prompt longer than `num_ctx` is a 400 from Ollama ("the prompt is longer than the context
length ...", step 0) and is reported the same way.

## Acceptance criteria
- [x] **Conversion, request.** Given the spec 002 runner's second-turn request (system, user
  question, assistant text plus one `price_contract` `tool_use`, a user `tool_result`), when the
  client builds the Ollama body, then it equals a committed fixture exactly: one system, one user,
  one assistant with one `tool_calls` entry, one `tool` message; tools in function form;
  `stream: false`; `options` = `{num_predict: max_tokens, num_ctx: 32768, temperature: 0,
  seed: 42}`; no `effort`
  and no `format` key.
- [x] **Conversion, response.** Given a recorded `/api/chat` response with two tool calls and
  empty content, then `ModelResponse` has `stop_reason="tool_use"`, two `tool_use` blocks with ids
  `ollama-1-0` and `ollama-1-1`, the arguments unchanged, and the token counts from
  `prompt_eval_count`/`eval_count`. Given `done_reason: "length"` and no tool calls, then
  `stop_reason="max_tokens"`. Given `message.thinking`, then a `thinking` block is in the
  response, and the next turn's request carries the assistant's text and tool calls but not the
  thinking.
- [x] **End to end with a fake Ollama.** Given `httpx.MockTransport` playing Ollama (one tool call,
  then a final answer quoting £460.55) and the fixture pricer, when one case runs with
  `--provider ollama --no-judge`, then the transcript holds the real `price_contract` result, the
  traceability grader passes, and the case passes on the deterministic-only rule.
- [x] **Errors.** HTTP 404 `{"error": "model 'x' not found"}` → `EvalModelError` containing that
  text; so does the context-length 400. A connection error names the URL and a timeout names
  `--request-timeout`. At the preflight these exit 1 through the CLI; during a run they make that
  run's outcome `model_error` with the `EvalModelError` text, and the run still writes
  `summary.md` (decision 10: the runner does not change).
- [x] **Preflight.** Unreachable server, model not pulled, and a model without tool capability
  each stop the run before the pricer check and before any case runs, with the fix named.
- [x] **`--no-judge`.** No judge request is made (the fake judge client asserts it is never
  called). `summary.md` says "judge: none (deterministic-only)", and its pass rate heading says
  "deterministic-only pass rate". A judged run's report is unchanged, byte for byte, on the
  existing report fixtures.
- [x] **Bedrock unchanged.** All spec 002 tests pass unmodified; `--provider` defaults to
  `bedrock`.
- [x] **No `[evals]` needed locally.** With `anthropic` unimportable (the existing
  import-isolation test pattern), `run --provider ollama --no-judge` gets past argument parsing
  and preflight. The same run with `--provider bedrock` still exits 1, naming the extra.
- [x] **Metadata.** `summary.md` of an Ollama run names the provider, the Ollama version, the
  model digest, the options sent (`num_ctx`, `temperature: 0`, the seed), and "cost: none
  (local)". `--provider ollama` without `--no-judge` exits 1 before any request.
- [x] **Integration (manual, `-m ollama`, not in CI).** Against a real Ollama, the jar pricer and
  the owner's chosen model, the smoke subset (`--only`, one case per category) runs to a
  `summary.md`. The result is committed under `evals/reports/` as a **local smoke result**, not a
  baseline, with the hardware and the wall-clock time. Repeatability: two runs with the same seed
  on the same machine, Ollama version and model digest are compared, and any difference is
  reported, not hidden.
- [x] Merge gate: `ruff check`, `ruff format --check`, `mypy` and `pytest` green with no network;
  README, CHANGELOG, PROGRESS and DEVELOPMENT-LOG updated.

## Decisions (owner, 2026-12-09)
1. **Model: a small (4B-8B) instruct model with tool support.** The exact model is chosen in
   step 0, from what the machine can run (its RAM and GPU are not recorded yet), and named with
   its digest in the smoke result. The 6-case smoke subset (one per category) runs first, because
   on CPU all 42 cases could take hours.
2. **Transport: Ollama's native `/api/chat`** via `httpx`. No new dependency, and local runs need
   no `[evals]` extra. The compatible endpoints would mean less code, but their feature coverage
   would need probing and they would tie local runs to the Anthropic SDK. Step 0 probes `/api/chat`
   tool calling against a real Ollama before any code.
3. **Sampling: `temperature: 0` and a fixed `seed`** (`--seed`, default 42), recorded in
   `summary.md`. _Corrected after the smoke run (2026-12-10):_ this does **not** make runs
   identical, even on the same machine, Ollama version and model digest: two runs differed in 3
   of 6 answers, though every verdict matched (`evals/reports/2026-12-10-ollama-smoke/`,
   DEVELOPMENT-LOG 4.6). The options stay, because they are expected to narrow the variation (not measured), and the report
   records them. The Bedrock path still sends no sampling parameters.
4. **No local judge.** Local runs use `--no-judge` (deterministic-only); an uncalibrated judge's
   scores would look like evidence without being it.
5. **Thinking: kept in the transcript for debugging**, not sent back to the model, not graded.

## Amendment A — step 0 probe (owner, 2026-12-10)
The probe ran against Ollama 0.40.21 and `qwen3.5:4b` (4.2B, Q4_K_M, digest `d8b0f5e9…`) on the
owner's laptop: i5-8250U, 16 GB RAM, no GPU Ollama can use. It confirmed the mapping table: tool
calls with object arguments, `tool_name` on tool messages, `done_reason`, the token counts,
`message.thinking`, and `capabilities` in `/api/show`. Ollama now returns call ids too; the
client still assigns `ollama-<turn>-<i>`, so transcripts stay deterministic.

6. **`num_ctx: 32768`, sent explicitly** (`--num-ctx`). With the default context, turn 2 failed
   with a 400: the system prompt and tools take 2,423 tokens and one `price_contract` result about
   6,000. A pricing call plus an OU backtest needs about 15,000.
7. **`--request-timeout` default 1800 s.** The probe's turns took 288 s and 686 s on this CPU.
8. **The digest comes from `/api/tags`**; `/api/show` has none.
9. **`--provider ollama` requires `--no-judge`** (the default judge is a Bedrock model).
10. **Errors during a run are `model_error` outcomes**, and the run continues to its
    `summary.md`; only the preflight exits 1.

Cost of a local run here: about 15 minutes per two-turn case, so 1.5-2 hours for the 6-case smoke
subset; a full 42-case run (10 hours or more) is not planned on this machine.

## Open questions
- None.
