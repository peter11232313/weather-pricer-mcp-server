# Eval run summary

| Setting | Value |
| --- | --- |
| Model under test | `qwen3.5:4b` (effort n/a (ollama)) |
| Judge | none (deterministic-only) |
| Provider | ollama |
| Ollama version | 0.40.22 |
| Model digest | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` |
| Options | num_ctx 32768, temperature 0, seed 42 |
| Docs index | pricer commit `33c8484025fa0337e8638c5ab74afc3de454cbfc`, embedding model `nomic-embed-text`, digest `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` |
| Repeats | 1 |
| Pricer version | unknown |
| MCP server git SHA | 8beedfd |
| Judge prompt sha256 | `e7506477fda11b1d2f7e0711769a013a88d854e6114d2026020042997e8e5442` |
| Methods text sha256 | `e6ec44d85f6b2d9184cd0a19a556dd0760c7bbb19957b71c86b7d40169191da3` |
| Grader version | 2 |

## Deterministic-only pass rate

Judge: none (deterministic-only). A case passes when the model answered and every deterministic grader passed; no model scored the answers, so this rate is not comparable with a judged run's.

Overall: **6/8** (75%).

Per repeat: 75% (spread 0 points).

| Category | Passed | Rate |
| --- | --- | --- |
| docs | 6/8 | 75% |

| Case | Category | Passed |
| --- | --- | --- |
| doc-settlement-station | docs | 1/1 |
| doc-sea-cells | docs | 1/1 |
| doc-rounding-ties | docs | 1/1 |
| doc-season-label | docs | 1/1 |
| doc-mx2t | docs | 1/1 |
| doc-london-window | docs | 0/1 |
| doc-parquet-reader | docs | 1/1 |
| doc-missing-day | docs | 0/1 |

## Failures by grader

| Grader | Failures |
| --- | --- |
| trajectory | 0 |
| traceability | 1 |
| mentions | 1 |
| refusal | 0 |
| retrieval | 0 |
| judge | not run |

Outcomes: answered 8

## Tokens, latency and cost

- Model tokens: 76,394 in, 5,724 out.
- Judge tokens: 0 in, 0 out.
- Latency per run (judge excluded): p50 289.5 s, p95 696.4 s.
- Cost: none (local): the model ran on this machine, so there is no bill.

## Judge calibration

Not part of a run: see the latest `calibrate` output (`evals/results/*-calibrate-*/calibration.md`).

## Failed runs

- doc-london-window (repeat 1): traceability: untraceable number: 07
- doc-missing-day (repeat 1): mentions: missing term: 422
