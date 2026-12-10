# Eval run summary

| Setting | Value |
| --- | --- |
| Model under test | `anthropic.claude-sonnet-5-5` (effort medium) |
| Judge | `anthropic.claude-opus-5-5` (effort high) |
| AWS region | eu-west-1 |
| Repeats | 1 |
| Pricer version | pricer-abc1234 |
| MCP server git SHA | def5678 |
| Judge prompt sha256 | `aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa` |
| Methods text sha256 | `bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb` |
| Grader version | 1 |

## Pass rate

Overall: **1/3** (33%).

Per repeat: 33% (spread 0 points).

| Category | Passed | Rate |
| --- | --- | --- |
| explanation | 1/1 | 100% |
| numeric | 0/2 | 0% |

| Case | Category | Passed |
| --- | --- | --- |
| numeric-1 | numeric | 0/1 |
| guard-1 | numeric | 0/1 |
| explain-1 | explanation | 1/1 |

## Failures by grader

| Grader | Failures |
| --- | --- |
| trajectory | 0 |
| traceability | 0 |
| mentions | 0 |
| refusal | 0 |
| judge | 0 |

Outcomes: answered 1, model_error 1, refused 1

## Tokens, latency and cost

- Model tokens: 0 in, 0 out.
- Judge tokens: 0 in, 0 out.
- Latency per run (judge excluded): p50 0.5 s, p95 1.5 s.
- Cost: US$0.00. This is an estimate from the price table (https://aws.amazon.com/bedrock/pricing/, retrieved 2026-12-08); the AWS bill is the authority.

## Judge calibration

Not part of a run: see the latest `calibrate` output (`evals/results/*-calibrate-*/calibration.md`).

## Failed runs

- numeric-1 (repeat 1): outcome: model_error (EvalModelError: Ollama returned 500)
- guard-1 (repeat 1): outcome: refused (refused)
