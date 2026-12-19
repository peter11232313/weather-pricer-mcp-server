"""The MCP server: registers the tools and rejects unknown arguments (spec 001)."""

import functools
import time
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from weather_pricer_mcp import telemetry
from weather_pricer_mcp.client import PricerApi
from weather_pricer_mcp.errors import PricerMcpError
from weather_pricer_mcp.retrieval.passages import DocsSearch
from weather_pricer_mcp.tools import DocsTools, PricerTools

INSTRUCTIONS = (
    "Tools for a weather-derivatives pricer (HDD contracts on ERA5 temperatures). Start with "
    "list_cities to choose a city and a season window inside its data. Every number comes from "
    "the pricer: quote it as returned and never estimate a price yourself. Use describe_methods "
    "to explain the methods and the backtest measures."
)

DOCS_INSTRUCTIONS = (
    " Use search_docs for why and how questions about the pricer's design: it returns passages "
    "from the pricer's documents, verbatim, with their source."
)
"""Appended to the instructions only when the server has a docs index (spec 005), so a server
without one sends exactly the instructions it always did."""


class _StrictMCPServer(MCPServer):
    """`MCPServer` that rejects unknown tool arguments instead of silently ignoring them.

    mcp 2.x ignores arguments that are not in a tool's schema (DEVELOPMENT-LOG 1.4), so a
    misspelt optional argument would silently fall back to its default. This reads the tool's
    schema through the SDK's tool manager, a private attribute: ``mcp>=2.3,<3`` pins it and a test
    covers it.
    """

    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> Any:  # noqa: D102 - same contract as MCPServer.call_tool
        # Spec 009: every call's duration, over stdio, HTTP or in-process. The tools/call span
        # itself comes from the mcp SDK's built-in OpenTelemetry middleware.
        started = time.perf_counter()
        attributes = {
            **telemetry.eval_attributes(),
            telemetry.GEN_AI_TOOL_NAME: telemetry.tool_name(name),
        }
        try:
            return await self._strict_call_tool(name, arguments, context)
        except Exception:
            attributes[telemetry.ERROR_TYPE] = telemetry.ERROR_TOOL
            raise
        finally:
            telemetry.mcp_duration.record(time.perf_counter() - started, attributes)

    async def _strict_call_tool(self, name: str, arguments: dict[str, Any], context: Any) -> Any:
        tool = self._tool_manager.get_tool(name)
        if tool is not None:
            allowed = set(tool.parameters.get("properties", {}))
            unknown = sorted(set(arguments) - allowed)
            if unknown:
                raise ToolError(
                    f"unknown argument(s) for {name}: {', '.join(unknown)}; "
                    f"allowed: {', '.join(sorted(allowed)) or '(none)'}"
                )
        return await super().call_tool(name, arguments, context)


def _as_tool_errors[**P, R](fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Re-raises this package's errors as `ToolError`, so the client sees their message."""

    @functools.wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await fn(*args, **kwargs)
        except PricerMcpError as e:
            raise ToolError(str(e)) from e

    return wrapper


def build_server(api: PricerApi, docs: DocsSearch | None = None) -> MCPServer:
    """Builds the server with the four tools bound to ``api``, and ``search_docs`` with ``docs``.

    Args:
        api: The pricer (real or fake).
        docs: The docs index (spec 005); None serves exactly the four pricer tools.

    Returns:
        The server, ready to run over stdio or streamable HTTP.
    """
    tools = PricerTools(api)
    instructions = INSTRUCTIONS if docs is None else INSTRUCTIONS + DOCS_INSTRUCTIONS
    server = _StrictMCPServer(name="weather-pricer", instructions=instructions)
    for fn in (tools.list_cities, tools.price_contract, tools.run_backtest, tools.describe_methods):
        server.add_tool(_as_tool_errors(fn), name=fn.__name__)
    if docs is not None:
        search_docs = DocsTools(docs).search_docs
        server.add_tool(_as_tool_errors(search_docs), name=search_docs.__name__)
    return server
