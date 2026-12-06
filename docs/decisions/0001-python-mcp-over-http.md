# 0001 — Python MCP server calling the pricer over HTTP

- Status: accepted
- Date: 2026-12-06

## Context
The weather-derivatives pricer (Java 21, Spring Boot, hexagonal architecture) exposes
`GET /cities`, `POST /price` and `POST /backtest`. We want AI agents to use it through the Model
Context Protocol. Two options: an MCP inbound adapter inside the Java pricer, or a separate Python
service calling the REST API.

## Decision
A separate Python repository, `weather-pricer-mcp-server`, using the official MCP Python SDK and
calling the pricer over HTTP. The pricer's JSON API is the contract; this server never computes a
price.

## Consequences
- Python, the language most AI-engineering roles ask for, carries the AI layer (MCP, evals, agent,
  retrieval).
- The pricer is consumed as a service, as another team would; its strict, documented API and error
  bodies make the mapping simple.
- An API change in the pricer is a spec change here; the integration test against a real pricer
  catches drift.
- A Java MCP adapter in the pricer stays possible later as a short demonstration of the hexagonal
  design (a new inbound adapter calling the same use cases).
