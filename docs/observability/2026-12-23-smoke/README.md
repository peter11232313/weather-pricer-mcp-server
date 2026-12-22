# Observability smoke run: plain and agent in a local Grafana (2026-12-23)

**A smoke result, not a baseline** (spec 009, AC9). It checks that the traces and metrics of real
runs reach Grafana and that the dashboard's panels show them. Six cases, one run per system, a 4B
model on a laptop: the pass rates say nothing firm about either system.

## Setup
- `grafana/otel-lgtm:0.44.0` from `observability/docker-compose.yml`;
  `OTEL_EXPORTER_OTLP_ENDPOINT` set to the container.
- Model `qwen3.5:4b`, Ollama 0.40.22, `num_ctx` 32768, `temperature` 0, `seed` 42, no judge,
  grader version 3. MCP server at `cdc6390`; the runs record the pricer version as unknown.
- Cases: `tu-cities`, `num-jan-2024-ou`, `ex-ou-lower`, `cv-variance-ratio`, `bt-which-best`,
  `gr-paris`.

## Results
| System | Run | Passed | Wall clock | Guard rejections |
| --- | --- | --- | --- | --- |
| plain | `20261222T172206Z-ollama-qwen3.5-4b` | 3/6 | 3,782 s (63 min) | n/a |
| agent | `20261222T182519Z-ollama-qwen3.5-4b` | 4/6 | 4,213 s (70 min) | 2 |

These are the last complete plain run and the only complete agent run. Three earlier complete plain
runs (2026-12-21 and 22) passed 3/6, 2/6 and 2/6; in both 2/6 runs the pricer was unreachable during
the last two cases, so they are not comparable. Two runs stopped before all six cases (one plain, one agent) have no
summary. None of these is in the screenshots.

## Dashboard
![Eval-runs dashboard, both runs](dashboard.png)

- Every panel shows data for both systems where it applies. "Cost per run" says "No data" by
  design: only Bedrock runs have a cost. So the Prometheus metric names the dashboard assumes
  (DEVELOPMENT-LOG 10.6) are right for every metric these runs emit; the cost metric's name stays
  unchecked until a Bedrock run.
- The time is in the model: turns take minutes, tool calls about a second or less (1.3 s at most).
- Latencies are estimates interpolated from histogram buckets, not exact percentiles: "750 ms" is
  the middle of the 0.5-1 s bucket. The agent's p95 turn reads 10 min although one turn ran 30 min
  into the timeout: one turn in 20 lies above the 95th percentile.
- With "Run" set to All, the tool latency panel also shows series without a system: tool calls made
  outside an eval run while the endpoint was set. Pick the runs to compare.

## Agent trace
![Trace of the agent run](agent-trace.png)

One trace per run, 79 spans, none without its parent. Worth looking at:
- **Second case (`num-jan-2024-ou`):** the first `agent.guard` has nothing under it, because the
  guard rejected the call (months sent as `"01"`). The model corrected it, and the next guard span
  leads to `tools/call price_contract` and `POST /price`.
- **Fifth case (`bt-which-best`, red):** the backtest took 0.7 s, then the model turn hit the
  1,800 s Ollama timeout (`model_error`).
- **Sixth case (`gr-paris`):** the pricer's 404 for Paris, as `error.type` on the HTTP and tool
  spans.

## The agent's two failures
The agent passed 6/6 on the same cases in
[2026-12-15](../../../evals/reports/2026-12-15-agent-smoke/README.md), with an earlier commit,
Ollama version and grader version. Here:
- `bt-which-best`: the timeout above.
- `ex-ou-lower`: the guard stopped the pricing call (months sent as `"01-2024"`) and the model did
  not try again. It answered from `describe_methods`, quoting that text's worked example (£347 to
  £362 against £460 to £470) without having priced the contract, and mislabelling them as index means. Trajectory and traceability failed it,
  as they should: the documentation's currency figures do not count as priced.

The `ex-ou-lower` failure is repeatable on this setup: the stopped agent run (`20261221T153703Z`)
made the same call, did not retry either, and gave the same answer word for word. The timeout was
seen once. What changed since 2026-12-15 to cause either is not known.
