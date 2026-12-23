# Progress

_Last updated: 2026-12-23_

## Done
One entry per merged spec; details are in the spec, CHANGELOG and DEVELOPMENT-LOG.
- **Setup:** repository scaffolded with working rules, skill, agents and CI; public since
  2026-12-11.
- **001 MCP server** (PR #1): four tools over the pricer, stdio and HTTP. AC10 (manual check) open.
- **002 evaluation set** (PR #2): 42 cases, graders, judge and calibration (owner's scores in,
  2026-12-09). The live baseline waits for the paid phase.
- **003 local model backend** (PR #5): `--provider ollama`, `--no-judge`. Smoke: plain 2/6 twice.
- **004 LangGraph agent** (PR #8): plan, act, guard. Smoke: agent 6/6 twice, plain 2/6.
- **005 retrieval** (PR #10): `search_docs`, 8 `docs` cases. Smoke: 0/8 without it, 6/8 with.
- **006 spec 004 cleanups** (PR #12): `pricer_check` module, clearer guard message.
- **007 date spans in traceability** (PR #14): grader version 3.
- **008 runner robustness** (PR #16): string tool arguments, `OLLAMA_HOST=":port"`.
- **009 observability** (PR #18): OpenTelemetry and a local Grafana. Smoke (2026-12-23): plain
  3/6, agent 4/6 (`docs/observability/2026-12-23-smoke/`).

Local setup: Ollama models are in `D:\ollama-models` (`OLLAMA_MODELS`); Docker's data is on D: too
(C: is full).

## Next (free-first order, DEVELOPMENT-LOG 3.12)
1. If the agent is ever served, move the tool loop out of `evals/` (production code should not
   depend on the test harness); `pricer_check` would then also need its own error type instead
   of `EvalConfigError`.
2. Spec 005 follow-ups: `repo_commit` does not flag a dirty pricer checkout;
   `open_docs_index` checks the model name, not its digest; `doc-season-label` is a retriever
   miss with the raw question (not tuned: the cases are the test set); the retrieval CLI imports
   `evals.cases` for `check`; run the judge on the `docs` cases in the paid phase (the smoke run
   showed answers that misread a right passage, which only the judge would catch); note in the
   next 42-case report that graders versions 1 and 2 give the same verdicts there, and which
   verdicts version 3 (date spans) changes. Dify deferred.
3. Spec 009 follow-up from its smoke run: after a guard rejection the agent can answer without
   pricing (`ex-ou-lower`, DEVELOPMENT-LOG 10.8).
4. Cloud as code (Dockerfile, Terraform for ECS and Bedrock), validated and planned only.
5. Paid phase: AWS and Bedrock access, prices in `evals/prices.toml`, `calibrate`, smoke run,
   baselines for the plain model and the agent, a short deployment, then destroy.
6. Spec 001 AC10 (manual check, transcript to `docs/transcripts/`).
7. Pricer repo follow-up: the σ_U "±£60-70" figure in its README, PROGRESS and DEVELOPMENT-LOG
   should read "roughly £450 to £680" for the Nov-Mar 2024 call, strike 1,800.
8. Since the repo is now public: check whether the pricer repo linked from the README should be
   public too (owner's call).

## Open questions
- None.
