"""The Ollama server URL, shared by the eval runner, the server and the retrieval commands.

Moved out of the evals CLI (spec 005), so production code does not import the test harness.
"""

from collections.abc import Mapping

import httpx

DEFAULT_OLLAMA_URL = "http://localhost:11434"
OLLAMA_DEFAULT_PORT = 11434


def ollama_url(flag: str | None, env: Mapping[str, str]) -> str:
    """The Ollama server URL: the flag, else ``OLLAMA_HOST``, else the default.

    ``OLLAMA_HOST`` is also the server's bind address, so it may lack a scheme or a port, or be
    ``0.0.0.0``, which is not a usable client address. As in Ollama's own client, a value without
    a scheme gets ``http://`` and, without a port, 11434; without a host (``:11434``), it gets
    ``127.0.0.1`` (spec 008). A URL with an explicit scheme keeps its port (or the scheme's
    default), since it may point at a proxy.

    Args:
        flag: ``--ollama-url``, or None.
        env: The environment.

    Returns:
        A URL such as ``http://localhost:11434``, without a trailing slash.
    """
    raw = flag or env.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL
    bare = "://" not in raw
    url = httpx.URL(f"http://{raw}" if bare else raw)
    if bare and url.port is None:
        url = url.copy_with(port=OLLAMA_DEFAULT_PORT)
    if bare and not url.host:
        url = url.copy_with(host="127.0.0.1")
    if url.host == "0.0.0.0":
        url = url.copy_with(host="127.0.0.1")
    return str(url).rstrip("/")
