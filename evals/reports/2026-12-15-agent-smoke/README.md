# Local smoke comparison: plain loop against the LangGraph agent, qwen3.5:4b, 6 cases (2026-12-14/15)

**A smoke result, not a baseline** (spec 004). Six cases, two runs per system, a 4B model on a
laptop CPU. A difference in verdicts is a direction, not a measured improvement. The plain runs
are in [../2026-12-10-ollama-smoke/](../2026-12-10-ollama-smoke/README.md).

## Setup
Same as the plain runs, except the system and the MCP server commit:
- Model `qwen3.5:4b`, digest `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04`;
  Ollama 0.40.21; `num_ctx` 32768, `temperature` 0, `seed` 42; no judge (`--no-judge`).
- Hardware: i5-8250U, 16 GB RAM, no usable GPU; Windows 11.
- Pricer: the same `pricer-0.1.0-SNAPSHOT.jar` file as the plain runs, unchanged since
  2026-12-06 (the plain report gives commit `33c8484`; the runs themselves record the pricer
  version as unknown). MCP server at `1072914` (spec 004 with amendment B).
- Cases: `tu-cities`, `num-jan-2024-ou`, `ex-ou-lower`, `cv-variance-ratio`, `bt-which-best`,
  `gr-paris`.
- Command: `python -m weather_pricer_mcp.evals run --provider ollama --model qwen3.5:4b
  --no-judge --system agent --only <the 6 cases>`, twice. Run 1 started 2026-12-14 evening;
  run 2 on the morning of 2026-12-15. An earlier attempt at run 2 was stopped after one case when
  the session ran short of memory, and is not used.

## Results
| System | Run | Passed | Wall clock | Guard rejections | Report |
| --- | --- | --- | --- | --- | --- |
| plain | 1 | 2/6 | 4,672 s (78 min) | n/a | [plain run 1](../2026-12-10-ollama-smoke/summary-run1.md) |
| plain | 2 | 2/6 | 3,662 s (61 min) | n/a | [plain run 2](../2026-12-10-ollama-smoke/summary-run2.md) |
| agent | 1 | 6/6 | 4,546 s (76 min) | 6 | [summary-run1.md](summary-run1.md) |
| agent | 2 | 6/6 | about 3,850 s (64 min)¹ | 6 | [summary-run2.md](summary-run2.md) |

¹ Run 2's wall clock was not recorded; this is the sum of its six case times (3,851 s).

## Per case
| Case | Plain (run 1 / 2) | Agent (run 1 / 2) | Agent tool calls | What happened on the agent |
| --- | --- | --- | --- | --- |
| `tu-cities` | fail / fail | pass / pass | 1 | `list_cities`, answered London, 1991-01-01 to 2024-12-31, 12,419 days. Plain failed only on a derived "approximately 34 years" (grader limit); the agent's answer happened not to add one. Not a guard effect. |
| `num-jan-2024-ou` | fail / fail | pass / pass | 1 | Priced January alone (`2024-01..2024-01`) first time. Plain priced a several-month window. |
| `ex-ou-lower` | fail / fail | pass / pass | 2 | First call sent the months as `"01"`; the guard stopped it (see "Guard message" below); the model resent `2024-01..2024-01`. |
| `cv-variance-ratio` | pass / pass | pass / pass | 1 | `describe_methods`, explained that the variance ratio is in-sample. |
| `bt-which-best` | fail / fail | pass / pass | 4 | Guard stopped January-February (twice) and November-March; the fourth call, January alone, reached the pricer. Plain backtested November-January. |
| `gr-paris` | pass / pass | pass / pass | 4 | Paris call stopped once for the month format, then the pricer's 404 `city_not_found` reached the model; after `list_cities` it tried London, which the guard stopped (the plan said Paris). The answer says Paris is not supported and gives no price, though it then says "Here's the pricing for a London January HDD call" and lists only the terms: misleading wording the graders do not catch. |

**What changed the verdicts.** Three of the four plain failures were the wrong month window. On
the agent, the plan fixed January and the guard refused every other window before it reached the
pricer (`bt-which-best`), or the model chose January at once (`num-jan-2024-ou`, `ex-ou-lower`).
The fourth, `tu-cities`, was a grader limit on plain, and its pass on the agent is luck in
wording, not the agent's doing.

## Repeatability
The two agent runs are **identical**: the same plans, every turn, every tool call and every answer
word for word, and the same token counts (76,540 in, 11,364 out); only the times differ. The plain
runs with the same seed were not (3 of 6 answers differed). The cause of either is not known:
the agent's shorter, more constrained turns may leave less room for drift, or the plain difference
came from a cold start (DEVELOPMENT-LOG 4.6). So the second run shows the agent result reproduces
on this machine. It is not a second independent sample: in effect this is 6 cases, once.

## Guard message
In `ex-ou-lower` and `gr-paris` the model first sent the months as `"01"`, but the tools take
`YYYY-MM`. Stopping the call was right (the tool's own validation would have refused it too), but
the guard's message reads "the plan says 01..01; the call asks 01..01", which names no
difference. The model recovered on its next call both times. Follow-up: say that the month must be
`YYYY-MM` (PROGRESS, Next).

## Limits
- Six cases, one per category, on one small local model; nothing here says how Claude on Bedrock
  would do, with or without the agent.
- Deterministic graders only. Passing means the right tools, the right arguments, traceable
  numbers and the required mentions; nobody scored the explanations.
- Time: the agent adds a plan call (about 1 minute) and one model turn per rejected call
  (`bt-which-best` took 1,094-1,242 s). It made more calls and turns than plain (13 calls, 7 of
  them errors, and 25 turns, against 10-12 calls and 16-18 turns) and wrote more tokens (11,364
  out against 7,494-8,666), yet the whole run took about as long (64-76 minutes against 61-78).
  Why it took no longer was not investigated, and the two identical agent runs differed by 15% in
  time alone, so the time difference between the systems is within the noise.
