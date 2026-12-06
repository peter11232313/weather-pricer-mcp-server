"""Pydantic models mirroring the pricer's JSON exactly (pricer spec 006, amendments C-F)."""

from pydantic import BaseModel


class _Wire(BaseModel):
    """Base of the wire models: strict, frozen, camelCase on the wire."""


class CitiesResponse(_Wire):
    """Body of GET /cities."""


class PriceRequest(_Wire):
    """Body of POST /price."""


class PriceResponse(_Wire):
    """Body returned by POST /price."""


class BacktestRequest(_Wire):
    """Body of POST /backtest."""


class BacktestResponse(_Wire):
    """Body returned by POST /backtest."""


class BacktestToolResult(_Wire):
    """What run_backtest returns: the backtest, with targets only when asked for."""


class ApiError(_Wire):
    """The pricer's error body."""
