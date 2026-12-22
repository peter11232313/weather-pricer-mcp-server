"""Spec 009 test helpers: read the spans and metric points the conftest's in-memory OpenTelemetry
providers caught, route every httpx client to a fake pricer, and drive a whole eval run.

Offline: the pricer is an `httpx.MockTransport`, the model a script.
"""

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
REPO_ROOT = Path(__file__).resolve().parents[1]
PRICER_URL = "http://pricer.test:8080"

Handler = Callable[[httpx.Request], httpx.Response]


# --- spans ------------------------------------------------------------------------------------


def finished(exporter: Any) -> list[Any]:
    """The finished spans, in end order."""
    return list(exporter.get_finished_spans())


def named(spans: Iterable[Any], name: str) -> list[Any]:
    """The spans called ``name``, in start order."""
    return sorted((s for s in spans if s.name == name), key=lambda s: s.start_time)


def one(spans: Iterable[Any], name: str) -> Any:
    """The only span called ``name``; fails the test otherwise, listing the names seen."""
    spans = list(spans)
    found = named(spans, name)
    assert len(found) == 1, f"expected one {name!r} span, got {len(found)}: {names(spans)}"
    return found[0]


def names(spans: Iterable[Any]) -> list[str]:
    """Every span name, in start order."""
    return [s.name for s in sorted(spans, key=lambda s: s.start_time)]


def parent_of(span: Any, spans: Iterable[Any]) -> Any | None:
    """The span's parent among ``spans``, or None."""
    if span.parent is None:
        return None
    return next((s for s in spans if s.context.span_id == span.parent.span_id), None)


def is_child(child: Any, parent: Any) -> bool:
    """Whether ``child``'s parent is ``parent`` (same trace, parent span id)."""
    return (
        child.parent is not None
        and child.parent.span_id == parent.context.span_id
        and child.context.trace_id == parent.context.trace_id
    )


def children(parent: Any, spans: Iterable[Any]) -> list[Any]:
    """The direct children of ``parent``, in start order."""
    return sorted((s for s in spans if is_child(s, parent)), key=lambda s: s.start_time)


def descendants(parent: Any, spans: Sequence[Any]) -> list[Any]:
    """Every span under ``parent``, at any depth."""
    found: list[Any] = []
    todo = [parent]
    while todo:
        current = todo.pop()
        kids = children(current, spans)
        found += kids
        todo += kids
    return found


def is_descendant(span: Any, ancestor: Any, spans: Sequence[Any]) -> bool:
    """Whether ``span`` is anywhere under ``ancestor``."""
    return any(s.context.span_id == span.context.span_id for s in descendants(ancestor, spans))


def attrs(span: Any) -> dict[str, Any]:
    """A span's attributes as a plain dict."""
    return dict(span.attributes or {})


# --- metrics ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Point:
    """One metric data point: the metric's name and unit, the point's attributes and the point."""

    name: str
    unit: str
    attributes: dict[str, Any]
    point: Any


def collect(reader: Any) -> list[Point]:
    """Collects the reader once (DELTA: the points since the fixture drained it)."""
    data = reader.get_metrics_data()
    points: list[Point] = []
    if data is None:
        return points
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                for point in metric.data.data_points:
                    attributes = dict(point.attributes or {})
                    points.append(Point(metric.name, metric.unit or "", attributes, point))
    return points


def points_named(points: Iterable[Point], name: str) -> list[Point]:
    """The points of the metric ``name``."""
    return [p for p in points if p.name == name]


def metric_names(points: Iterable[Point]) -> list[str]:
    """The distinct metric names seen, sorted."""
    return sorted({p.name for p in points})


# --- the fake pricer over HTTP ----------------------------------------------------------------


def fixture_body(name: str) -> Any:
    """The recorded body of tests/fixtures/<name>.json (a fresh copy each call)."""
    raw = json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return raw["body"]


def pricer_handler(*, price_422_first_season: int | None = 1985) -> Handler:
    """A pricer: GET /cities and POST /price from the fixtures.

    A /price request whose ``firstSeasonYear`` is ``price_422_first_season`` gets the recorded
    422 (``error_422_seasons_1985_1995``); any other /price gets the recorded OU price.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cities":
            return httpx.Response(200, json=fixture_body("cities"))
        if request.url.path == "/price":
            body = json.loads(request.content)
            if body.get("firstSeasonYear") == price_422_first_season:
                return httpx.Response(422, json=fixture_body("error_422_seasons_1985_1995"))
            return httpx.Response(200, json=fixture_body("price_london_jan_k400_target_ou"))
        return httpx.Response(404, json={"error": "not_found", "message": request.url.path})

    return handler


def route_pricer(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> None:
    """Gives every httpx client created without a transport a MockTransport on ``handler``."""
    transport = httpx.MockTransport(handler)

    def patched(original: Callable[..., None]) -> Callable[..., None]:
        def init(self: Any, *args: Any, **kwargs: Any) -> None:
            if kwargs.get("transport") is None:
                kwargs["transport"] = transport
            original(self, *args, **kwargs)

        return init

    monkeypatch.setattr(httpx.Client, "__init__", patched(httpx.Client.__init__))
    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched(httpx.AsyncClient.__init__))


# --- no content -------------------------------------------------------------------------------


def _texts(value: Any) -> list[str]:
    if isinstance(value, str | bytes):
        return [value.decode() if isinstance(value, bytes) else value]
    if isinstance(value, Sequence):
        return [t for v in value for t in _texts(v)]
    return [str(value)]


def telemetry_texts(spans: Sequence[Any], points: Sequence[Point]) -> list[tuple[str, str]]:
    """Every text a run put in telemetry, as (where, text).

    Span names, attribute values (sequences included), event names and attributes, link
    attributes and status descriptions, and every metric data point's attribute values.
    """
    found: list[tuple[str, str]] = []
    for span in spans:
        found.append((f"span name {span.name!r}", span.name))
        for key, value in attrs(span).items():
            found += [(f"{span.name} attribute {key}", t) for t in _texts(value)]
        for event in span.events:
            found.append((f"{span.name} event", event.name))
            for key, value in dict(event.attributes or {}).items():
                found += [(f"{span.name} event attribute {key}", t) for t in _texts(value)]
        for link in span.links:
            for key, value in dict(link.attributes or {}).items():
                found += [(f"{span.name} link attribute {key}", t) for t in _texts(value)]
        if span.status.description:
            found.append((f"{span.name} status", span.status.description))
    for p in points:
        for key, value in p.attributes.items():
            found += [(f"metric {p.name} attribute {key}", t) for t in _texts(value)]
    return found


def leaks(
    spans: Sequence[Any], points: Sequence[Point], known: Sequence[str], allowed: Iterable[str]
) -> list[str]:
    """Where a known content string appears in telemetry; texts equal to an allowed one pass."""
    allowed_set = set(allowed)
    found = []
    for where, text in telemetry_texts(spans, points):
        if text in allowed_set:
            continue
        found += [
            f"{where}: {text!r} contains {k!r}" for k in known if k.casefold() in text.casefold()
        ]
    return found


# --- a whole eval run (evals/__main__._run, where eval.run and eval.grade are written) ---------


async def run_eval(
    out: Path,
    cases: Sequence[Any],
    client: Any,
    prices: Any,
    *,
    model: str,
    system: str = "plain",
    provider: str = "bedrock",
) -> int:
    """Runs ``_run`` (the CLI's shared run) with ``--no-judge`` against ``PRICER_URL``.

    The caller routes httpx to a fake pricer first (`route_pricer`). ``provider`` is ``bedrock``
    or ``ollama``, with the run metadata `main` would give it.
    """
    from weather_pricer_mcp.config import Settings
    from weather_pricer_mcp.evals.__main__ import _run, parse_args
    from weather_pricer_mcp.evals.runner import CaseRunner, run_case

    argv = ["run", "--model", model, "--no-judge", "--system", system, "--provider", provider]
    case_runner: CaseRunner = run_case
    if system == "agent":
        from weather_pricer_mcp.agent.graph import run_agent_case

        case_runner = run_agent_case
    meta_fields: dict[str, Any] = {"region": "eu-west-1"}
    if provider == "ollama":
        meta_fields = {
            "region": "",
            "provider": "ollama",
            "ollama_version": "0.40.21",
            "model_digest": "d" * 64,
            "options": {"num_ctx": 32768, "temperature": 0, "seed": 42},
        }
    return await _run(
        parse_args(argv),
        list(cases),
        prices,
        Settings(pricer_url=PRICER_URL),
        client,
        out,
        effort="medium",
        meta_fields=meta_fields,
        case_runner=case_runner,
    )


def result_lines(out: Path) -> list[dict[str, Any]]:
    """The ``result`` part of each line of ``out``/transcripts.jsonl, in order."""
    lines = (out / "transcripts.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["result"] for line in lines if line.strip()]
