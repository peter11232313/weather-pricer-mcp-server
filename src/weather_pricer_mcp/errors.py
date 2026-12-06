"""Errors raised by the client and the tools (spec 001)."""


class PricerMcpError(Exception):
    """Base of this package's errors."""


class PricerError(PricerMcpError):
    """The pricer answered with an error body ``{"error", "message"}``.

    Attributes:
        status: HTTP status code.
        error: The pricer's error code, e.g. ``invalid_request``.
        message: The pricer's message, unchanged.
    """

    def __init__(self, status: int, error: str, message: str) -> None:
        """Creates the error.

        Args:
            status: HTTP status code.
            error: The pricer's error code.
            message: The pricer's message.
        """
        raise NotImplementedError


class PricerUnavailable(PricerMcpError):
    """The pricer could not be reached or did not answer in time.

    Attributes:
        url: The pricer's base URL.
        endpoint: The endpoint called, e.g. ``POST /price``.
        reason: What went wrong, e.g. ``timed out after 60 s``.
    """

    def __init__(self, url: str, endpoint: str, reason: str) -> None:
        """Creates the error.

        Args:
            url: The pricer's base URL.
            endpoint: The endpoint called.
            reason: What went wrong.
        """
        raise NotImplementedError


class PricerResponseInvalid(PricerMcpError):
    """A 200 response did not match the expected schema (API drift)."""


class InvalidToolArguments(PricerMcpError):
    """A tool was called with arguments that cannot form a pricer request."""
