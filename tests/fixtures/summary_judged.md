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

Overall: **2/4** (50%).

Per repeat: 33%, 100% (spread 67 points).

| Category | Passed | Rate |
| --- | --- | --- |
| explanation | 0/1 | 0% |
| numeric | 2/2 | 100% |
| tool_use | 0/1 | 0% |

| Case | Category | Passed |
| --- | --- | --- |
| numeric-1 | numeric | 2/2 |
| tool-1 | tool_use | 0/1 |
| explain-1 | explanation | 0/1 |

## Failures by grader

| Grader | Failures |
| --- | --- |
| trajectory | 0 |
| traceability | 1 |
| mentions | 0 |
| refusal | 0 |
| judge | 1 |

Outcomes: answered 4

## Tokens, latency and cost

- Model tokens: 12,000 in, 800 out.
- Judge tokens: 3,000 in, 150 out.
- Latency per run (judge excluded): p50 3.0 s, p95 6.0 s.
- Cost: US$0.10. This is an estimate from the price table (https://aws.amazon.com/bedrock/pricing/, retrieved 2026-12-08); the AWS bill is the authority.

## Judge calibration

Not part of a run: see the latest `calibrate` output (`evals/results/*-calibrate-*/calibration.md`).

## Failed runs

- tool-1 (repeat 1): traceability: traceability failed
- explain-1 (repeat 1): judge: score 3: ok
