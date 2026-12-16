"""The pricer check before a run: is the pricer up, and what does ``describe_methods`` say.

Shared by the evals and agent commands (moved from ``evals/__main__.py``, spec 006), so the
agent command does not import the evals command line.
"""

from mcp.client import Client
from mcp.types import TextContent

from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.evals.errors import EvalConfigError
from weather_pricer_mcp.server import build_server


async def check_pricer_and_read_methods(settings: Settings) -> str:
    """Checks the pricer answers (``list_cities``) and returns the methods text.

    Args:
        settings: Where the pricer is (``PRICER_URL``).

    Returns:
        The ``describe_methods`` text.

    Raises:
        EvalConfigError: The pricer is not reachable or answers with an error.
    """
    # Raised after the client closes: inside it, the MCP task group would wrap the error.
    try:
        async with Client(build_server(HttpPricerClient(settings))) as mcp:
            cities = await mcp.call_tool("list_cities", {})
            result = await mcp.call_tool("describe_methods", {})
    except Exception as e:  # noqa: BLE001 - any failure here means the run cannot start
        raise EvalConfigError(
            f"pricer check failed at PRICER_URL={settings.pricer_url}: {e}"
        ) from e
    if cities.is_error:
        text = " ".join(c.text for c in cities.content if isinstance(c, TextContent))
        raise EvalConfigError(f"pricer not usable at PRICER_URL={settings.pricer_url}: {text}")
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))
