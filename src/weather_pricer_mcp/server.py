"""The MCP server: registers the tools and rejects unknown arguments (spec 001)."""

from mcp.server.mcpserver import MCPServer

from weather_pricer_mcp.client import PricerApi


def build_server(api: PricerApi) -> MCPServer:
    """Builds the server with the four tools bound to ``api``.

    Args:
        api: The pricer (real or fake).

    Returns:
        The server, ready to run over stdio or streamable HTTP.
    """
    raise NotImplementedError
