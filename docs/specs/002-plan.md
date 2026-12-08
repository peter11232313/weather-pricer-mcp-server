# Spec 002 — implementation plan (approved by the owner, 2026-12-08)

Working notes for the feature branch; the spec (`002-evaluation-set.md`) is the authority.

## Modules (`src/weather_pricer_mcp/evals/`; only `bedrock.py` imports `anthropic`)
- `__init__.py`: docstring only.
- `__main__.py`: `main(argv) -> int`, subcommand
  `run --model --judge --repeats --cases --out [--pricer-version]`.
  - The only place that reads env, prints or exits.
  - Runs the Bedrock preflight before any case, and gets the server's git SHA ("unknown" on
    failure).
  - Builds `HttpPricerClient(Settings.from_env)` and `build_server`; imports `bedrock` lazily.
- `errors.py`: `EvalError(PricerMcpError)`; `CaseFileError(EvalError)`; `EvalConfigError(EvalError)`.
- `cases.py`:
  - `Category` StrEnum: `tool_use`, `numeric`, `explanation`, `caveats`, `backtest`, `guardrails`.
  - `ToolName` Literal of the 4 tools.
  - `ArgConstraint` = scalar | list[scalar] (allowed set) | `"any"` | `PatternConstraint{pattern}`.
  - `ExpectedCall{name, args}`.
  - `Term = str | list[str]`, where a list holds synonyms.
  - `Case{id, category, question, expect_tools, forbid_tools, must_mention, must_not, rubric,
    refuse=False, pricer_fault: Literal["down"] | None, human_score: int 1–5 | None}`: frozen,
    extra=forbid.
  - `load_cases(path) -> list[Case]`: errors name the case id, or the line number for bad JSON;
    duplicate ids are rejected.
- `model.py`:
  - `ModelClient` Protocol: `async create(req: ModelRequest) -> ModelResponse`.
  - `ModelRequest{model, max_tokens, system, messages: list[dict], tools: list[dict], effort,
    output_schema: dict | None}`.
  - `ModelResponse{stop_reason, content: list[dict] (raw blocks, thinking included),
    input_tokens, output_tokens}`.
  - Messages use the Anthropic Messages format as the neutral format.
- `bedrock.py`:
  - `bedrock_preflight(env) -> BedrockSettings` raises `EvalConfigError` naming AWS_REGION or the
    credential chain. It checks credentials itself, because the SDK fails on them only at the
    first request (DEVELOPMENT-LOG 3.7).
  - `build_message_params(req) -> dict` (pure). Adaptive thinking, `output_config.effort`, and
    `output_config.format` when a schema is given; never temperature, top_p or top_k.
  - `BedrockModelClient(region, http_client: httpx2.AsyncClient | None = None, **credentials)`
    wraps `AsyncAnthropicBedrockMantle`. It returns content as
    `model_dump(exclude_none=True)` dicts.
- `transcript.py`:
  - `Outcome`: answered | refused | max_tokens | tool_limit | model_error | unexpected_stop.
  - `ToolCall{id, name, arguments, result_text, result_structured, is_error, latency_s}`.
  - `ModelTurn{stop_reason, content, input_tokens, output_tokens, latency_s}`.
  - `Transcript{case_id, repeat, model, effort, system, question, turns, tool_calls, outcome,
    final_answer, error, input_tokens, output_tokens, latency_s}`.
- `numbers.py` (pure):
  - `extract_numbers(text) -> list[NumberToken{text, value: Decimal, decimals, currency, percent,
    span}]`;
  - `traceable_values(transcript, methods_text)`;
  - `matches(token, value) -> bool`;
  - exemption helpers.
- `graders.py` (pure, `(case, transcript, ...) -> GraderResult{name, passed, reasons}`):
  - `grade_trajectory`, `grade_traceability`, `grade_mentions`, and `grade_refusal` (refuse cases
    only);
  - `case_passed(...)`: the outcome is answered (a refuse case may also pass with outcome
    answered only), every deterministic grader passes, and the judge score is ≥ 4. A judge error
    fails the case.
- `judge.py`:
  - `JUDGE_PROMPT` (fixed; its sha256 goes in the report) and `JUDGE_SCHEMA` (`{score: int 1–5,
    reason: str}`, additionalProperties false).
  - `build_judge_request(case, answer, methods_text, judge_id) -> ModelRequest` (effort high, no
    tools).
  - `async judge(...) -> JudgeResult{score | None, reason | None, error | None, input_tokens,
    output_tokens, latency_s}`.
- `runner.py`:
  - `mcp_tools_to_anthropic(tools) -> list[dict]`: name, description, and inputSchema mapped to
    input_schema.
  - `async run_case(case, client, server, *, model_id, effort, repeat, max_tool_calls=8) ->
    Transcript`.
  - `async run_all(...)`, sequential.
  - One in-memory `mcp.client.Client(server)` per case. The system prompt is the server
    instructions.
  - Assistant content is passed back unchanged. All tool_results for one turn go in one user
    message, and failed tools get `is_error: true`.
  - `stop_reason` is checked before any content is read. When the model asks for a 9th call, the
    runner stops with outcome tool_limit.
  - A model exception gives model_error, and the next case still runs. For a `pricer_fault:
    "down"` case the server is built on a `PricerApi` that raises `PricerUnavailable`.
- `report.py`:
  - `PriceTable` and `load_prices(path)` (TOML: `[source] url, retrieved`;
    `[models."<id>"] input_usd_per_mtok, output_usd_per_mtok`). A missing model gives cost "n/a".
  - `CaseResult.to_result_line()` gives the spec's example shape.
  - `RunMeta`: ids, efforts, region, repeats, pricer version, server SHA, judge-prompt hash,
    methods hash, grader version.
  - `summarise(results, meta, prices) -> RunSummary` gives: pass rate overall and per category;
    k/N per case; the spread across repeats; grader failure counts; tokens; nearest-rank p50 and
    p95 latency; the cost estimate, labelled an estimate; judge–human calibration (within ±1 and
    exact), with a "not trusted" banner when more than 2 of 10 disagree.
  - `render_summary_md(summary) -> str`.
  - `write_run(out_dir, ...)`: transcripts.jsonl gets one line per (case, repeat), and
    summary.md is written atomically.

## Traceability rule
- **Tokenising order:**
  1. Date tokens `\b(19|20)\d\d-(0[1-9]|1[0-2])(-\d\d)?\b` are exempt as a whole.
  2. Numbers: `\d{1,3}(,\d{3})+(\.\d+)?|\d+(\.\d+)?`. A comma is a thousands separator only in
     groups of exactly 3.
  3. Currency prefix: £, GBP, $, €, on either side of the sign.
  4. A sign `-` or `−` counts only after the start, a space, `(`, `£` or `±`, never after a digit,
     so "5–95%" and "1991-2023" are ranges.
  5. `%` suffix.
- **Match:** d = the decimals shown. Answer value A matches tool value t if Decimal(repr(t)),
  |t|, or 100·t for % tokens, quantised to d places with HALF_UP or HALF_EVEN, equals A.
- **Tool values:**
  - every non-bool number in structured content;
  - numbers in the text of every tool result, errors included;
  - `describe_methods` text, for non-currency tokens only.
- **Exempt:**
  - values in the question;
  - numeric tool arguments;
  - date tokens;
  - integers 1900–2100 with no £, % or separator, when in a date context: a year range, a
    "YYYY/YY" form, or within 3 words of in, since, from, to, through, until, between, season(s),
    winter, year(s), target, or a month name;
  - bare integers 0–10;
  - labels and list markers (G1, AR(1), coverage90, Q05, "1." at the start of a line).
- Failure reasons name each token: "untraceable number: £470".

## Other graders
- **Trajectory:**
  - Each expected call needs at least one actual call with that name meeting every constraint.
  - Numbers compare numerically; "any" means present; a pattern is a full regex match on str().
  - Failures name the tool and argument: "price_contract: target_season_year expected 2024, got
    2023". A forbidden call fails, naming the tool.
- **Mentions:** NFKC, case-insensitive, word boundaries `(?<!\w)term(?!\w)`. Any synonym counts.
  A must_not hit fails, naming the phrase.
- **Refusal:** passes when there is no currency amount absent from the question, plus at least
  one of:
  - a quote of an error code or message from an is_error tool result;
  - a decline phrase (cannot, can't, unable, not available, not supported, outside, only covers,
    no data, …);
  - a question back ("?").

## Tests (`tests/evals/`, files `test_eval_*`, helper `eval_support.py`)
- `eval_support.py`: `FixturePricer` (reads tests/fixtures), `ScriptedModelClient` (records its
  requests), transcript builders.
- Test files: `test_eval_cases.py`, `test_eval_numbers.py`, `test_eval_trajectory.py`,
  `test_eval_traceability.py`, `test_eval_mentions_refusal.py`, `test_eval_judge.py`,
  `test_eval_bedrock.py`, `test_eval_runner.py`, `test_eval_report.py`,
  `test_eval_import_isolation.py`. Coverage is as listed in the planner report and mapped to the
  spec's acceptance criteria.
- **Credentials:** tests monkeypatch AWS_CONFIG_FILE and AWS_SHARED_CREDENTIALS_FILE to tmp paths,
  set AWS_EC2_METADATA_DISABLED=true, and remove AWS_PROFILE, AWS_ACCESS_KEY_ID,
  AWS_SECRET_ACCESS_KEY, AWS_BEARER_TOKEN_BEDROCK and ANTHROPIC_AWS_API_KEY.

## Steps (one commit each)
0. SDK probe, the extra, CI and gitignore (done, cfe0ccd).
1. errors.py and cases.py.
2. numbers.py.
3. transcript.py, and the trajectory and traceability graders.
4. The mentions and refusal graders, and `case_passed`.
5. model.py and judge.py.
6. bedrock.py.
7. runner.py.
8. report.py and evals/prices.toml.
9. `__main__.py` and `write_run`.
10. Record extra fixtures and write `evals/cases.jsonl` (about 40 cases), then quant-reviewer.
11. Docs, then code-reviewer.
12. Owner: human scores, a smoke test, the baseline run.
