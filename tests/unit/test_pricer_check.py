"""Spec 006 "pricer check moved": `check_pricer_and_read_methods` lives in
`weather_pricer_mcp.pricer_check`; the evals CLI re-exports it and the agent CLI no longer imports
the evals CLI.

The new module is imported inside each test so that, before it exists, each test fails on its own.
"""

import ast
from pathlib import Path

import pytest

import weather_pricer_mcp

_AGENT_MAIN = Path(weather_pricer_mcp.__file__).parent / "agent" / "__main__.py"
_EVALS_MAIN = "weather_pricer_mcp.evals.__main__"


def test_pricer_check_function_lives_in_its_own_module_with_its_docstring() -> None:
    from weather_pricer_mcp import pricer_check

    function = pricer_check.check_pricer_and_read_methods

    assert function.__module__ == "weather_pricer_mcp.pricer_check"
    assert (function.__doc__ or "").startswith("Checks the pricer answers")


def test_evals_main_pricer_check_is_the_same_object_as_the_new_module() -> None:
    from weather_pricer_mcp import pricer_check
    from weather_pricer_mcp.evals import __main__ as evals_main

    assert evals_main.check_pricer_and_read_methods is pricer_check.check_pricer_and_read_methods


def _imported_modules(source: str, package: str) -> set[str]:
    """Every module an import in ``source`` names, made absolute; ``from X import Y`` adds X.Y."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                base = ".".join(parts[: len(parts) - node.level + 1])
                module = f"{base}.{node.module}" if node.module else base
            else:
                module = node.module or ""
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names


def test_agent_main_source_imports_nothing_from_evals_main() -> None:
    modules = _imported_modules(_AGENT_MAIN.read_text(encoding="utf-8"), "weather_pricer_mcp.agent")

    offending = {m for m in modules if m == _EVALS_MAIN or m.startswith(f"{_EVALS_MAIN}.")}
    assert offending == set(), offending


@pytest.mark.parametrize(
    "name",
    [
        "DEFAULT_SEED",
        "DEFAULT_NUM_CTX",
        "DEFAULT_REQUEST_TIMEOUT_S",
        "OLLAMA_PREFLIGHT_TIMEOUT_S",
        "OLLAMA_EFFORT",
    ],
)
def test_evals_main_ollama_constant_is_the_same_object_as_in_evals_ollama(name: str) -> None:
    from weather_pricer_mcp.evals import __main__ as evals_main
    from weather_pricer_mcp.evals import ollama

    assert getattr(evals_main, name) is getattr(ollama, name)
