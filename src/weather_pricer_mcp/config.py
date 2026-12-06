"""Settings read from the environment (spec 001)."""

from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_PRICER_URL = "http://127.0.0.1:8080"


@dataclass(frozen=True)
class Settings:
    """Where the pricer is and how long each endpoint may take.

    Attributes:
        pricer_url: Base URL of the pricer, without a trailing slash.
        cities_timeout_s: Timeout for GET /cities, seconds.
        price_timeout_s: Timeout for POST /price, seconds.
        backtest_timeout_s: Timeout for POST /backtest, seconds.
    """

    pricer_url: str = DEFAULT_PRICER_URL
    cities_timeout_s: float = 10.0
    price_timeout_s: float = 60.0
    backtest_timeout_s: float = 120.0

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        """Builds settings from environment variables (``PRICER_URL``).

        Args:
            env: The environment, e.g. ``os.environ``.

        Returns:
            The settings.

        Raises:
            ValueError: If ``PRICER_URL`` is not an http or https URL.
        """
        raise NotImplementedError
