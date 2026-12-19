"""Shared fixtures for every test directory.

Spec 009 (owner-approved change to this shared file): the OpenTelemetry fixtures. The global
tracer and meter providers can be set only once per process, so a session fixture sets them to an
in-memory exporter and reader; the per-test ``otel_spans`` and ``otel_metrics`` fixtures clear
them first. Metrics use DELTA temporality, so each test sees only its own data points. No test may
export: ``OTEL_EXPORTER_OTLP_ENDPOINT`` is removed from the environment of every test (and so of
the subprocesses it starts).
"""

from collections.abc import Iterator
from typing import Any

import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _no_otlp_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's shell can never make a test (or its subprocesses) export telemetry."""
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)


@pytest.fixture(scope="session")
def otel_providers() -> Iterator[tuple[Any, Any]]:
    """Sets the global providers once: spans to memory, metrics to an in-memory DELTA reader.

    Skips when the ``[observability]`` extra (the SDK) is not installed.
    """
    pytest.importorskip("opentelemetry.sdk")
    from opentelemetry import metrics, trace
    from opentelemetry.sdk.metrics import (
        Counter,
        Histogram,
        MeterProvider,
        ObservableCounter,
        ObservableGauge,
        ObservableUpDownCounter,
        UpDownCounter,
        _Gauge,
    )
    from opentelemetry.sdk.metrics.export import AggregationTemporality, InMemoryMetricReader
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    kinds = (
        Counter,
        UpDownCounter,
        Histogram,
        _Gauge,
        ObservableCounter,
        ObservableUpDownCounter,
        ObservableGauge,
    )
    reader = InMemoryMetricReader(
        preferred_temporality={kind: AggregationTemporality.DELTA for kind in kinds}
    )
    meter_provider = MeterProvider(metric_readers=[reader])
    exporter = InMemorySpanExporter()
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(meter_provider)
    assert trace.get_tracer_provider() is tracer_provider, "a tracer provider was already set"
    assert metrics.get_meter_provider() is meter_provider, "a meter provider was already set"
    yield exporter, reader
    tracer_provider.shutdown()
    meter_provider.shutdown()


@pytest.fixture
def otel_spans(otel_providers: tuple[Any, Any]) -> Any:
    """The in-memory span exporter, cleared: ``get_finished_spans()`` holds this test's spans."""
    exporter, _ = otel_providers
    exporter.clear()
    return exporter


@pytest.fixture
def otel_metrics(otel_providers: tuple[Any, Any]) -> Any:
    """The in-memory metric reader, drained: its next collection holds this test's points."""
    _, reader = otel_providers
    reader.get_metrics_data()
    return reader
