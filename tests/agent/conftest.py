"""Makes the eval test helpers in tests/evals/ (`eval_support`, `ollama_support`, the spec 003
CLI test's `Router`) importable from tests/agent/, as pytest's rootdir-relative imports do for
tests/evals/ itself."""

import sys
from pathlib import Path

_EVALS_TESTS = str(Path(__file__).resolve().parents[1] / "evals")
if _EVALS_TESTS not in sys.path:
    sys.path.insert(0, _EVALS_TESTS)
