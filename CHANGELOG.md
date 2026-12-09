# Changelog

## Unreleased

### Changed
- CI installs the package versions pinned in `uv.lock` (`uv sync --locked`) with a pinned uv, so a
  new ruff or mypy release cannot break CI without a code change (Python floats within 3.12).

### Added
- Evaluation set (spec 002): `python -m weather_pricer_mcp.evals run` puts 42 cases to Claude
  Sonnet 5.5 on Amazon Bedrock through this server's tools and grades each answer (trajectory,
  number traceability, mentions, refusal, and an Opus 5.5 judge with structured output);
  repeats, per-category pass rates, latency, cost estimate and judge calibration in
  `summary.md`. New optional extra `[evals]` (`anthropic[bedrock]`).
- Judge calibration on fixed answers (spec 002 amendment A): `evals/calibration.jsonl` (10 drafts
  for the owner to score) and `python -m weather_pricer_mcp.evals calibrate`, which reports
  judge-owner agreement in `calibration.md` and refuses to call a model while answers are
  unscored.
- MCP server (spec 001): tools `list_cities`, `price_contract`, `run_backtest` and
  `describe_methods` over the pricer's `GET /cities`, `POST /price` and `POST /backtest`; strict
  pydantic schemas mirroring the pricer's JSON; pricer errors kept verbatim; unknown arguments
  rejected; stdio and streamable HTTP (`weather-pricer-mcp`). mcp 2.x, httpx, pydantic.
- Repository scaffold: working rules, Python style guide, ADR 0001, Claude Code skill and agents,
  package skeleton, CI (ruff, mypy, pytest).
