"""Settings read from the environment (spec 001)."""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_PRICER_URL = "http://127.0.0.1:8080"


@dataclass(frozen=True)
class Settings:
    """Where the pricer is and how long each endpoint may take.

    Timeouts apply to each phase of a call (connect, write, read), as httpx does, not to the
    whole call.

    Attributes:
        pricer_url: Base URL of the pricer, without a trailing slash.
        cities_timeout_s: Timeout for GET /cities, seconds.
        price_timeout_s: Timeout for POST /price, seconds.
        backtest_timeout_s: Timeout for POST /backtest, seconds (London Nov-Mar takes about 30 s
            from the jar).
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
            The settings; the URL defaults to ``http://127.0.0.1:8080`` and loses a trailing ``/``.

        Raises:
            ValueError: If ``PRICER_URL`` is not an http or https URL (names it and the value).
        """
        raw = env.get("PRICER_URL", DEFAULT_PRICER_URL)
        parts = urlsplit(raw)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError(f"PRICER_URL must be an http or https URL but was: {raw!r}")
        return cls(pricer_url=raw.rstrip("/"))
