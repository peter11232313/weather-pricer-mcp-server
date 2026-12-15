# 005 — Retrieval over the pricer's documents (LlamaIndex)

_Status: approved by the owner (2026-12-15); decisions below. Scope: retrieval only, as an MCP
tool; Dify is still deferred. Ready for /new-feature._

## Why
Roadmap step 4b. Number questions are grounded: every figure comes from a pricer tool. "Why" and
"how" questions have one source, `describe_methods`, which returns `methods.md` (about 1,200
words on the methods and how to read results). The pricer's design rationale is elsewhere, in
its README, architecture, decisions and specs: about 34,000 words, more than fits in the local
model's 32k-token context. Asked "why is the London value taken at Heathrow rather than the
city centre?", the model can only guess. Retrieval lets it find the right passage and answer from
it, with the source named.

Honest framing: the 14 existing explanation and caveat cases are already answered by
`methods.md` (it was written to cover them). They cannot show what retrieval adds. This spec
therefore adds a small set of document cases whose answers are only in the pricer's documents.

## Scope
In (new package `weather_pricer_mcp.retrieval`, optional extra `[retrieval]`):
- **Corpus** (decision 1): from the pricer repository (public) at a recorded
  commit: `README.md`, `docs/architecture.md`, `docs/decisions/*.md`, `docs/specs/*.md` (not the
  template), plus this package's `methods.md`. Not the pricer's `DEVELOPMENT-LOG.md` (long and
  mostly about how the code was built), nor code.
- **Index build command:** `python -m weather_pricer_mcp.retrieval build --pricer-repo <path>
  --out <index dir>`. It splits the Markdown by heading (LlamaIndex `MarkdownNodeParser`),
  embeds each passage with a local Ollama embedding model, and persists the index to a
  git-ignored folder with a manifest: the pricer commit, each file's sha256, the embedding model
  and its digest, and the chunking settings. Nothing in the index is committed (it is data).
- **A fifth MCP tool, `search_docs`,** served only when the server is started with an index
  (`--docs-index <dir>` or `WEATHER_PRICER_DOCS_INDEX`). Without one the server has the same four
  tools as today, so existing runs, tool lists and baselines are unchanged (decision 2).
- **The tool returns passages verbatim:** source path, heading and text, best match first. It
  adds, summarises and rewrites nothing, and it never calls the pricer.
- **Graders:**
  - Numbers in `search_docs` results count for traceability like `describe_methods` today: only
    non-currency numbers. A price quoted from a document example is still untraceable, so "numbers
    come from the pricer" holds.
  - New per-case field `expect_sources` (file paths) and a deterministic **retrieval grader**: the
    case passes it when some `search_docs` call returned a passage from an expected source.
- **Runner:** `run --docs-index <dir>` starts the in-process server with the index; it works with
  `--system plain` and `--system agent`. `summary.md` names the index manifest (pricer commit and
  embedding model). The agent's guard never checks `search_docs`.
- **Mentions matcher, prefix terms (decision 6):** a `must_mention` term ending in `*` matches
  any word that starts with it (`interpolat*` matches "interpolate", "interpolated",
  "interpolation"). Every other term keeps today's whole-word match, so the 42 existing cases and
  earlier reports grade exactly as before.
- **Cases:** a new `docs` category of 8 cases in their own file, `evals/docs-cases.jsonl`
  (decisions 4 and 7). Each has an answer only
  in the pricer's documents, `expect_tools: search_docs`, `expect_sources` and `must_mention`.
  Examples:
  - "Why is the London temperature interpolated to the Heathrow station instead of using the
    nearest ERA5 grid cell?" → `docs/decisions/0003-…`; must mention `interpolat*` and the coast/sea.
  - "Is daily HDD rounded before it is summed?" → `docs/decisions/0004-…`.
  - "Which season year is the winter 1991/92?" → `README.md` or `docs/specs/003-burn-analysis.md`
    (a season is labelled by the year of its first accrual day).
- **Retrieval check without a chat model:** `python -m weather_pricer_mcp.retrieval check
  --index <dir>` runs each `docs` case's question through the retriever alone and reports how
  often an expected source is in the top k. It takes seconds, so the retriever can be tuned
  without hour-long model runs.
- **A smoke comparison,** run manually and committed: the `docs` cases on the local model, the
  plain system without and with `search_docs`.

Out:
- Retrieval as a node inside the agent graph (the tool works for any MCP client, the agent
  included); re-ranking, hybrid keyword search, query rewriting.
- The pricer's code, development log, or any document outside the corpus; answering from the web.
- Changes to the existing 42 cases, the pass rule or the judge.
- A hosted vector database; Dify (still deferred).

## Inputs & outputs
Tool (only with an index):
```
search_docs(query: str, top_k: int = 4)      # top_k 1..8
```
Result (example):
```json
{"passages": [
  {"source": "docs/decisions/0003-city-value-at-settlement-station.md",
   "heading": "Context",
   "text": "ERA5 is on a 0.25° grid (~28 km N–S, ~17 km E–W at 52° N). Contracts settle on a …"}
 ]}
```
`source` is relative to the repository it came from; `methods.md` is `weather-pricer-mcp-server:methods.md`.
Scores are left out (they mean little to a model, and would add numbers to trace).

Case (new fields only):
```json
{"id": "doc-settlement-station", "category": "docs",
 "question": "Why is the London temperature interpolated to Heathrow instead of using the nearest ERA5 grid cell?",
 "expect_tools": [{"name": "search_docs", "args": {"query": "any"}}],
 "expect_sources": ["docs/decisions/0003-city-value-at-settlement-station.md"],
 "must_mention": [["interpolat*"], ["sea", "coast", "coastal"]]}
```

New dependencies (decision 3), in an optional `[retrieval]` extra:
`llama-index-core` and `llama-index-embeddings-ollama`. The server without an index, the plain and
agent runs without `--docs-index`, and the offline tests outside `tests/retrieval/` must not need
them. Embedding model (decision 5): `nomic-embed-text` on the same Ollama (about 0.3 GB beside the
4B chat model's 4-5 GB).

## Acceptance criteria
- [x] **Build.** Given a fixture repo of 3 small Markdown files and a fake embedder (no network),
  `build` writes an index and a manifest naming every file with its sha256, the embedding model
  and the chunk settings. A file outside the corpus globs is not indexed. Building twice from the
  same files gives the same manifest.
- [x] **Search.** Given that index, `search_docs("settlement station")` returns at most `top_k`
  passages, best first; each has `source`, `heading` and `text`, and the text equals the stored
  passage exactly. `top_k` outside 1..8 is a tool error.
- [x] **Tool only with an index.** Without `--docs-index` the server lists exactly the four
  tools it lists today. With it, five. A missing or unreadable index fails at start-up with a
  clear message, not on the first call. An index whose manifest names another embedding model than
  the one configured fails the same way.
- [x] **Traceability.** A currency number that appears only in a `search_docs` result is
  untraceable; a non-currency number there is traceable (the `describe_methods` rule).
- [x] **Retrieval grader.** Given a transcript whose `search_docs` call returned a passage from an
  expected source, the grader passes; given one that returned only other sources, or made no
  `search_docs` call, it fails naming the expected sources. A case without `expect_sources` is
  not graded by it.
- [x] **Runner.** Without `--docs-index` every existing test passes unchanged and a plain run's
  report is byte for byte unchanged (the golden files). With it, a run works offline end to end
  with a fake model, the fixture pricer and the fixture index, under `--system plain` and
  `--system agent`; `summary.md` names the index's pricer commit and embedding model.
- [x] **Prefix terms.** `interpolat*` matches "interpolated" and "interpolation" but not
  "reinterpolate"; `interpolat` without `*` still matches none of them; every existing mentions
  test passes unchanged.
- [x] **Cases.** 8 `docs` cases in `evals/docs-cases.jsonl` load and validate. Each expected source exists in the pricer
  repo at the recorded commit, and each `must_mention` term is in that source (a test over the
  checked-out pricer repo, skipped when it is not present).
- [x] **No `[retrieval]` needed elsewhere.** With `llama_index` unimportable, the server without
  an index, plain and agent runs without `--docs-index`, and the tests outside
  `tests/retrieval/` work. `--docs-index` and the `retrieval` commands exit 1 naming the extra.
- [x] **Retrieval check (manual, needs Ollama).** `retrieval check` on the real index reports, per
  `docs` case, whether an expected source is in the top 4, and the total. Committed with the
  smoke comparison.
- [x] **Smoke comparison (manual, `-m ollama`).** The 8 `docs` cases on `qwen3.5:4b`, plain
  system, without and with `search_docs`, once each (the agent runs proved repeatable; plain runs
  did not, which is reported). Verdicts are reported per grader: without `search_docs` the
  trajectory and retrieval graders fail by design, so the comparison is the mentions grader, with
  the retriever's own top-4 hit rate beside it (decision 8). Committed beside the earlier smoke reports with per-case verdicts
  per grader and wall clock, and reported as a direction, not a measured improvement.
- [x] Merge gate: `ruff check`, `ruff format --check`, `mypy` and `pytest` green with no network;
  README, CHANGELOG, PROGRESS and DEVELOPMENT-LOG updated; the new dependencies justified in the PR.

## Decisions (owner, 2026-12-15)
1. **Corpus:** the pricer's `README.md`, `docs/architecture.md`, `docs/decisions/*.md` and
   `docs/specs/*.md` (not the template), plus this package's `methods.md`. Not the pricer's
   development log (10,700 words of build history that would crowd out better passages), its
   code, or this repository's own docs.
2. **An MCP tool, not an agent node:** `search_docs`, served only with an index, so any MCP client
   can use it and nothing existing changes.
3. **LlamaIndex**, as the roadmap names it, in an optional `[retrieval]` extra. Cost:
   `llama-index-core` plus `llama-index-embeddings-ollama` add 44 packages to this environment
   (checked with `pip install --dry-run`, 2026-12-15), among them nltk, SQLAlchemy, tiktoken,
   networkx, aiohttp and pillow. The alternative, a hand-rolled retriever of about 150 lines with
   no new dependency, was not chosen. The PR must give this reason.
4. **Grading:** a `docs` case passes when a `search_docs` call returned a passage from an expected
   source and the answer has the `must_mention` terms; the answer need not name its source. I draft
   the 8 cases; the owner checks them before they are committed (as with spec 002).
5. **Embedding model:** `nomic-embed-text` through Ollama (about 270 MB), pulled once. Not asked
   separately; the owner may change it before planning.

6. **Prefix terms in the mentions matcher** (owner, after planning): opt-in with a trailing `*`,
   not global prefix matching, so existing grading is unchanged.
7. **Docs cases in their own file** (owner, after planning): the 42-case set and default runs
   stay untouched; two existing tests that fix the categories at six
   (`test_case_categories_are_the_six_of_the_spec`, the 5-per-category count) are edited, with the
   owner's approval, to allow the `docs` category outside `evals/cases.jsonl`.
8. **Smoke comparison per grader** (owner, after planning), as in the criterion.

## Open questions
- None.
