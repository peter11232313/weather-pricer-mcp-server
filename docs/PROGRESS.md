# Progress

_Last updated: 2026-12-08_

## Done
- Repository created (private) and scaffolded: working rules (AGENTS.md, CLAUDE.md, Python
  style), Claude Code skill and agents, package skeleton, CI (ruff, mypy, pytest).
- **Spec 001 — MCP server** (merged, PR #1): four tools over the pricer, strict schemas, unknown
  arguments rejected, stdio and HTTP. AC10 (owner's manual check in Claude Desktop or Claude
  Code) still open.
- **Spec 002 — evaluation set**, on branch `feat/002-evaluation-set`:
  - harness: case model, number-traceability, trajectory, mention and refusal graders, Opus 5.5
    judge with structured output, Bedrock client (`AsyncAnthropicBedrockMantle`), runner over the
    in-process MCP server, report with repeats, latency, cost estimate and calibration;
  - 42 cases (7 per category), checked against the pricer jar;
  - quant review PASS (round 3), code review PASS; tests green except the calibration test.

## Next
1. Owner: decide the calibration design (DEVELOPMENT-LOG 3.10), then write the 10 scores.
2. Owner: AWS setup (Bedrock access to Sonnet 5.5 and Opus 5.5, profile, region, budget alert);
   fill `evals/prices.toml` from the AWS pricing page.
3. Smoke run (2 cases, 1 repeat), then the baseline (`--repeats 3`); commit its summary under
   `evals/reports/`, fill the README baseline line, tick the last two criteria, open the PR.
4. Spec 001 AC10 (manual check, transcript to `docs/transcripts/`).
5. Pricer repo follow-up: the σ_U "±£60-70" figure in its README, PROGRESS and DEVELOPMENT-LOG
   should read "roughly £450 to £680" for the Nov-Mar 2024 call, strike 1,800.

## Open questions
- Calibration: per-case `human_score` vs scored recorded answers (DEVELOPMENT-LOG 3.10).
