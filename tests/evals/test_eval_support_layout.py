"""Spec 006 "helpers moved": `Router`, `route_httpx` and `AWS_VARS` live in `ollama_support`, so
no test module has to import them from the spec 003 CLI test.

Imported inside the test so that, before the move, it fails on its own.
"""


def test_ollama_support_exposes_router_route_httpx_and_aws_vars() -> None:
    from ollama_support import AWS_VARS, Router, route_httpx

    assert isinstance(Router, type)
    assert callable(route_httpx)
    assert AWS_VARS
