# Eval run summary

| Setting | Value |
| --- | --- |
| Model under test | `qwen3.5:4b` (effort n/a (ollama)) |
| Judge | none (deterministic-only) |
| Provider | ollama |
| Ollama version | 0.40.22 |
| Model digest | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` |
| Options | num_ctx 32768, temperature 0, seed 42 |
| Repeats | 1 |
| Pricer version | unknown |
| MCP server git SHA | 8beedfd |
| Judge prompt sha256 | `e7506477fda11b1d2f7e0711769a013a88d854e6114d2026020042997e8e5442` |
| Methods text sha256 | `e6ec44d85f6b2d9184cd0a19a556dd0760c7bbb19957b71c86b7d40169191da3` |
| Grader version | 2 |

## Deterministic-only pass rate

Judge: none (deterministic-only). A case passes when the model answered and every deterministic grader passed; no model scored the answers, so this rate is not comparable with a judged run's.

Overall: **0/8** (0%).

Per repeat: 0% (spread 0 points).

| Category | Passed | Rate |
| --- | --- | --- |
| docs | 0/8 | 0% |

| Case | Category | Passed |
| --- | --- | --- |
| doc-settlement-station | docs | 0/1 |
| doc-sea-cells | docs | 0/1 |
| doc-rounding-ties | docs | 0/1 |
| doc-season-label | docs | 0/1 |
| doc-mx2t | docs | 0/1 |
| doc-london-window | docs | 0/1 |
| doc-parquet-reader | docs | 0/1 |
| doc-missing-day | docs | 0/1 |

## Failures by grader

| Grader | Failures |
| --- | --- |
| trajectory | 8 |
| traceability | 1 |
| mentions | 8 |
| refusal | 0 |
| retrieval | 8 |
| judge | not run |

Outcomes: answered 8

## Tokens, latency and cost

- Model tokens: 77,004 in, 8,278 out.
- Judge tokens: 0 in, 0 out.
- Latency per run (judge excluded): p50 406.7 s, p95 741.2 s.
- Cost: none (local): the model ran on this machine, so there is no bill.

## Judge calibration

Not part of a run: see the latest `calibrate` output (`evals/results/*-calibrate-*/calibration.md`).

## Failed runs

- doc-settlement-station (repeat 1): trajectory: search_docs: expected call not made | mentions: missing term: sea / coast* | retrieval: no search_docs call; expected a passage from docs/decisions/0003-city-value-at-settlement-station.md
- doc-sea-cells (repeat 1): trajectory: search_docs: expected call not made | mentions: missing term: nearest land* / land cell*; missing term: land-sea mask / land sea mask / lsm | retrieval: no search_docs call; expected a passage from docs/decisions/0003-city-value-at-settlement-station.md, docs/specs/002-era5-daily-temps.md
- doc-rounding-ties (repeat 1): trajectory: search_docs: expected call not made | mentions: missing term: bias* | retrieval: no search_docs call; expected a passage from docs/decisions/0004-settlement-rounding-daily-hdd.md
- doc-season-label (repeat 1): trajectory: search_docs: expected call not made | mentions: missing term: first accrual | retrieval: no search_docs call; expected a passage from README.md, docs/specs/003-burn-analysis.md
- doc-mx2t (repeat 1): trajectory: search_docs: expected call not made | traceability: untraceable number: 0.25; untraceable number: 0.25 | mentions: missing term: peak* / between the hours / miss*; missing term: station* / thermometer* | retrieval: no search_docs call; expected a passage from docs/decisions/0002-daily-tmax-tmin-source.md
- doc-london-window (repeat 1): trajectory: search_docs: expected call not made | mentions: missing term: 09:00 / 9:00 / 09-09 / 09–09 / 08:50; missing term: Met Office / observation window* / climatological day | retrieval: no search_docs call; expected a passage from docs/decisions/0005-per-station-observation-windows.md, docs/specs/002-era5-daily-temps.md
- doc-parquet-reader (repeat 1): trajectory: search_docs: expected call not made | mentions: missing term: Hadoop; missing term: Windows / winutils* | retrieval: no search_docs call; expected a passage from docs/decisions/0001-parquet-reader.md
- doc-missing-day (repeat 1): trajectory: search_docs: expected call not made | mentions: missing term: 422 | retrieval: no search_docs call; expected a passage from docs/specs/006-rest-price-endpoint.md, README.md
