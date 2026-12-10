# Progress

_Last updated: 2026-12-10_

## Done
- Repository created (private) and scaffolded: working rules (AGENTS.md, CLAUDE.md, Python
  style), Claude Code skill and agents, package skeleton, CI (ruff, mypy, pytest).
- **Spec 001 — MCP server** (merged, PR #1): four tools over the pricer, strict schemas, unknown
  arguments rejected, stdio and HTTP. AC10 (owner's manual check in Claude Desktop or Claude
  Code) still open.
- **Spec 002 — evaluation set** (merged, PR #2; offline-complete):
  - harness: case model, number-traceability, trajectory, mention and refusal graders, Opus 5.5
    judge with structured output, Bedrock client (`AsyncAnthropicBedrockMantle`), runner over the
    in-process MCP server, report with repeats, latency and a cost estimate;
  - 42 cases (7 per category), checked against the pricer jar;
  - amendment A: judge calibration on 10 fixed answers (`evals/calibration.jsonl`) and a
    `calibrate` command; the live baseline is deferred to the paid phase;
  - owner's scores in `evals/calibration.jsonl` (2026-12-09): the four wrong-on-purpose answers
    (cal-02, 03, 05, 07) 1, the rest 4;
  - quant review and code review PASS on the harness; all tests green.
- **Spec 003 — local model backend** (merged, PR #5):
  - `OllamaModelClient` over Ollama's native `/api/chat` (httpx, no new dependency), preflight,
    `--provider ollama`, `--no-judge` (deterministic-only pass rule, any provider), `--seed`,
    `--num-ctx`, `--request-timeout`, `--ollama-url`; report metadata and "cost: none (local)";
  - step 0 probe and amendment A (num_ctx 32768, timeout 1800 s, digest from `/api/tags`);
  - Ollama 0.40.21 and `qwen3.5:4b` on D: (`OLLAMA_MODELS=D:\ollama-models`);
  - smoke result committed (`evals/reports/2026-12-10-ollama-smoke/`): 2/6 in both runs; the same
    seed did not give identical runs (3 of 6 answers differed), and the spec now says so;
  - 561 tests; two code review rounds PASS, their SHOULDs taken.

## Next (free-first order, DEVELOPMENT-LOG 3.12)
1. Spec 004 (LangGraph agent) drafted (`docs/specs/004-langgraph-agent.md`, branch
   `docs/004-agent-spec`): waiting on the owner's answers to its 4 open questions. Retrieval is
   spec 005; Dify is deferred (DEVELOPMENT-LOG 5.1).
2. Grader follow-up (small spec): numbers derived from tool values (e.g. "34 years" from the
   date range) fail traceability; decide whether to exempt simple date spans.
3. Runner follow-up: `run_case` would crash on string tool arguments (not sent by Ollama today).
   Also: `OLLAMA_HOST=":11434"` is not read as localhost (Ollama's client accepts it).
4. Agent (spec 004), then retrieval (spec 005, LlamaIndex), against the local model; Dify
   deferred.
5. Observability (OpenTelemetry, local Grafana).
6. Cloud as code (Dockerfile, Terraform for ECS and Bedrock), validated and planned only.
7. Paid phase: AWS and Bedrock access, prices in `evals/prices.toml`, `calibrate`, smoke run,
   baselines for the plain model and the agent, a short deployment, then destroy.
8. Spec 001 AC10 (manual check, transcript to `docs/transcripts/`).
9. Pricer repo follow-up: the σ_U "±£60-70" figure in its README, PROGRESS and DEVELOPMENT-LOG
   should read "roughly £450 to £680" for the Nov-Mar 2024 call, strike 1,800.

## Open questions
- Spec 004's four (agent design, LangChain or not, Ollama `format`, comparison budget).
