"""Spec 002 decision 3 and the plan: only `evals.bedrock` imports `anthropic`; the MCP server
never needs the optional `[evals]` extra. Checked in a fresh interpreter so other tests' imports
cannot hide a leak.
"""

import subprocess
import sys

import pytest

NO_ANTHROPIC_MODULES = [
    "weather_pricer_mcp.evals",
    "weather_pricer_mcp.evals.errors",
    "weather_pricer_mcp.evals.cases",
    "weather_pricer_mcp.evals.model",
    "weather_pricer_mcp.evals.transcript",
    "weather_pricer_mcp.evals.numbers",
    "weather_pricer_mcp.evals.graders",
    "weather_pricer_mcp.evals.judge",
    "weather_pricer_mcp.evals.runner",
    "weather_pricer_mcp.evals.report",
    "weather_pricer_mcp.evals.__main__",
]


def _imports_after(module: str) -> set[str]:
    code = (
        "import importlib, sys\n"
        f"importlib.import_module({module!r})\n"
        "print('\\n'.join(sorted(sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr
    return set(done.stdout.split())


@pytest.mark.parametrize("module", NO_ANTHROPIC_MODULES)
def test_evals_module_imports_without_anthropic(module: str) -> None:
    loaded = _imports_after(module)

    assert module in loaded
    assert "anthropic" not in loaded
    # httpx2 is not checked: the mcp package itself depends on it (owner OK, 2026-12-08).


def test_bedrock_module_is_the_one_that_imports_anthropic() -> None:
    assert "anthropic" in _imports_after("weather_pricer_mcp.evals.bedrock")
