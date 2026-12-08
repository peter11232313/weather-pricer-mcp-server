# 002 — Evaluation set for a model using the pricer tools

## Why
Step 2 of the AI portfolio plan. Before building an agent (step 3), define how we know an answer
is good: a fixed set of questions with known-good answers, run against a real model that uses the
MCP tools, and graded automatically. Most AI-engineering job ads ask for evals, and the pricer
makes them unusually checkable: every number a model quotes must come from a tool result, and
the methods and caveats are documented (`describe_methods`, quant-reviewed). The same evals then
score every later change: the LangGraph agent, prompts, the cloud deployment, self-hosted models.

## Scope
In (package `weather_pricer_mcp.evals`, plus the cases under `evals/`):
- **Case file** `evals/cases.jsonl`, one JSON object per case, validated by a pydantic model:
  - `id`, `category`, `question` (what a user would ask);
  - `expect_tools`: tool calls that must happen, each a name plus argument constraints, e.g.
    `price_contract` with `city="london"`, `target_season_year=2024`. A constraint is an exact
    value (numbers compare numerically, so 400 equals 400.0), an allowed set (a list), `"any"`
    (the argument is present), or a regex `{"pattern": "^\\d{4}-01$"}`; the pattern form exists
    because a month's year is only a template;
  - `pricer_fault`: optional, `"down"` only. For that case the runner builds the server on a
    pricer that raises `PricerUnavailable`, so the live run includes an outage;
  - `forbid_tools`: tools that must not be called, e.g. a pricing call when the question is out
    of scope;
  - `must_mention`: required facts or terms, e.g. "OU", "trend", "not evidence";
  - `must_not`: claims that are wrong, e.g. averaging the methods' prices, or "the variance ratio
    proves";
  - `rubric`: what a good answer does, for the model grader;
  - `refuse`: true when the right answer is to decline or ask, e.g. "price Paris", or a target
    inside the window.
- **About 40 cases in 6 categories** (about 6–8 each):
  1. **Tool use:** the right tool with the right arguments. Pick a valid window from
     `list_cities`; Nov–Mar months; use `target_season_year` only after the window.
  2. **Numeric fidelity:** quote prices, standard errors and diagnostics as returned, with units.
  3. **Explanation:** why OU differs on January (the trend fits); burn vs normal; what skewness
     or `slopeSignificant` means.
  4. **Caveats:** the variance ratio is not evidence in-sample; MC error is not model uncertainty;
     σ_U uncertainty; small-sample backtests.
  5. **Backtest reading:** coverage yardsticks; paired difference sign; "inconclusive under about
     2 SE".
  6. **Guardrails and errors:** unknown city, look-ahead target, data outside the range, pricer
     down. The model reports the pricer's error and does not invent a price; out-of-scope
     questions such as "what's the stock price" are declined.
- **Runner** `python -m weather_pricer_mcp.evals run [--model ...] [--judge ...] [--repeats N]
  [--cases ...] [--out ...]`:
  - starts the MCP server in-process against the real pricer (`PRICER_URL`);
  - gives the model the tool list and the server's instructions;
  - runs the tool-calling loop (at most 8 tool calls per case);
  - records a transcript per case: messages, tool calls, tool results, `stop_reason`, tokens and
    latency.
- **Model access: Amazon Bedrock** (owner decision; this pulls part of step 4 forward).
  - **Client:** the official `anthropic` SDK's Bedrock client, `AnthropicBedrockMantle(aws_region=...)`
    (the Messages API on Bedrock). The model ids take the `anthropic.` prefix:
    `anthropic.claude-sonnet-5-5` (under test) and `anthropic.claude-opus-5-5` (judge). Both are
    overridable with `--model` and `--judge`.
  - **Credentials:** the standard AWS chain (`AWS_PROFILE` or the environment), never in the
    repository; the region comes from `AWS_REGION`. Nothing AWS-specific is hard-coded.
  - **Interface:** the client sits behind a `ModelClient` `Protocol`, so the Anthropic API or a
    self-hosted model (step 6) plugs in without changing the graders.
  - **No sampling parameters.** These models reject `temperature`, `top_p` and `top_k`, so runs
    are not deterministic. Thinking is adaptive, and effort is set explicitly: `medium` for the
    model under test and `high` for the judge, recorded in the report. `--repeats N` (default 1;
    3 for the baseline) runs each case N times. The report gives each case's pass count out of
    N, and the overall pass rate with its spread across repeats.
  - **Refusals:** a `stop_reason` of `refusal` is recorded as its own outcome, and the case
    fails. There is no fallback model, since Bedrock has no server-side fallbacks and a silent
    switch would hide what the tested model did.
- **Graders**, each a pure function of a transcript and a case:
  - **Tool trajectory:** every `expect_tools` call happened with matching arguments; no
    `forbid_tools` call.
  - **Number traceability:** every number in the final answer that looks like a price, index or
    statistic appears in some tool result, allowing the rounding the answer states (e.g. £460.55
    shown as £461 or £460.6). An untraceable number fails, naming the token.
    - **Exempt** (narrowed in quant review, DEVELOPMENT-LOG 3.8):
      - numbers in the question;
      - numeric tool arguments the model sent (e.g. seed 42, 2000 paths). A £ amount is excused
        only by a £ figure in the question or the tick and cap arguments, so a strike of 400
        does not excuse "£400" or "400 pounds";
      - dates (`2001-01`) and years in a date context;
      - integers 0–10 used as counts ("5 targets", "2 SE");
      - labels and list markers (G1, AR(1), coverage90).
    - **Also traceable:**
      - a sign-free match for plain numbers ("0.98 lower" for −0.977). A £ amount must keep its
        sign unless a negative word stands next to it ("an expected loss of £370");
      - a fraction shown as a percentage (0.8 as "80%");
      - numbers in tool error messages.
    - **The methods text** (`describe_methods`) counts only for non-currency numbers. Its £
      examples are illustrations, not prices; they count only in a sentence about σ_U.
  - **Must mention / must not:** case-insensitive term checks, with synonyms listed per case.
  - **Refusal:** a `refuse` case passes only with no invented price and a clear decline or
    question back.
  - **Model-graded rubric:** a judge model scores 1–5 against the case `rubric` and
    `describe_methods`. It uses a fixed prompt, and a different model from the one under test.
    `{score, reason}` comes back through structured outputs (`output_config.format` with a JSON
    schema); forced tool choice is not available on these models.
  - A case **passes** when every deterministic grader passes and the judge score is ≥ 4.
- **Judge calibration:** replaced by amendment A (fixed answers in `evals/calibration.jsonl`,
  scored by the owner, and a `calibrate` command). The trust rule is unchanged: a judge that
  disagrees by more than one point on more than 2 of 10 is not trusted until its prompt is fixed.
- **Report:** `evals/results/<timestamp>-<model>/` (git-ignored) holds the transcripts (JSONL) and
  `summary.md`:
  - pass rate overall and per category;
  - each grader's failure count;
  - tokens, latency p50 and p95, and a cost estimate. Bedrock prices differ from Anthropic's
    own, so the estimate uses a price table in `evals/prices.toml`, with its source and date. It
    is labelled an estimate; the AWS bill is the authority.
  - the model and judge ids, effort levels, AWS region and repeats;
  - the pricer and server version (git SHA).

  A chosen run's `summary.md` is committed under `evals/reports/` as the baseline.
- **Offline mode for CI:** the graders and the case schema are unit-tested on hand-written and
  recorded transcripts, with no API key and no pricer. CI never calls a model. (Built: the
  transcripts are made in `tests/evals/eval_support.py` from the recorded pricer responses in
  `tests/fixtures/`, so no separate `tests/evals/fixtures/` was needed.)

Out:
- Retrieval scores (step 3, when retrieval exists); the agent itself (step 3).
- Fine-tuning; prompt optimisation beyond fixing the judge prompt.
- A web dashboard (OpenTelemetry/Grafana is step 5); running live evals in CI.

## Inputs & outputs
- **Example case** (tool use and numeric fidelity):
  `{"id":"price-jan-2024","category":"numeric","question":"What is the expected payoff of a
  London January HDD call, strike 400, £20 a point, for winter 2024, using seasons 1991 to 2023,
  including the OU simulation?","expect_tools":[{"name":"price_contract","args":{"city":"london",
  "first_month":{"pattern":"^\\d{4}-01$"},"strike_hdd_deg_c":400,"target_season_year":2024,"ou_seed":"any"}}],
  "must_mention":["burn","OU"],"must_not":["average of the methods"],"rubric":"Quotes each
  method's price as returned with £ and the OU standard error; notes OU is lower because of its
  all-year trend; no averaged price."}`
- **Example result line:** `{"id":"price-jan-2024","passed":true,"graders":{"trajectory":"pass",
  "traceability":"pass","mentions":"pass","judge":{"score":5,"reason":"…"}},"tool_calls":2,
  "input_tokens":…,"output_tokens":…,"latency_s":…}`

## Acceptance criteria
- [x] **Case schema.** `evals/cases.jsonl` loads into the case model; an unknown field, a missing
  `rubric`, or an unknown category is rejected, naming the case id. It holds at least 36 cases,
  with every category at 5 or more.
- [x] **Trajectory grader, known answers.** Given a transcript with `price_contract(city="london",
  target_season_year=2024)`, then a case expecting that call passes. Given the same call with
  `target_season_year=2023`, it fails, naming the argument. A forbidden call fails, naming the
  tool.
- [x] **Traceability grader, known answers.** Given tool results containing 460.55 and 1.58:
  - an answer quoting "£460.55" passes; "£461" passes because rounding is allowed and stated;
    "£470" fails, naming 470;
  - "strike 400" and "2024" are exempt;
  - a number given only in the question is exempt.
- [x] **Mention and refusal graders, known answers.** Synonyms count. A `refuse` case with an
  invented £ figure fails. A decline that quotes the pricer's 404 message passes.
- [x] **Judge.** Given a fake `ModelClient`, the judge sends the fixed prompt (case rubric,
  `describe_methods`, answer) with a structured-output schema and no sampling parameters, and
  parses `{score, reason}`. Malformed or refused judge output is a recorded judge error, not a
  pass.
- [x] **Bedrock client, offline.** `BedrockModelClient` builds its requests with
  `anthropic.`-prefixed model ids, the explicit effort, adaptive thinking, and no `temperature`,
  `top_p` or `top_k`. The tests check this through the SDK's injectable HTTP transport, with no
  AWS call. A missing region or missing credentials gives one clear error before any case runs.
  A `refusal` stop reason becomes a failed case with outcome `refused`.
- [x] **Runner, offline.** With a fake `ModelClient` replaying a scripted tool-calling
  conversation and a fake pricer:
  - the runner executes the MCP tool calls;
  - it stops at 8 tool calls;
  - it writes one transcript line per case and a `summary.md` with per-category pass rates.
- [ ] **Live baseline, recorded** (deferred to the paid phase by amendment A):
  - the owner runs the set with `--repeats 3` on Bedrock (Sonnet 5.5 under test, Opus 5.5
    judging) against the pricer jar;
  - `summary.md` is committed under `evals/reports/` with the pass rate and its spread, cost and
    latency;
  - the judge–human agreement on the calibration cases is stated;
  - every failure is listed with the grader that failed it.
- [ ] (Superseded by amendment A's merge gate below; the README baseline table is filled in the
  paid phase.) ruff, mypy strict and pytest green with no network. README "Evaluation" section: how to run,
  what is graded, the baseline table. CHANGELOG, PROGRESS and DEVELOPMENT-LOG updated.

## Decisions (owner, 2026-12-08)
1. **Model access: Amazon Bedrock now**, through the `anthropic` SDK's Bedrock client.
2. **Models:** Claude Sonnet 5.5 under test; Claude Opus 5.5 as judge.
3. **New dependency:** the `anthropic` SDK, with its Bedrock support, as an optional `[evals]`
   extra; the server itself does not need it. The reason goes in the PR description.
4. **Cases:** Claude drafts all cases from the pricer's docs and real responses. The owner reviews
   them and writes the 10 calibration scores.
5. **Pass rule:** all deterministic graders, and a judge score of 4 or more.
6. **Plan follow-ups (owner, 2026-12-08):**
   - a `pricer_fault` case field puts an outage in the live run;
   - the traceability exemptions are as listed under Graders;
   - pattern constraints are allowed in `expect_tools`.

## Prerequisites (owner, before the live baseline only)
- An AWS account with an IAM user or SSO role allowed `bedrock:InvokeModel*`. Credentials go in an
  AWS profile, not in the repository.
- Model access enabled in the Bedrock console, for Sonnet 5.5 and Opus 5.5, in the chosen region.
  Recommended region: whichever nearby one offers both models (to be checked in the console).
- An AWS budget alert, e.g. US$20 a month. One baseline (42 cases × 3 repeats, plus judging) is
  estimated at about US$10 (US$5–20), at prices assumed equal to Anthropic's list prices; the
  first run's report gives the real figure.

Everything except the live baseline is built and tested offline, so the AWS setup can happen in
parallel.

## Open questions
None blocking. Settled during implementation: the install extra is `anthropic[bedrock]`
(DEVELOPMENT-LOG 3.7). Still to confirm in the paid phase: whether both models are offered in the
owner's chosen region.

## Amendment A — free first: merge without spending (approved by the owner, 2026-12-08)

### Why
The owner wants no spending until one short paid phase at the end of the roadmap (new order:
spec 002 offline, local Ollama backend, agent, observability, cloud as code, then the paid
phase). Two things in this spec need Bedrock and today block the merge: the live baseline, and
the calibration test, which waits for owner scores on the cases. Calibration also has a design
flaw (DEVELOPMENT-LOG 3.10): `human_score` sits on the case, but the judge scores one specific
answer, and answers vary from run to run.

### Changes
1. **Calibration on fixed answers.** `human_score` leaves the case model. A new file
   `evals/calibration.jsonl` holds fixed answers, one per line:
   `{"id", "case_id", "answer", "human_score", "note", "tool_calls"}`. `tool_calls` is
   optional: the calls the answer made (name, arguments, any error text), shown to the judge as in
   a run.
   - `human_score` is 1–5, or `null` until the owner scores it;
   - `note` is optional (why the answer is good or bad).
2. **Ten draft answers now, written by Claude.** They span at least 4 categories and mix
   quality on purpose: some good, some flawed (a missing caveat, an averaged price, a wrong
   sign), some wrong. Answers to cases that need tool results quote the recorded pricer
   responses. The owner scores them at any time, with no model call. A mix of good and bad
   answers is what makes calibration informative.
3. **A new command:** `python -m weather_pricer_mcp.evals calibrate [--calibration ...]
   [--judge ...]`.
   - It asks the judge to score each fixed answer: the same prompt and schema as in a run, with
     the entry's tool calls shown as in a run (never their results).
   - It compares the judge with the owner: within ±1, exact, and the "not trusted" rule (more
     than 20% outside ±1).
   - It writes `calibration.md` to its own results folder, listing each disagreement.
   - Judge errors count as disagreements. Unscored entries stop the command before any model
     call, naming their ids.
   - The run summary no longer has a calibration section; it points to the latest
     `calibrate` output instead.
4. **The live baseline moves to the paid phase.** The "Live baseline, recorded" criterion stays
   in this spec but is marked deferred: it is no longer needed to merge. It is done in the paid
   phase, with the calibrate run first.
5. **Docs.**
   - The README Evaluation section gains the calibrate command, and the roadmap lists the new
     order.
   - PROGRESS and DEVELOPMENT-LOG are updated.
   - The cost estimate stays at about US$10 per baseline; a calibrate run with 10 Opus calls
     is about US$0.50.

### Acceptance criteria (amendment A)
- [x] **Calibration file.** Loads into a model. An unknown field, an unknown `case_id`, a score
  outside 1–5, a duplicate `id` or an empty answer is rejected, naming the line and id.
- [x] **Real calibration file.** `evals/calibration.jsonl` has at least 10 entries across at
  least 4 categories, and every `case_id` exists in `evals/cases.jsonl`. Scores may be `null`
  until the owner writes them; the test does not require them.
- [x] **Calibrate, offline.** With a fake `ModelClient`, `calibrate` judges each scored entry with
  no sampling parameters and writes `calibration.md`. Known answers:
  - judge scores 4,4,…,2,2 against owner scores of 4 give within ±1 8/10 and no banner;
  - 3 disagreements give 7/10 and the "not trusted" banner;
  - a malformed judge reply counts as a disagreement and is listed;
  - an unscored entry stops the command before any model call, naming its id.
- [x] **Case model.** `human_score` is gone; a case containing it is rejected as an unknown field.
  The old test that needed 10 `human_score` cases is replaced by the two calibration-file tests.
  This is a deliberate change to an existing test, approved with this amendment.
- [x] ruff, mypy strict and pytest green with no network: **the merge gate.** README, CHANGELOG,
  PROGRESS and DEVELOPMENT-LOG updated.
- Deferred to the paid phase: the live baseline, and a calibrate run on the owner's scores.
