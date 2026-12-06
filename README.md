# weather-pricer-mcp-server

An MCP (Model Context Protocol) server that lets AI agents use a production weather-derivatives
pricer as tools: list the cities it can price, price an HDD contract with five methods, and run a
walk-forward backtest, with every number coming from the pricer, never from the model.

> Status: scaffold. The server is specified in [spec 001](docs/specs/001-mcp-server.md) and built
> through the workflow in [AGENTS.md](AGENTS.md).

## How it fits together

```
MCP client (Claude Desktop, Claude Code, an agent)
        │  MCP: stdio or streamable HTTP
        ▼
weather-pricer-mcp-server  (this repo, Python)
        │  HTTP/JSON: GET /cities, POST /price, POST /backtest
        ▼
weather-derivatives-pricer (Java 21, Spring Boot, hexagonal)
        │
        ▼
ERA5 daily temperatures at the settlement station
```

## Roadmap
1. **MCP server** over `/cities`, `/price`, `/backtest` (spec 001).
2. **Evaluation set**: known-good questions and answers, model-graded answers, retrieval scores.
3. **Agent and retrieval**: LangGraph agent, LlamaIndex retrieval over specs and decisions; a Dify
   version alongside.
4. **Cloud**: container, Terraform, AWS (ECS and Bedrock).
5. **Observability**: OpenTelemetry traces and Grafana dashboards (latency, tokens, cost).
6. **Self-hosted models**: Ollama or vLLM as a second backend, compared on the same evals.

## Development
```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows Git Bash; or .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest -q
```
CI runs the same checks with `uv` on every push and pull request.
