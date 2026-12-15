"""Spec 005 retrieval tests: no network, and the eval test helpers importable.

The autouse ``no_network`` guard blocks every non-loopback connection for this directory, so a
LlamaIndex default that reaches out (an OpenAI fallback, an nltk or tiktoken download, a real
Ollama) fails the test instead of passing on a machine that happens to be online. It is package
scoped so that module-scoped index fixtures are built under it too. tests/evals/ is put on the path
as tests/agent/conftest.py does, for `eval_support`.
"""

import socket
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

_EVALS_TESTS = str(Path(__file__).resolve().parents[1] / "evals")
if _EVALS_TESTS not in sys.path:
    sys.path.insert(0, _EVALS_TESTS)

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class NetworkBlocked(RuntimeError):
    """A test under tests/retrieval/ tried to reach a non-loopback host."""


def _host(address: Any) -> str | None:
    if isinstance(address, tuple) and address and isinstance(address[0], str):
        return address[0]
    return None  # AF_UNIX paths and the like: local by construction


def _check(address: Any) -> None:
    host = _host(address)
    if host is not None and host not in _LOOPBACK:
        raise NetworkBlocked(f"network blocked in tests/retrieval: connect to {address!r}")


@pytest.fixture(scope="package", autouse=True)
def no_network() -> Iterator[None]:
    """Blocks connections and name lookups for any host but loopback."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def connect(self: socket.socket, address: Any) -> None:
        _check(address)
        real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        _check(address)
        return real_connect_ex(self, address)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(host, bytes):
            host = host.decode()
        if host is not None and host not in _LOOPBACK:
            raise NetworkBlocked(f"network blocked in tests/retrieval: lookup of {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket.socket, "connect", connect)
        mp.setattr(socket.socket, "connect_ex", connect_ex)
        mp.setattr(socket, "getaddrinfo", getaddrinfo)
        yield
