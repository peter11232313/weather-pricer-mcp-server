"""Spec 006 "helpers moved": no test module imports from another ``test_*`` module; shared
helpers live in support modules."""

import ast
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parents[1]


def _test_module_imports(source: str) -> list[int]:
    """Lines whose import names a ``test_*`` module at any depth, or relative (final review)."""
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            # ``from . import test_x`` names the module in its aliases.
            modules = [base] + ([f"{base}.{a.name}" for a in node.names] if node.level else [])
        else:
            continue
        if any(part.startswith("test_") for m in modules for part in m.split(".")):
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize(
    "source",
    [
        "from test_eval_ollama_cli import Router",
        "import test_x",
        "import os, test_x",
        "from evals.test_eval_ollama_cli import Router",
        "import agent.test_agent_cli",
        "from .test_x import y",
        "from . import test_x",
    ],
)
def test_cross_test_import_detector_catches_each_form(source: str) -> None:
    assert _test_module_imports(source) == [1]


def test_cross_test_import_detector_passes_support_modules() -> None:
    source = "from ollama_support import Router\nfrom retrieval.index_support import x\n"
    assert _test_module_imports(source) == []


def test_test_modules_no_line_imports_another_test_module() -> None:
    offending = [
        f"{path.relative_to(_TESTS)}:{line}"
        for path in sorted(_TESTS.rglob("*.py"))
        for line in _test_module_imports(path.read_text(encoding="utf-8"))
    ]

    assert offending == [], offending
