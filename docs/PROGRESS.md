# Progress

_Last updated: 2026-12-07_

## Done
- Repository created (private) and scaffolded: working rules (AGENTS.md, CLAUDE.md, Python
  style), Claude Code skill and agents, package skeleton, CI (ruff, mypy, pytest).

- **Spec 001 — MCP server**: on branch `feat/001-mcp-server`.
  - Four tools over the pricer (mcp 2.x `MCPServer`), strict schemas, async httpx client, `ToolError`
    messages, unknown-argument rejection, stdio and HTTP.
  - 179 unit tests (real recorded fixtures; every number checked bit for bit) and 2 integration
    tests passing against the pricer jar; ruff, mypy strict clean.

## Next
1. Spec 001 wrap-up: the owner's manual check in Claude Desktop or Claude Code (AC10, transcript
   to `docs/transcripts/`), code review, PR.
2. Evaluation set (step 2 of the AI portfolio plan).

## Open questions
- None yet.
