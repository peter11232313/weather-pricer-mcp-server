"""Spec 009 "Off by default" and AC7: `configure_telemetry` is a no-op without
``OTEL_EXPORTER_OTLP_ENDPOINT``; `build_providers` names the service and sends to
``{endpoint}/v1/traces`` and ``{endpoint}/v1/metrics``; with the endpoint set but no SDK, every
entry point exits 2 naming the ``[observability]`` extra, without a traceback.

`configure_telemetry` sets global providers, so it runs for real only in subprocesses. The OTLP
exporters are replaced by recording subclasses that never send. No network: the subprocesses
point every URL at 127.0.0.1:9, where nothing listens.
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ENDPOINT = "http://collector.test:4318"
UNREACHABLE = "http://127.0.0.1:9"
EXTRA = 'pip install -e ".[observability]"'


@pytest.fixture
def recorded_exporters(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, str]]]:
    """Replaces the OTLP HTTP exporters with subclasses that record their endpoint and never send.

    Yields:
        ``(kind, endpoint)`` per exporter created, kind ``traces`` or ``metrics``.
    """
    pytest.importorskip("opentelemetry.exporter.otlp.proto.http")
    from opentelemetry.exporter.otlp.proto.http import metric_exporter, trace_exporter
    from opentelemetry.sdk.metrics.export import MetricExportResult
    from opentelemetry.sdk.trace.export import SpanExportResult

    created: list[tuple[str, str]] = []

    class SpanSpy(trace_exporter.OTLPSpanExporter):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created.append(("traces", self._endpoint))

        def export(self, spans: Any) -> SpanExportResult:
            return SpanExportResult.SUCCESS

    class MetricSpy(metric_exporter.OTLPMetricExporter):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created.append(("metrics", self._endpoint))

        def export(self, metrics_data: Any, *args: Any, **kwargs: Any) -> MetricExportResult:
            return MetricExportResult.SUCCESS

    monkeypatch.setattr(trace_exporter, "OTLPSpanExporter", SpanSpy)
    monkeypatch.setattr(metric_exporter, "OTLPMetricExporter", MetricSpy)
    yield created


def _providers(built: Any) -> tuple[Any, Any]:
    """The TracerProvider and MeterProvider among `build_providers`' result."""
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.trace import TracerProvider

    parts = list(built) if isinstance(built, tuple | list) else list(vars(built).values())
    (tracer,) = [p for p in parts if isinstance(p, TracerProvider)]
    (meter,) = [p for p in parts if isinstance(p, MeterProvider)]
    return tracer, meter


# --- off by default -------------------------------------------------------------------------


@pytest.mark.parametrize("env", [{}, {"OTEL_EXPORTER_OTLP_ENDPOINT": "  "}], ids=["unset", "blank"])
def test_configure_telemetry_without_endpoint_returns_none_and_creates_no_exporter(
    env: dict[str, str], recorded_exporters: list[tuple[str, str]]
) -> None:
    from weather_pricer_mcp.telemetry import configure_telemetry

    assert configure_telemetry(env) is None
    assert recorded_exporters == []


def test_configure_telemetry_endpoint_without_sdk_raises_naming_the_extra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from weather_pricer_mcp.errors import PricerMcpError
    from weather_pricer_mcp.telemetry import TelemetryConfigError, configure_telemetry

    for name in [
        m for m in sys.modules if m.startswith(("opentelemetry.sdk", "opentelemetry.exporter"))
    ]:
        monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setitem(sys.modules, "opentelemetry.sdk", None)

    with pytest.raises(TelemetryConfigError, match=r'pip install -e "\.\[observability\]"'):
        configure_telemetry({"OTEL_EXPORTER_OTLP_ENDPOINT": UNREACHABLE})
    assert issubclass(TelemetryConfigError, PricerMcpError)


# --- build_providers ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "service"),
    [
        ({}, "weather-pricer-mcp"),
        ({"OTEL_SERVICE_NAME": "eval-laptop"}, "eval-laptop"),
    ],
    ids=["default", "overridden"],
)
def test_build_providers_service_name_defaults_to_weather_pricer_mcp(
    env: dict[str, str], service: str, recorded_exporters: list[tuple[str, str]]
) -> None:
    from weather_pricer_mcp.telemetry import build_providers

    tracer, meter = _providers(build_providers({"OTEL_EXPORTER_OTLP_ENDPOINT": ENDPOINT, **env}))
    try:
        assert tracer.resource.attributes["service.name"] == service
    finally:
        tracer.shutdown()
        meter.shutdown()


def test_build_providers_exports_to_v1_traces_and_v1_metrics_of_the_endpoint(
    recorded_exporters: list[tuple[str, str]],
) -> None:
    from weather_pricer_mcp.telemetry import build_providers

    tracer, meter = _providers(build_providers({"OTEL_EXPORTER_OTLP_ENDPOINT": ENDPOINT}))
    tracer.shutdown()
    meter.shutdown()

    assert sorted(recorded_exporters) == [
        ("metrics", f"{ENDPOINT}/v1/metrics"),
        ("traces", f"{ENDPOINT}/v1/traces"),
    ]


# --- AC7: endpoint set, SDK missing, every entry point --------------------------------------

_NO_SDK = """
import runpy, sys

sys.modules["opentelemetry.sdk"] = None  # as if the [observability] extra were not installed
module = sys.argv[1]
sys.argv = [module, *sys.argv[2:]]
runpy.run_module(module, run_name="__main__", alter_sys=True)
"""

ENTRY_POINTS = {
    "server": ("weather_pricer_mcp", ["--transport", "stdio"]),
    "evals": (
        "weather_pricer_mcp.evals",
        ["run", "--provider", "ollama", "--no-judge", "--ollama-url", UNREACHABLE],
    ),
    "agent": ("weather_pricer_mcp.agent", ["How much?", "--ollama-url", UNREACHABLE]),
    "retrieval": ("weather_pricer_mcp.retrieval", ["check", "--index", "no-such-index"]),
}


@pytest.mark.parametrize("entry", list(ENTRY_POINTS))
def test_entry_point_endpoint_without_sdk_exits_2_naming_the_extra_without_traceback(
    entry: str, tmp_path: Path
) -> None:
    module, argv = ENTRY_POINTS[entry]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OTEL_", "OLLAMA_"))}
    env |= {"OTEL_EXPORTER_OTLP_ENDPOINT": UNREACHABLE, "PRICER_URL": UNREACHABLE}
    try:
        done = subprocess.run(
            [sys.executable, "-c", _NO_SDK, module, *argv],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            cwd=tmp_path,
            env=env,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"{module} did not exit within 120 s with the endpoint set and no SDK")

    assert done.returncode == 2, done.stderr
    assert EXTRA in done.stderr
    assert "Traceback" not in done.stderr
