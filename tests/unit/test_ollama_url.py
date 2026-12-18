"""Spec 008 "`OLLAMA_HOST=\":port\"`": a bare value with an empty host gets ``127.0.0.1``, as in
Ollama's own client; the other `ollama_url` rules are unchanged."""

import pytest

from weather_pricer_mcp.ollama_url import ollama_url


@pytest.mark.parametrize(
    ("ollama_host", "expected"),
    [
        (":11434", "http://127.0.0.1:11434"),
        (":8080", "http://127.0.0.1:8080"),
    ],
)
def test_ollama_url_ollama_host_with_empty_host_gets_127_0_0_1(
    ollama_host: str, expected: str
) -> None:
    assert ollama_url(None, {"OLLAMA_HOST": ollama_host}) == expected


@pytest.mark.parametrize(
    ("ollama_host", "expected"),
    [
        ("localhost", "http://localhost:11434"),
        ("0.0.0.0:11434", "http://127.0.0.1:11434"),
        ("0.0.0.0", "http://127.0.0.1:11434"),
        ("ollama.box:8080", "http://ollama.box:8080"),
        ("https://ollama.box", "https://ollama.box"),
        ("http://ollama.box:9000/", "http://ollama.box:9000"),
    ],
)
def test_ollama_url_other_ollama_host_forms_are_unchanged(ollama_host: str, expected: str) -> None:
    assert ollama_url(None, {"OLLAMA_HOST": ollama_host}) == expected


def test_ollama_url_flag_with_empty_host_gets_127_0_0_1() -> None:
    assert ollama_url(":11434", {}) == "http://127.0.0.1:11434"
