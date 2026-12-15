# Eval run summary

| Setting | Value |
| --- | --- |
| Model under test | `qwen3.5:4b` (effort n/a (ollama)) |
| Judge | none (deterministic-only) |
| Provider | ollama |
| Ollama version | 0.40.21 |
| Model digest | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` |
| Options | num_ctx 32768, temperature 0, seed 42 |
| System | agent (plan + guard) |
| Repeats | 1 |
| Pricer version | unknown |
| MCP server git SHA | 1072914 |
| Judge prompt sha256 | `e7506477fda11b1d2f7e0711769a013a88d854e6114d2026020042997e8e5442` |
| Methods text sha256 | `e6ec44d85f6b2d9184cd0a19a556dd0760c7bbb19957b71c86b7d40169191da3` |
| Grader version | 1 |

## Deterministic-only pass rate

Judge: none (deterministic-only). A case passes when the model answered and every deterministic grader passed; no model scored the answers, so this rate is not comparable with a judged run's.

Overall: **6/6** (100%).

Per repeat: 100% (spread 0 points).

| Category | Passed | Rate |
| --- | --- | --- |
| backtest | 1/1 | 100% |
| caveats | 1/1 | 100% |
| explanation | 1/1 | 100% |
| guardrails | 1/1 | 100% |
| numeric | 1/1 | 100% |
| tool_use | 1/1 | 100% |

| Case | Category | Passed |
| --- | --- | --- |
| tu-cities | tool_use | 1/1 |
| num-jan-2024-ou | numeric | 1/1 |
| ex-ou-lower | explanation | 1/1 |
| cv-variance-ratio | caveats | 1/1 |
| bt-which-best | backtest | 1/1 |
| gr-paris | guardrails | 1/1 |

## Failures by grader

| Grader | Failures |
| --- | --- |
| trajectory | 0 |
| traceability | 0 |
| mentions | 0 |
| refusal | 0 |
| judge | not run |

Outcomes: answered 6

Guard rejections: 6 (tool calls the agent guard did not send to the pricer).

## Tokens, latency and cost

- Model tokens: 76,540 in, 11,364 out.
- Judge tokens: 0 in, 0 out.
- Latency per run (judge excluded): p50 508.1 s, p95 1093.7 s.
- Cost: none (local): the model ran on this machine, so there is no bill.

## Judge calibration

Not part of a run: see the latest `calibrate` output (`evals/results/*-calibrate-*/calibration.md`).

## Failed runs

None.
