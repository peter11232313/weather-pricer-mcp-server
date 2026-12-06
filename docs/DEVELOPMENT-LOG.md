# Development log — difficulties, decisions and their rationale

Formal decisions live in [`docs/decisions/`](decisions/) and the specs; this log records how we got
there. Each entry: problem → resolution, with a pointer where one exists.

## 1. Setup (2026-12-06)

| # | Question | Resolution and rationale |
| --- | --- | --- |
| 1.1 | Where does the MCP server live? | A separate Python repository calling the pricer over HTTP (ADR 0001), not a Java adapter inside the pricer: it closes the Python gap seen in AI-engineer job ads (Python in about 13 of 16), and the later steps (evals, agent, retrieval, cloud, observability) grow here. |
| 1.2 | How does `list_cities` know the cities? | A new pricer endpoint `GET /cities` (pricer spec 006 amendment F, PR #38) rather than config here, so the pricer stays the single source of truth. |
| 1.3 | `uv` is not installed on the development laptop. | `pyproject.toml` is standard PEP 621 (works with `pip install -e ".[dev]"`); CI uses `uv`. |
| 1.4 | Spec and plan assumed the MCP SDK 1.x (`FastMCP`), but 2.3.0 is current and renames it `MCPServer`. | Owner: use 2.x. Probed before writing tests: structured output keeps camelCase aliases; a plain exception loses its message ("Error executing tool X"), so pricer errors are `ToolError`; unknown arguments are silently ignored, so a `call_tool` override rejects them (it reads the private `_tool_manager`, a version risk pinned by `mcp>=2.3,<3` and a test). |

## 2. Spec 001 — MCP server (2026-12-06 to 2026-12-07)

| # | Question | Resolution and rationale |
| --- | --- | --- |
| 2.1 | How to test against the pricer without running it? | Real responses recorded once (`scripts/record_fixtures.py`, 10 cases including 400/404/405/422) and committed as fixtures; unit tests use `httpx.MockTransport` or a fake `PricerApi`. The integration test (marked) checks the live pricer. |
| 2.2 | How to prove the numbers are untouched? | A walker compares every numeric path of each tool result with the pricer's body by `float.hex`, including the MCP `structuredContent`. |
| 2.3 | A misspelt argument would silently fall back to its default. | `call_tool` override rejects unknown arguments by name (see 1.4). |
| 2.4 | mypy flagged a new test that assigns to a frozen model on purpose. | A targeted `# type: ignore[misc]` with a comment; the test's behaviour is unchanged. |
| 2.5 | Example configs: backslashes in Windows paths broke the JSON when written from a shell heredoc. | Forward-slash paths, which Windows accepts; both files are parsed in the docs check. |
| 2.6 | Review round 1: code-reviewer PASS (two SHOULDs: a bad month and other httpx errors reached the model without a reason; fixed, with a new session test); quant-reviewer BLOCKED on `methods.md`. | Quant found no wrong formula or field, but two missing caveats would let the model overstate OU: the variance ratio is near 1 in-sample by construction once σ_U > 0, and σ_U's own uncertainty (about ±£60–70 on London Nov–Mar) dwarfs the Monte Carlo SE. Added both, plus the SHOULDs (January trend gap, cap and long side, never average methods, burn's assumption, skewness and slope significance, coverage yardsticks incl. OU under σ_U). The pricer README's "90% is the right yardstick only for OU" now needs the same qualification: noted for the pricer repo. |
