# Spec 005 — implementation plan (approved by the owner, 2026-12-15)

Working notes for the feature branch; the spec (`005-retrieval.md`) is the authority.

## Constraints found in the code
- `Case.rubric` is required: each docs case carries one.
- `ToolName` must gain `search_docs`, or `expect_tools` on docs cases is rejected.
- `ollama_preflight` rejects models without the `tools` capability, so it cannot check
  `nomic-embed-text`; the build has its own `/api/tags` digest lookup.
- `render_summary_md` hard-codes the "Failures by grader" rows: any new row is conditional, or the
  golden files break.
- `server.INSTRUCTIONS` is in every transcript's system prompt: text for `search_docs` is only
  appended when an index is given.
- mypy strict runs over `src` and `tests`: CI installs `[retrieval]` (as it does `[agent]`).

## Steps (tests first and failing; one commit per green step)
0. **Dependencies.** `pyproject.toml` `[retrieval]` extra (`llama-index-core`,
   `llama-index-embeddings-ollama`, bounded versions, why-comment citing decision 3); `uv lock`;
   CI `--extra retrieval`; `.gitignore` `.docs-index/`; AGENTS.md install line.
1. **Prefix terms.** `evals/graders.py`, `evals/cases.py`. `_found` becomes public `term_found`; a
   trailing `*` gives `(?<!\w)body\w*`. A `*` mid-term or alone is rejected at case load. Tests
   added to `test_eval_mentions_refusal.py`.
2. **Case model.** `Category.DOCS`, `search_docs` in `ToolName`, `expect_sources: list[str] = []`.
   The two category tests in `test_eval_cases.py` are edited (decision 7): seven categories; the
   per-category count skips DOCS and asserts `cases.jsonl` has no docs case.
3. **Graders.** `traceable_values` treats `search_docs` like `describe_methods` (structured values
   skipped; text numbers count only if not currency; `search_docs` £ figures do not join the σ_U
   exemption). New `grade_retrieval(case, transcript)` reads `passages[*].source` of successful
   `search_docs` calls (JSON text fallback), exact path match; on a miss names expected and
   returned sources, or "no search_docs call". `grade_all` adds it only when `expect_sources` is
   non-empty; `case_passed` unchanged. `GRADER_VERSION` = "2". Tests:
   `test_eval_retrieval_grader.py`, additions to `test_eval_traceability.py`.
4. **Report.** `RunMeta.docs_index: DocsIndexMeta | None = None` (pricer commit, embedding model,
   digest). A "Docs index" row only when set; a `retrieval` row in "Failures by grader" only when
   some result has that grader. Goldens byte-identical.
5. **Retrieval core, no llama.** `retrieval/__init__.py` (docstring only); `retrieval/passages.py`
   (`Passage`, `SearchResult`, frozen, extra=forbid; `DocsSearch` Protocol
   `async search(query, top_k) -> list[Passage]`; `DocsIndexError(PricerMcpError)`);
   `retrieval/corpus.py` (globs, excludes `docs/specs/_template.md`, sha256, `git rev-parse HEAD`
   or "unknown"); `retrieval/manifest.py`. Fixture `tests/fixtures/docs_repo/` (3 corpus files +
   `docs/DEVELOPMENT-LOG.md` and `_template.md`, both excluded). Tests in
   `tests/unit/test_retrieval_corpus.py`.
6. **`search_docs` tool.** `tools.py` `DocsTools.search_docs(query, top_k: 1..8 = 4) ->
   SearchResult`; `server.py` `build_server(api, docs: DocsSearch | None = None)`, one sentence
   appended to the instructions only with `docs`. Tests `tests/unit/test_mcp_docs_tool.py` with a
   `FakeDocs`: 4 tools without, 5 with; `top_k` 0/9 and unknown args are tool errors; passages
   verbatim; zero pricer calls; `DocsIndexError` becomes a tool error keeping its message; system
   prompt unchanged without `docs`.
7. **LlamaIndex index.** `retrieval/index.py`, the only module importing `llama_index.core`:
   `build_index(repo, out, *, embedder, embed_model) -> Manifest`;
   `open_docs_index(dir, *, embedder, expected_model) -> DocsSearch` (manifest checked first, no
   llama needed; `DocsIndexError` for missing dir/manifest, invalid manifest, unreadable store,
   model mismatch). `MarkdownNodeParser` with deterministic `id_func`; Document id = source;
   heading from the section's own `#` line; stored text = section body (D2); `embed_model`
   passed explicitly everywhere (no OpenAI fallback). Tests in `tests/retrieval/` with
   `pytest.importorskip("llama_index.core")` per module; `HashEmbedding(BaseEmbedding)` fake in
   `tests/retrieval/retrieval_support.py`; autouse guard blocking non-loopback `socket.connect`.
   **Mid-way code review here.**
8. **Ollama embedder.** `retrieval/ollama_embed.py`: `make_embedder(url, model)` (lazy import),
   `embedding_model_digest(url, model, transport=None)` (httpx). `ollama_url` and its constants
   move to `weather_pricer_mcp/ollama_url.py`, re-exported from `evals/__main__.py`.
9. **Retrieval CLI.** `retrieval/__main__.py`: `build --pricer-repo --out [--embed-model]
   [--ollama-url]`; `check --index [--cases evals/docs-cases.jsonl] [--top-k 4]` printing a
   Markdown table (hit/miss, rank of first expected source, total). Missing extra: exit 1 naming
   `[retrieval]`.
10. **Server start-up.** `__main__.py`, `config.py`: `--docs-index` / `WEATHER_PRICER_DOCS_INDEX`;
    model from `WEATHER_PRICER_EMBED_MODEL` (default `nomic-embed-text`). Lazy import, then
    `open_docs_index`, then `server.run`; failures exit 1 before `run`. No Ollama contact at
    start-up (D3).
11. **Runner.** `run_all(..., docs=None)`; `evals run --docs-index --embed-model`; index loaded
    once after the agent-extra check and before the model preflight; manifest into
    `RunMeta.docs_index`. End-to-end offline tests (plain and agent) in
    `tests/retrieval/test_retrieval_runner.py`. Guard test: `check_call(plan, "search_docs", ...)
    == []`.
12. **No-extra guarantee.** `tests/evals/test_eval_no_llama_index.py`, subprocesses with
    `sys.modules["llama_index"] = None`: modules import, a plain run without `--docs-index` works,
    `--docs-index` and `retrieval` commands exit 1 naming `[retrieval]` without a traceback.
13. **Docs cases.** `evals/docs-cases.jsonl` (8, owner checks before commit) and
    `evals/docs-corpus.toml` (`pricer_commit`, D4). Test `tests/evals/test_eval_docs_cases.py`;
    the pricer-repo part skipped when the repo is absent.
14. **Manual (Ollama).** Pull `nomic-embed-text`, build, `retrieval check`, two smoke runs;
    report in `evals/reports/<date>-docs-smoke/`.
15. **Docs.** README, CHANGELOG, spec ACs, PROGRESS, DEVELOPMENT-LOG; PR justifies the 44
    packages.

## Decisions taken in planning
- D1: `WEATHER_PRICER_EMBED_MODEL` and `--embed-model`.
- D2: passage text is the section body without its heading line.
- D3: no Ollama check at server start-up; a down Ollama is a tool error on the first call.
- D4: the pricer commit lives in `evals/docs-corpus.toml`.
- D5: `GRADER_VERSION` = "2".
- D6: CI installs `[retrieval]`.

## Risks
- `MarkdownNodeParser` differs across versions (metadata keys, heading in text, code fences):
  own heading extraction, version pin, fixture tests.
- Random node ids unless `id_func` is set.
- `load_index_from_storage` falls back to OpenAI without an explicit `embed_model`.
- tiktoken/nltk downloads on first use: the socket guard catches them.
- mypy with llama_index: check `py.typed`, else a narrow override.
- Long sections may be truncated by the embedding context: record passage lengths.
- A Bedrock run with `--docs-index` still needs local Ollama for query embeddings.
- The 4B model may not call `search_docs`.
