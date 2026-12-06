# Changelog

## Unreleased

### Added
- MCP server (spec 001): tools `list_cities`, `price_contract`, `run_backtest` and
  `describe_methods` over the pricer's `GET /cities`, `POST /price` and `POST /backtest`; strict
  pydantic schemas mirroring the pricer's JSON; pricer errors kept verbatim; unknown arguments
  rejected; stdio and streamable HTTP (`weather-pricer-mcp`). mcp 2.x, httpx, pydantic.
- Repository scaffold: working rules, Python style guide, ADR 0001, Claude Code skill and agents,
  package skeleton, CI (ruff, mypy, pytest).
