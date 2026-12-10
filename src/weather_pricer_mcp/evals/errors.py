"""Errors raised by the eval harness (spec 002)."""

from weather_pricer_mcp.errors import PricerMcpError


class EvalError(PricerMcpError):
    """Base of the eval harness's errors."""


class CaseFileError(EvalError):
    """The case file is missing or holds an invalid case; the message names the case or line."""


class EvalConfigError(EvalError):
    """The run cannot start: missing region, credentials, price table, or a bad option."""


class CalibrationFileError(EvalError):
    """The calibration file is missing or holds an invalid entry; the message names the line."""


class EvalModelError(EvalError):
    """A model request failed: an HTTP error, a lost connection or a timeout (spec 003).

    The message keeps the provider's own error text. The runner records it as the run's
    ``model_error``; it is never retried silently.
    """
