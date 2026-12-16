"""Spec 006 "helpers moved": no test module imports from another ``test_*`` module; shared
helpers live in support modules."""

import re
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
# Anchored at a line start, so this pattern's own line does not match.
_CROSS_TEST_IMPORT = re.compile(r"^\s*(from|import)\s+test_", re.MULTILINE)


def test_test_modules_no_line_imports_another_test_module() -> None:
    offending = [
        f"{path.relative_to(_TESTS)}:{source.count(chr(10), 0, match.start()) + 1}"
        for path in sorted(_TESTS.rglob("*.py"))
        for source in [path.read_text(encoding="utf-8")]
        for match in _CROSS_TEST_IMPORT.finditer(source)
    ]

    assert offending == [], offending
