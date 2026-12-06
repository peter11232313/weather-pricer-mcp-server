# Development log — difficulties, decisions and their rationale

Formal decisions live in [`docs/decisions/`](decisions/) and the specs; this log records how we got
there. Each entry: problem → resolution, with a pointer where one exists.

## 1. Setup (2026-12-06)

| # | Question | Resolution and rationale |
| --- | --- | --- |
| 1.1 | Where does the MCP server live? | A separate Python repository calling the pricer over HTTP (ADR 0001), not a Java adapter inside the pricer: it closes the Python gap seen in AI-engineer job ads (Python in about 13 of 16), and the later steps (evals, agent, retrieval, cloud, observability) grow here. |
| 1.2 | How does `list_cities` know the cities? | A new pricer endpoint `GET /cities` (pricer spec 006 amendment F, PR #38) rather than config here, so the pricer stays the single source of truth. |
| 1.3 | `uv` is not installed on the development laptop. | `pyproject.toml` is standard PEP 621 (works with `pip install -e ".[dev]"`); CI uses `uv`. |
