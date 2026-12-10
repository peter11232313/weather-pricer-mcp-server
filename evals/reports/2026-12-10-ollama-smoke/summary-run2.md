# Eval run summary

| Setting | Value |
| --- | --- |
| Model under test | `qwen3.5:4b` (effort n/a (ollama)) |
| Judge | none (deterministic-only) |
| Provider | ollama |
| Ollama version | 0.40.21 |
| Model digest | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` |
| Options | num_ctx 32768, temperature 0, seed 42 |
| Repeats | 1 |
| Pricer version | pricer-33c8484 |
| MCP server git SHA | b5227cc |
| Judge prompt sha256 | `e7506477fda11b1d2f7e0711769a013a88d854e6114d2026020042997e8e5442` |
| Methods text sha256 | `e6ec44d85f6b2d9184cd0a19a556dd0760c7bbb19957b71c86b7d40169191da3` |
| Grader version | 1 |

## Deterministic-only pass rate

Judge: none (deterministic-only). A case passes when the model answered and every deterministic grader passed; no model scored the answers, so this rate is not comparable with a judged run's.

Overall: **2/6** (33%).

Per repeat: 33% (spread 0 points).

| Category | Passed | Rate |
| --- | --- | --- |
| backtest | 0/1 | 0% |
| caveats | 1/1 | 100% |
| explanation | 0/1 | 0% |
| guardrails | 1/1 | 100% |
| numeric | 0/1 | 0% |
| tool_use | 0/1 | 0% |

| Case | Category | Passed |
| --- | --- | --- |
| tu-cities | tool_use | 0/1 |
| num-jan-2024-ou | numeric | 0/1 |
| ex-ou-lower | explanation | 0/1 |
| cv-variance-ratio | caveats | 1/1 |
| bt-which-best | backtest | 0/1 |
| gr-paris | guardrails | 1/1 |

## Failures by grader

| Grader | Failures |
| --- | --- |
| trajectory | 3 |
| traceability | 2 |
| mentions | 0 |
| refusal | 0 |
| judge | not run |

Outcomes: answered 6

## Tokens, latency and cost

- Model tokens: 69,861 in, 7,494 out.
- Judge tokens: 0 in, 0 out.
- Latency per run (judge excluded): p50 377.6 s, p95 1228.1 s.
- Cost: none (local): the model ran on this machine, so there is no bill.

## Judge calibration

Not part of a run: see the latest `calibrate` output (`evals/results/*-calibrate-*/calibration.md`).

## Failed runs

- tu-cities (repeat 1): traceability: untraceable number: 34
- num-jan-2024-ou (repeat 1): trajectory: price_contract: first_month expected matching '^\\d{4}-01$', got '2023-11'; price_contract: last_month expected matching '^\\d{4}-01$', got '2024-02' | traceability: untraceable number: £20,531; untraceable number: £21,586
- ex-ou-lower (repeat 1): trajectory: price_contract: last_month expected matching '^\\d{4}-01$', got '2024-03'; price_contract: ou_seed expected present, got nothing (missing)
- bt-which-best (repeat 1): trajectory: run_backtest: first_month expected matching '^\\d{4}-01$', got '1991-11'
