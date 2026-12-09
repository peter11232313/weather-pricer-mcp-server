# 003 — Local model backend (Ollama) and runs without a judge

_Status: draft for the owner's review (2026-12-09). Nothing is built until the open questions are
answered._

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
  - `--request-timeout` in seconds, default 600, because CPU inference is slow.
- **`--no-judge`** on `run`, for any provider. No judge model is called; every result gets
  `JudgeResult.not_judged()`. Today `case_passed` fails such a result because it has no score,
  so in this mode the pass rule becomes "answered and every deterministic grader
  passed", labelled everywhere as **deterministic-only**.
- **Preflight for Ollama**, before any case runs. It fails clearly (exit 1, no traceback) if:
  - the server is unreachable;
  - the model is not pulled (it names `ollama pull <model>`);
  - the model does not report tool support (`/api/show` capabilities, when present).
- **Run metadata for reproducibility**, in `summary.md`:
  - the provider, the Ollama version (`/api/version`) and the model's digest (`/api/show`);
  - the sampling options sent (see open question 3);
  - "judge: none (deterministic-only)" when `--no-judge` is used.
- **Cost:** a local run reports "cost: none (local)", not "unknown" or US$0.00 from the price
  table. Wall-clock latency is reported as now.
- **No `[evals]` extra needed for Ollama runs.** `anthropic` is imported only when
  `--provider bedrock`, so `pip install -e ".[dev]"` is enough for a local run.
- README "Evaluation": how to run locally (install Ollama, pull a model, run), and what a local
  result does and does not show.

Out:
- A local **judge**, unless the owner chooses otherwise (open question 4). The judge is trusted
  only after `calibrate` passes; a local judge would need its own calibration run.
- `calibrate` on Ollama (follows from the above).
- Ollama's Anthropic-compatible and OpenAI-compatible endpoints as the transport (open
  question 2 says why the native one is proposed).
- Running Ollama in CI. CI stays offline: unit tests use `httpx.MockTransport`.
- Any change to the cases, graders, pass rule for judged runs, or the MCP server.
- Docker or compose files for Ollama (the cloud-as-code step owns containers).

## Inputs & outputs
Command (example; the model name is a placeholder until open question 1 is answered):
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
| `effort` | not sent; recorded in metadata as "n/a (ollama)" |
| `output_schema` | `format` (only used by a judge; out of scope unless question 4 changes it) |

Response mapping (Ollama → `ModelResponse`):
- `message.content` → one `text` block, when it is not empty.
- Each `message.tool_calls[i]` → a `tool_use` block. Ollama gives no call ids, so the client
  assigns `ollama-<turn>-<i>`, which is deterministic. Arguments are kept exactly as received:
  the server's strict schemas, not the client, decide whether they are valid.
- `message.thinking`, if present, → a `thinking` block. It is kept in the transcript and not
  sent back (open question 5).
- `stop_reason`: `tool_use` if there are tool calls; otherwise `max_tokens` when
  `done_reason == "length"`; otherwise `end_turn`.
- `input_tokens` / `output_tokens` ← `prompt_eval_count` / `eval_count` (0 when absent).

Errors: a non-2xx response or a transport error raises a new `EvalModelError` (a subclass of
`EvalError`), naming the status and
Ollama's `error` text. It never retries silently. A timeout names `--request-timeout`.

## Acceptance criteria
- [ ] **Conversion, request.** Given the spec 002 runner's second-turn request (system, user
  question, assistant text plus one `price_contract` `tool_use`, a user `tool_result`), when the
  client builds the Ollama body, then it equals a committed fixture exactly: one system, one user,
  one assistant with one `tool_calls` entry, one `tool` message; tools in function form;
  `stream: false`; `options.num_predict` = `max_tokens`; no `effort` key.
- [ ] **Conversion, response.** Given a recorded `/api/chat` response with two tool calls and
  empty content, then `ModelResponse` has `stop_reason="tool_use"`, two `tool_use` blocks with ids
  `ollama-1-0` and `ollama-1-1`, the arguments unchanged, and the token counts from
  `prompt_eval_count`/`eval_count`. Given `done_reason: "length"` and no tool calls, then
  `stop_reason="max_tokens"`.
- [ ] **End to end with a fake Ollama.** Given `httpx.MockTransport` playing Ollama (one tool call,
  then a final answer quoting £460.55) and the fixture pricer, when one case runs with
  `--provider ollama --no-judge`, then the transcript holds the real `price_contract` result, the
  traceability grader passes, and the case passes on the deterministic-only rule.
- [ ] **Errors.** HTTP 404 `{"error": "model 'x' not found"}` → `EvalModelError` containing that
  text; a connection error and a timeout each give a clear message and exit 1 through the CLI.
- [ ] **Preflight.** Unreachable server, model not pulled, and a model without tool capability
  each stop the run before the pricer check and before any case runs, with the fix named.
- [ ] **`--no-judge`.** No judge request is made (the fake judge client asserts it is never
  called). `summary.md` says "judge: none (deterministic-only)", and its pass rate heading says
  "deterministic-only pass rate". A judged run's report is unchanged, byte for byte, on the
  existing report fixtures.
- [ ] **Bedrock unchanged.** All spec 002 tests pass unmodified; `--provider` defaults to
  `bedrock`.
- [ ] **No `[evals]` needed locally.** With `anthropic` unimportable (the existing
  import-isolation test pattern), `run --provider ollama --no-judge` gets past argument parsing
  and preflight. The same run with `--provider bedrock` still exits 1, naming the extra.
- [ ] **Metadata.** `summary.md` of an Ollama run names the provider, the Ollama version, the
  model digest, the options sent, and "cost: none (local)".
- [ ] **Integration (manual, `-m ollama`, not in CI).** Against a real Ollama, the jar pricer and
  the owner's chosen model, the smoke subset (`--only`, one case per category) runs to a
  `summary.md`. The result is committed under `evals/reports/` as a **local smoke result**, not a
  baseline, with the hardware and the wall-clock time.
- [ ] Merge gate: `ruff check`, `ruff format --check`, `mypy` and `pytest` green with no network;
  README, CHANGELOG, PROGRESS and DEVELOPMENT-LOG updated.

## Open questions (owner)
1. **Which local model, given this machine?** I could not read the hardware from here. Tool
   calling needs a model trained for it, and on a laptop without a usable GPU even a ~4B model is
   slow: 42 cases × several turns could take hours. Proposal: a small tool-calling model that fits
   comfortably in RAM (a 4B-8B instruct model with tool support), and the smoke subset of 6 cases
   first. How much RAM does the machine have, and is there a GPU Ollama can use?
2. **Transport: native `/api/chat` (proposed) or Ollama's Anthropic-compatible endpoint?** The
   compatible endpoint would let the existing `anthropic` client talk to Ollama with almost no
   conversion code, but it would tie local runs to the `[evals]` extra and to a compatibility
   layer whose coverage (thinking, structured output, effort) would need probing. The native
   endpoint costs about 150 lines of conversion code, with explicit tests and no new dependency.
   Step 0 would probe whichever is chosen against a real Ollama before any code.
3. **Sampling options.** The Claude models reject sampling parameters, so spec 002 sends none.
   Local models accept them. Options: (a) send none and use Ollama's defaults, recording them
   (comparable in spirit to the Bedrock runs); (b) `temperature: 0` and a fixed `seed`, for
   repeatable local runs. Proposal: (b), because repeatability is the point of a free development
   loop, with the options recorded in `summary.md`.
4. **A local judge?** Proposed out of scope: an uncalibrated judge's scores would look like
   evidence and not be. The alternative is `--judge-provider ollama`, gated on its own passing
   `calibrate` run, which brings `calibrate` on Ollama into scope.
5. **Thinking output.** Some local models return `thinking`. Proposal: keep it in the transcript
   for debugging, but do not send it back on the next turn (Ollama's history format takes text
   and tool calls), and do not grade it. The traceability grader already reads only the final text.
