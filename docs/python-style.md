# Python style

AGENTS.md rules come first. Ruff formats and lints (line length 100, rules E F W I UP B D,
Google docstrings): `ruff check --fix . && ruff format .`. mypy in strict mode. Python ≥ 3.12.
Adapted from the pricer repository's data-prep guide.

## Structure
- Package in `src/weather_pricer_mcp/`: `server` (MCP app and transports), `tools` (one
  function per tool), `client` (HTTP to the pricer), `schemas` (pydantic models of the pricer's
  JSON), `config`.
- Only the entry point (`__main__.py` / the console script) reads the environment, prints or
  exits. Library functions return values or raise.
- Module-private helpers start with `_`. Constants are `UPPER_CASE`, with a comment naming the
  spec or ADR when they encode a rule.

## Types and values
- Type hints everywhere; mypy strict passes. Built-in generics and `X | None`.
- Data crossing a boundary (pricer JSON, tool input and output) is a pydantic model with
  `extra="forbid"` and frozen; internal value types are `@dataclass(frozen=True)`.
- Units in names, matching the pricer: `strike_hdd_deg_c` in Python, `strikeHddDegC` on the wire
  (pydantic aliases). Dates are `datetime.date`.
- External services sit behind a `Protocol` (e.g. `PricerApi`) so tests pass a fake.
- `Any` only at untyped third-party boundaries.

## Errors
- Raise a subclass of `PricerMcpError`; the message names the field, value or endpoint, and keeps
  the pricer's own message when there is one.
- Never return partial or made-up numbers in place of an error.

## Docs
- Google-style docstrings on every public module, class and function. Tool docstrings are what
  the model reads: say what the tool does, its units, and when to use it.

## Tests
- pytest only; plain functions and fixtures. Unit tests never touch the network: the pricer is a
  fake (a `Protocol` implementation or `httpx.MockTransport`).
- Names: `test_<unit>_<condition>_<result>`. `pytest.mark.parametrize` for tables.
- `pytest.raises(..., match=...)` checks the message names the thing at fault.
- Integration tests are marked `integration` and skipped unless the pricer is reachable.

## Dependencies
- Declared in `pyproject.toml` with a minimum version and a comment saying why; a new one needs a
  reason in the PR.
