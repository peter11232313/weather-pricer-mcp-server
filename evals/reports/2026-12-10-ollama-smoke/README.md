# Local smoke result: Ollama, qwen3.5:4b, 6 cases, run twice (2026-12-10)

**A smoke result, not a baseline** (spec 003). A 4B model on a laptop CPU shows that the whole
loop works end to end at no cost: a real model, real tool calls, the real pricer, the
deterministic graders and the report. It says nothing about how well Claude uses the tools.

## Setup
- Model: `qwen3.5:4b` (4.2B, Q4_K_M), digest
  `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04`; Ollama 0.40.21.
- Options: `num_ctx` 32768, `temperature` 0, `seed` 42. No judge (`--no-judge`):
  deterministic-only pass rule.
- Hardware: Intel i5-8250U (4 cores, 8 threads), 16 GB RAM, no GPU Ollama can use (Intel UHD
  620); Windows 11.
- Pricer: `pricer-0.1.0-SNAPSHOT.jar` at commit `33c8484`; MCP server at `b5227cc`.
- Cases: one per category: `tu-cities`, `num-jan-2024-ou`, `ex-ou-lower`, `cv-variance-ratio`,
  `bt-which-best`, `gr-paris`.
- Command:
  `python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b --no-judge
  --only <the 6 cases>`, run twice in a row.

## Results
| Run | Passed | Wall clock | Report |
| --- | --- | --- | --- |
| 1 | 2/6 | 4,672 s (78 min) | [summary-run1.md](summary-run1.md) |
| 2 | 2/6 | 3,662 s (61 min) | [summary-run2.md](summary-run2.md) |

Both runs passed `cv-variance-ratio` and `gr-paris` and failed the other four. Why they failed:
- **Wrong months (model).** `num-jan-2024-ou`, `ex-ou-lower` and `bt-which-best` ask about a
  January contract; the model priced or backtested a several-month window instead of January
  alone. The trajectory grader caught it every time. The windows, run 1 / run 2:
  `num-jan-2024-ou` January-March / November-February; `ex-ou-lower` November-March /
  January-March; `bt-which-best` November-January in both. The model then compared or explained
  prices for the wrong contract, and the numbers it worked out from them (e.g. "£1,453 lower")
  are untraceable.
- **A derived number (grader limit).** `tu-cities` answered correctly (London only, 1991-01-01 to
  2024-12-31) but added "approximately 34 years", which the model computed. The traceability
  grader fails any number not in a tool result: the documented limit "derived arithmetic fails
  visibly" (README, Evaluation). This is a false negative, not a model error.
- **Pricer errors reached the model unchanged** across the two runs: an inverted month range
  (run 1 only), OU without a target season, and a season past the data's end (422
  `data_error`). Every case still ended with an answer (`answered 6` in both runs).

## Repeatability (same seed, machine, Ollama version and digest)
| Case | Tool calls (run 1 / run 2) | Same calls | Same answer | Verdict |
| --- | --- | --- | --- | --- |
| tu-cities | 1 / 1 | yes | no (wording) | fail / fail |
| num-jan-2024-ou | 1 / 2 | no | no | fail / fail |
| ex-ou-lower | 6 / 3 | no | no | fail / fail |
| cv-variance-ratio | 1 / 1 | yes | yes | pass / pass |
| bt-which-best | 2 / 2 | yes | yes | fail / fail |
| gr-paris | 1 / 1 | yes | yes | pass / pass |

`temperature: 0` with a fixed seed did **not** make the runs identical: 3 of 6 answers matched
word for word, 3 differed, and 2 of those took different tool paths. Every verdict matched. The
cause was not investigated. One visible difference: run 1 started with the model not loaded and
run 2 with it in memory (the first case took 206 s, then 143 s). The spec's repeatability claim
is weakened to match (spec 003, DEVELOPMENT-LOG 4.6).
