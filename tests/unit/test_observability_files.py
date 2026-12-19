"""Spec 009 AC8: the local Grafana files. The compose file pins the ``grafana/otel-lgtm`` image
by version and maps 3000 and 4318; the dashboard JSON parses, every metric its panels query is one
the code emits (by its Prometheus name), and every panel links to the traces.

The compose file is read with regular expressions: no YAML dependency. The Prometheus names are
the OpenTelemetry names translated as plan 009 states (dots to underscores, unit ``s`` adds
``_seconds``, ``{...}`` units add nothing, counters add ``_total``, histograms come as
``_bucket``, ``_sum`` and ``_count``); the smoke run confirms the translation.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = REPO_ROOT / "observability" / "docker-compose.yml"
DASHBOARD = REPO_ROOT / "observability" / "grafana" / "dashboards" / "eval-runs.json"

_HISTOGRAM = ("_bucket", "_sum", "_count")

# OpenTelemetry metric name -> the Prometheus names it is stored under.
PROMETHEUS_NAMES: dict[str, tuple[str, ...]] = {
    "gen_ai.client.token.usage": tuple(f"gen_ai_client_token_usage{s}" for s in _HISTOGRAM),
    "gen_ai.client.operation.duration": tuple(
        f"gen_ai_client_operation_duration_seconds{s}" for s in _HISTOGRAM
    ),
    "mcp.server.operation.duration": tuple(
        f"mcp_server_operation_duration_seconds{s}" for s in _HISTOGRAM
    ),
    "eval.case.count": ("eval_case_count_total",),
    "agent.guard.rejections": ("agent_guard_rejections_total",),
    "eval.cost_estimate_usd": ("eval_cost_estimate_usd",),
}

_OUR_PREFIX = re.compile(r"\b(?:gen_ai|mcp|eval|agent)_[a-z0-9_]+\b")
# Label matchers and grouping clauses name labels (eval_system, gen_ai_tool_name), not metrics.
_LABEL_PARTS = re.compile(
    r"\{[^}]*\}|\b(?:by|without|on|ignoring|group_left|group_right)\s*\([^)]*\)"
)


def _read(path: Path) -> str:
    assert path.is_file(), f"{path.relative_to(REPO_ROOT)} does not exist"
    return path.read_text(encoding="utf-8")


def _panels(dashboard: dict[str, Any]) -> list[dict[str, Any]]:
    """Every panel that shows data, rows' nested panels included."""
    found: list[dict[str, Any]] = []
    todo = list(dashboard.get("panels", []))
    while todo:
        panel = todo.pop(0)
        todo += panel.get("panels", [])
        if panel.get("type") != "row":
            found.append(panel)
    return found


def _exprs(panel: dict[str, Any]) -> list[str]:
    return [str(t["expr"]) for t in panel.get("targets", []) if t.get("expr")]


def _queried_metrics(expr: str) -> set[str]:
    return set(_OUR_PREFIX.findall(_LABEL_PARTS.sub(" ", expr)))


def _dashboard() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(_read(DASHBOARD))
    return loaded


# --- the compose file -----------------------------------------------------------------------


def test_compose_pins_otel_lgtm_image_to_a_version_not_latest() -> None:
    text = _read(COMPOSE)

    match = re.search(r"image:\s*[\"']?grafana/otel-lgtm:([^\s\"'@]+)", text)
    assert match, "no grafana/otel-lgtm image with a tag"
    assert re.fullmatch(r"v?\d+\.\d+\.\d+", match.group(1)), match.group(1)


@pytest.mark.parametrize("port", [3000, 4318])
def test_compose_maps_grafana_and_otlp_http_ports(port: int) -> None:
    text = _read(COMPOSE)

    assert re.search(rf"[\"'\s-](?:[\d.]+:)?{port}:{port}\b", text), f"port {port} not mapped"


# --- the dashboard --------------------------------------------------------------------------


def test_dashboard_json_parses_and_has_panels_with_queries() -> None:
    panels = _panels(_dashboard())

    assert panels
    assert all(_exprs(p) for p in panels), [p.get("title") for p in panels if not _exprs(p)]


def test_dashboard_every_queried_metric_is_one_the_code_emits() -> None:
    import weather_pricer_mcp.telemetry as telemetry

    constants = {v for v in vars(telemetry).values() if isinstance(v, str)}
    missing_in_code = sorted(set(PROMETHEUS_NAMES) - constants)
    assert missing_in_code == [], f"metric names not defined in telemetry.py: {missing_in_code}"
    emitted = {name for names in PROMETHEUS_NAMES.values() for name in names}

    queried = {m for p in _panels(_dashboard()) for e in _exprs(p) for m in _queried_metrics(e)}

    assert queried, "no panel queries a spec 009 metric"
    assert sorted(queried - emitted) == []


def test_dashboard_queries_every_metric_the_spec_lists() -> None:
    exprs = [e for p in _panels(_dashboard()) for e in _exprs(p)]
    queried = {m for e in exprs for m in _queried_metrics(e)}

    unused = [name for name, prom in PROMETHEUS_NAMES.items() if not queried & set(prom)]

    assert unused == []


def test_dashboard_latency_panels_show_p50_and_p95() -> None:
    exprs = " ".join(e for p in _panels(_dashboard()) for e in _exprs(p))

    for duration in ("gen_ai_client_operation_duration_seconds", "mcp_server_operation_duration"):
        assert duration in exprs
    assert re.search(r"histogram_quantile\(\s*0\.5\b", exprs), "no p50"
    assert re.search(r"histogram_quantile\(\s*0\.95\b", exprs), "no p95"


def test_dashboard_every_panel_links_to_traces() -> None:
    def links(panel: dict[str, Any]) -> list[dict[str, Any]]:
        defaults = panel.get("fieldConfig", {}).get("defaults", {})
        return [*panel.get("links", []), *defaults.get("links", [])]

    def to_traces(link: dict[str, Any]) -> bool:
        text = f"{link.get('title', '')} {link.get('url', '')}".lower()
        return "trace" in text or "tempo" in text

    without = [p.get("title") for p in _panels(_dashboard()) if not any(map(to_traces, links(p)))]

    assert without == []
