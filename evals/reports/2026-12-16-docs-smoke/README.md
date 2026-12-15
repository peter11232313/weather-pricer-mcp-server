# Local smoke comparison: plain loop without and with `search_docs`, qwen3.5:4b, 8 docs cases (2026-12-16)

**A smoke result, not a baseline** (spec 005). Eight cases, one run each way, a 4B model on a
laptop CPU. Plain runs have not proved repeatable (the 2026-12-10 plain runs differed between
runs; only the agent runs were identical), so a difference in verdicts is a direction, not a
measured improvement.

## Setup
- Model `qwen3.5:4b`, digest `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04`;
  Ollama 0.40.22; `num_ctx` 32768, `temperature` 0, `seed` 42; no judge (`--no-judge`).
- Hardware: i5-8250U, 16 GB RAM, no usable GPU; Windows 11.
- Pricer: `pricer-0.1.0-SNAPSHOT.jar` built from commit `33c8484` (the runs record the pricer
  version as unknown); the cases call no pricing tool, but the system lets the model call one.
- MCP server at `8beedfd`, plain system, grader version 2.
- Docs index (the "with" run): built from the pricer at
  `33c8484025fa0337e8638c5ab74afc3de454cbfc`, the commit the cases were checked against
  (`evals/docs-corpus.toml`); 19 files, 170 passages; embedding model `nomic-embed-text`, digest
  `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`; LlamaIndex 0.14.26,
  `MarkdownNodeParser`.
- Cases: the 8 cases in `evals/docs-cases.jsonl` (with `doc-london-window` also accepting spec
  002, the owner's choice after the retriever check).
- Commands, one after the other on the same machine (the "without" run first):
  ```bash
  python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge \
      --system plain --cases evals/docs-cases.jsonl --out evals/results/2026-12-16-docs-smoke-without
  python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge \
      --system plain --cases evals/docs-cases.jsonl --out evals/results/2026-12-16-docs-smoke-with \
      --docs-index .docs-index
  ```

## Results
| Run | Passed | Mentions failures | Wall clock | Model tokens in / out | Report |
| --- | --- | --- | --- | --- | --- |
| without `search_docs` | 0/8 | 8 | 3,779 s (63 min) | 77,004 / 8,278 | [summary-without.md](summary-without.md) |
| with `search_docs` | 6/8 | 1 | 2,808 s (47 min) | 76,394 / 5,724 | [summary-with.md](summary-with.md) |

Retriever alone ([retrieval-check.md](retrieval-check.md), the case questions as queries): an
expected source in the top 4 for 7 of 8 cases, each hit at rank 1. That file is the rerun after
`doc-london-window` gained spec 002; the first check gave 6/8 (DEVELOPMENT-LOG 6.8).

**Comparison: the mentions grader.** Without `search_docs` the trajectory and retrieval graders
fail by design (each case expects a `search_docs` call), so they say nothing about the answers.
The mentions grader does: it failed on all 8 answers without the tool and on 1 with it.

## Per case
Verdicts: trajectory / traceability / mentions / retrieval. Time is the case's latency.

| Case | Without | Time | With | Time | Sources `search_docs` returned (with) |
| --- | --- | --- | --- | --- | --- |
| `doc-settlement-station` | F / p / F / F | 384 s | p / p / p / p | 408 s | ADR 0003, spec 002 ×3 |
| `doc-sea-cells` | F / p / F / F | 512 s | p / p / p / p | 243 s | ADR 0003 ×3, spec 002 |
| `doc-rounding-ties` | F / p / F / F | 482 s | p / p / p / p | 320 s | ADR 0004 ×3, spec 003 |
| `doc-season-label` | F / p / F / F | 732 s | p / p / p / p | 273 s | specs 004, 003, 002, README |
| `doc-mx2t` | F / **F** / F / F | 407 s | p / p / p / p | 290 s | ADR 0002 ×2, spec 002 ×2 |
| `doc-london-window` | F / p / F / F | 361 s | p / **F** / p / p | 384 s | spec 002 ×4 |
| `doc-parquet-reader` | F / p / F / F | 153 s | p / p / p / p | 180 s | ADR 0001 ×4 |
| `doc-missing-day` | F / p / F / F | 741 s | p / p / **F** / p | 696 s | 4 calls; spec 006 in each, also spec 007, ADR 0005, specs 002 and 001, README |

## What happened
- **Without the tool** the model called `describe_methods` (and sometimes `list_cities` or
  `price_contract`) and either said the documents it had did not cover the question or answered
  from general knowledge. `doc-parquet-reader` called no tool. On `doc-mx2t` it also gave an
  untraceable "0.25" (the ERA5 grid spacing, not in any tool result); the traceability grader
  caught it.
- **With the tool** every case called `search_docs` first, with its own query (not the case
  question), and every call returned an expected source, so the retrieval grader passed 8/8.
- **`doc-season-label`**, the retriever check's one miss, passed: the model's own query
  ("winter 1991/92 season year labeling") reached README and spec 003 in the top 4. One run; it
  does not show the retriever miss is harmless.
- **`doc-london-window`** passed retrieval only through spec 002 (ADR 0005 was not among the
  four passages); the owner added spec 002 after the first retriever check (6/8), since its amendment B gives
  the same windows. The answer got the mentions terms but misread the table: it gives London as
  "08:50 to 09:00 UTC" in one line and Paris as "06:00–07:00 UTC", where the passage says D 06:00
  → D+1 06:00. Traceability caught the invented "07"; the London misreading has no number the
  grader could flag, so only a reader (or the judge) would catch it.
- **`doc-missing-day`**: four `search_docs` calls; spec 006 was returned each time, but the
  model settled on spec 007's "a missing day inside the window is skipped, not an error" (the OU
  fit) and never said the API returns 422. A right passage was in front of the model; the answer
  picked another.
- **Wall clock:** the "with" run was 16 minutes shorter, with fewer output tokens (5,724
  against 8,278; 11 tool calls against 12, counted from the git-ignored transcripts). One run each on a shared laptop: not a speed result.

## Limits
- One run each way, plain system, 8 cases written for this feature. The cases are the test set,
  and the retriever was not tuned on them; they are not a sample of real questions.
- No judge: the mentions grader checks that terms are present, not that the answer is right
  (see `doc-london-window`).
- The case questions were drafted with the documents open, so their wording is closer to the
  documents than a user's would be.
