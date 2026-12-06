"""The MCP tools: thin, typed wrappers that pass the pricer's numbers through unchanged."""

from weather_pricer_mcp.client import PricerApi


class PricerTools:
    """The four tools of spec 001, bound to a `PricerApi`."""

    def __init__(self, api: PricerApi) -> None:
        """Creates the tools.

        Args:
            api: The pricer (real or fake).
        """
        raise NotImplementedError
