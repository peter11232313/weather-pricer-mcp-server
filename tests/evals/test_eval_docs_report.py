"""Spec 005 "Runner" (report half): the docs index row and the retrieval grader row in summary.md.

Without an index the summary is byte for byte unchanged; the golden-file tests in
test_eval_no_judge.py hold that. The new API is imported inside each
test so that, before it exists, each test fails on its own.
"""

import dataclasses
from pathlib import Path

from eval_support import case_result, grader, load_prices_file, make_meta
from weather_pricer_mcp.evals.report import CaseResult, render_summary_md, summarise

PRICER_COMMIT = "0123456789abcdef0123456789abcdef01234567"
EMBED_MODEL = "nomic-embed-text"
EMBED_DIGEST = "0a109f422b47"


def _summary_lines(results: list[CaseResult], tmp_path: Path, **meta: object) -> list[str]:
    summary = summarise(results, make_meta(**meta), load_prices_file(tmp_path))
    return render_summary_md(summary).splitlines()


def _with_retrieval(result: CaseResult, passed: bool) -> CaseResult:
    reasons = [] if passed else ["no search_docs call; expected README.md"]
    return dataclasses.replace(
        result, graders=[*result.graders, grader("retrieval", passed, reasons)]
    )


def _failures_section(lines: list[str]) -> list[str]:
    start = lines.index("## Failures by grader")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    return lines[start:end]


def test_summary_md_with_docs_index_names_its_pricer_commit_and_embedding_model(
    tmp_path: Path,
) -> None:
    from weather_pricer_mcp.evals.report import DocsIndexMeta

    docs = DocsIndexMeta(
        pricer_commit=PRICER_COMMIT, embedding_model=EMBED_MODEL, embedding_digest=EMBED_DIGEST
    )

    lines = _summary_lines([case_result("a")], tmp_path, docs_index=docs)

    rows = [line for line in lines if line.startswith("| Docs index |")]
    assert len(rows) == 1
    assert PRICER_COMMIT in rows[0]
    assert EMBED_MODEL in rows[0]


def test_summary_md_without_docs_index_has_no_docs_row_and_no_retrieval_row(
    tmp_path: Path,
) -> None:
    lines = _summary_lines([case_result("a")], tmp_path, docs_index=None)

    assert not any("Docs index" in line for line in lines)
    assert not any(line.startswith("| retrieval |") for line in lines)


def test_summary_md_retrieval_failures_row_only_when_a_result_has_that_grader(
    tmp_path: Path,
) -> None:
    results = [
        _with_retrieval(case_result("doc-1", "docs", passed=False), passed=False),
        _with_retrieval(case_result("doc-2", "docs"), passed=True),
        case_result("num-1"),
    ]

    section = _failures_section(_summary_lines(results, tmp_path))

    assert "| retrieval | 1 |" in section
