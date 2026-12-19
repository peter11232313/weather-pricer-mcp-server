"""OpenTelemetry traces and metrics (spec 009): names, start-up and small helpers.

Every span name, attribute key and metric name lives here. Spans and instruments come from the
OpenTelemetry API, which is a no-op until a provider is set: `configure_telemetry` sets one only
when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set, and needs the ``[observability]`` extra (the SDK and
the OTLP exporter) for that.

No content goes into telemetry: only ids, names, counts, durations and status. Error spans get
``error.type`` and status ERROR without a description, and exceptions are never recorded, so a
pricer or model message cannot leak through them.
"""

import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.trace import Link, Span, SpanContext, SpanKind, Status, StatusCode

from weather_pricer_mcp.errors import PricerMcpError

ENDPOINT_VARIABLE = "OTEL_EXPORTER_OTLP_ENDPOINT"
SERVICE_NAME_VARIABLE = "OTEL_SERVICE_NAME"
DEFAULT_SERVICE_NAME = "weather-pricer-mcp"
INSTALL_HINT = 'pip install -e ".[observability]"'

# --- span names (the HTTP, chat and execute_tool names carry a method, path, model or tool) ------
SPAN_EVAL_RUN = "eval.run"
SPAN_EVAL_CASE = "eval.case"
SPAN_EVAL_GRADE = "eval.grade"
SPAN_AGENT_PLAN = "agent.plan"
SPAN_AGENT_GUARD = "agent.guard"
OPERATION_CHAT = "chat"
OPERATION_EXECUTE_TOOL = "execute_tool"

# --- attribute keys ------------------------------------------------------------------------------
ERROR_TYPE = "error.type"
GEN_AI_OPERATION_NAME = "gen_ai.operation.name"
GEN_AI_PROVIDER_NAME = "gen_ai.provider.name"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"
GEN_AI_USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
GEN_AI_USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
GEN_AI_TOKEN_TYPE = "gen_ai.token.type"
GEN_AI_TOOL_NAME = "gen_ai.tool.name"
GEN_AI_TOOL_CALL_ID = "gen_ai.tool.call.id"
HTTP_REQUEST_METHOD = "http.request.method"
HTTP_RESPONSE_STATUS_CODE = "http.response.status_code"
URL_PATH = "url.path"
SERVER_ADDRESS = "server.address"
SERVER_PORT = "server.port"
EVAL_SYSTEM = "eval.system"
EVAL_RUN_ID = "eval.run.id"
EVAL_RUN_CASE_COUNT = "eval.run.case_count"
EVAL_RUN_REPEATS = "eval.run.repeats"
EVAL_RUN_JUDGED = "eval.run.judged"
EVAL_CASE_ID = "eval.case.id"
EVAL_CASE_CATEGORY = "eval.case.category"
EVAL_CASE_REPEAT = "eval.case.repeat"
EVAL_CASE_OUTCOME = "eval.case.outcome"
EVAL_CASE_PASSED = "eval.case.passed"
AGENT_PLAN_IN_SCOPE = "agent.plan.in_scope"
AGENT_GUARD_REJECTED = "agent.guard_rejected"
AGENT_GUARD_DIFFERENCES = "agent.guard.differences"

# --- error.type values of our own ------------------------------------------------------------
ERROR_MODEL = "model_error"
ERROR_TOOL = "tool_error"
ERROR_INVALID_ARGUMENTS = "invalid_arguments"
ERROR_PLAN_INVALID = "plan_invalid"
ERROR_STOP_REASON = "stop_reason"

# --- metric names (Prometheus: dots to underscores, unit s adds _seconds, counters _total) -----
METRIC_TOKEN_USAGE = "gen_ai.client.token.usage"
METRIC_OPERATION_DURATION = "gen_ai.client.operation.duration"
METRIC_MCP_DURATION = "mcp.server.operation.duration"
METRIC_CASE_COUNT = "eval.case.count"
METRIC_GUARD_REJECTIONS = "agent.guard.rejections"
METRIC_COST = "eval.cost_estimate_usd"

TOOL_NAME_LIMIT = 64
"""A tool name comes from the model; longer ones are cut before they reach telemetry."""

_PROVIDER_NAMES = {"bedrock": "aws.bedrock", "ollama": "ollama"}
# Local model turns take minutes: the default buckets stop at 10 s.
_DURATION_BUCKETS = [0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, 1200, 1800]
# A down collector delays exit by at most about this long per exporter (default 10 s, retried).
_EXPORT_TIMEOUT_S = 5
_TOKEN_BUCKETS = [1, 4, 16, 64, 256, 1024, 4096, 16384, 65536, 262144]

tracer = trace.get_tracer("weather_pricer_mcp")
_meter = metrics.get_meter("weather_pricer_mcp")

token_usage = _meter.create_histogram(
    METRIC_TOKEN_USAGE,
    unit="{token}",
    description="Tokens per model turn, by gen_ai.token.type.",
    explicit_bucket_boundaries_advisory=_TOKEN_BUCKETS,
)
operation_duration = _meter.create_histogram(
    METRIC_OPERATION_DURATION,
    unit="s",
    description="Duration of a model turn.",
    explicit_bucket_boundaries_advisory=_DURATION_BUCKETS,
)
mcp_duration = _meter.create_histogram(
    METRIC_MCP_DURATION,
    unit="s",
    description="Duration of an MCP tool call on the server.",
    explicit_bucket_boundaries_advisory=_DURATION_BUCKETS,
)
case_count = _meter.create_counter(
    METRIC_CASE_COUNT, unit="{case}", description="Graded case results, by outcome and passed."
)
guard_rejections = _meter.create_counter(
    METRIC_GUARD_REJECTIONS, unit="{call}", description="Tool calls the agent's guard stopped."
)
cost_estimate = _meter.create_gauge(
    METRIC_COST, unit="{USD}", description="A run's estimated model cost (priced models only)."
)


class TelemetryConfigError(PricerMcpError):
    """Telemetry was asked for (the endpoint is set) but cannot start."""


@dataclass(frozen=True)
class RunLabels:
    """The eval run a span or metric belongs to, set by `run_labels`.

    Attributes:
        system: ``plain`` or ``agent``.
        provider: The OpenTelemetry provider name (``aws.bedrock``, ``ollama``).
        model: The model id.
        run_id: The run's id (its output directory's name).
        case_spans: ``(case id, repeat)`` to the span context of its ``eval.case`` span, filled
            by the runner so ``eval.grade`` can link to it.
    """

    system: str
    provider: str
    model: str
    run_id: str
    case_spans: dict[tuple[str, int], SpanContext] = field(default_factory=dict)

    def metric_attributes(self) -> dict[str, str]:
        """The labels every eval metric carries."""
        return {
            EVAL_SYSTEM: self.system,
            GEN_AI_REQUEST_MODEL: self.model,
            EVAL_RUN_ID: self.run_id,
        }


_labels: ContextVar[RunLabels | None] = ContextVar("weather_pricer_mcp_run_labels", default=None)


def provider_name(provider: str) -> str:
    """The OpenTelemetry ``gen_ai.provider.name`` for a CLI provider (``bedrock``, ``ollama``)."""
    return _PROVIDER_NAMES.get(provider, provider)


@contextmanager
def run_labels(*, system: str, provider: str, model: str, run_id: str) -> Iterator[RunLabels]:
    """Labels the spans and metrics written inside the block with the eval run.

    Args:
        system: ``plain`` or ``agent``.
        provider: The CLI provider (``bedrock``, ``ollama``).
        model: The model id.
        run_id: The run's id.

    Yields:
        The labels, current until the block ends.
    """
    labels = RunLabels(system, provider_name(provider), model, run_id)
    token = _labels.set(labels)
    try:
        yield labels
    finally:
        _labels.reset(token)


def current_labels() -> RunLabels | None:
    """The labels of the eval run in progress, or None outside one."""
    return _labels.get()


def eval_attributes() -> dict[str, str]:
    """The current run's metric labels, or none outside a run."""
    labels = current_labels()
    return labels.metric_attributes() if labels else {}


def tool_name(name: str) -> str:
    """A tool name as it may appear in telemetry (cut to `TOOL_NAME_LIMIT` characters)."""
    return name[:TOOL_NAME_LIMIT]


@contextmanager
def span(
    name: str,
    *,
    kind: SpanKind = SpanKind.INTERNAL,
    attributes: Mapping[str, Any] | None = None,
    links: Sequence[Link] | None = None,
) -> Iterator[Span]:
    """Starts a current span that records no exception and sets no status on one.

    An exception still ends the span; the caller marks the error with `mark_error`.

    Args:
        name: The span name.
        kind: The span kind.
        attributes: The attributes known at the start.
        links: Links to other spans.

    Yields:
        The span.
    """
    with tracer.start_as_current_span(
        name,
        kind=kind,
        attributes=dict(attributes or {}),
        links=links,
        record_exception=False,
        set_status_on_exception=False,
    ) as current:
        yield current


def mark_error(current: Span, error_type: str) -> None:
    """Sets ``error.type`` and status ERROR, with no description (no content in telemetry)."""
    current.set_attribute(ERROR_TYPE, error_type)
    current.set_status(Status(StatusCode.ERROR))


@dataclass(frozen=True)
class TelemetryHandle:
    """The providers `configure_telemetry` set; `shutdown` flushes and stops them.

    Attributes:
        tracer_provider: The SDK tracer provider.
        meter_provider: The SDK meter provider.
    """

    tracer_provider: Any
    meter_provider: Any

    def shutdown(self) -> None:
        """Exports what is buffered, then stops both providers."""
        self.tracer_provider.shutdown()
        self.meter_provider.shutdown()


def build_providers(env: Mapping[str, str]) -> TelemetryHandle:
    """Builds SDK providers exporting over OTLP/HTTP to ``{endpoint}/v1/traces`` and ``…/metrics``.

    Pure: sets no global provider.

    Args:
        env: The environment: ``OTEL_EXPORTER_OTLP_ENDPOINT`` and, optionally,
            ``OTEL_SERVICE_NAME`` (default ``weather-pricer-mcp``).

    Returns:
        The providers.

    Raises:
        ImportError: The SDK or the exporter is not installed.
    """
    from opentelemetry.exporter.otlp.proto.http import metric_exporter, trace_exporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    endpoint = env.get(ENDPOINT_VARIABLE, "").strip().rstrip("/")
    service = env.get(SERVICE_NAME_VARIABLE, "").strip() or DEFAULT_SERVICE_NAME
    resource = Resource.create({"service.name": service})
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(
            trace_exporter.OTLPSpanExporter(
                endpoint=f"{endpoint}/v1/traces", timeout=_EXPORT_TIMEOUT_S
            )
        )
    )
    reader = PeriodicExportingMetricReader(
        metric_exporter.OTLPMetricExporter(
            endpoint=f"{endpoint}/v1/metrics", timeout=_EXPORT_TIMEOUT_S
        )
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
    return TelemetryHandle(tracer_provider, meter_provider)


def configure_telemetry(env: Mapping[str, str]) -> TelemetryHandle | None:
    """Starts exporting when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set; otherwise does nothing.

    Args:
        env: The environment (``os.environ``).

    Returns:
        The handle to shut down on exit, or None when the endpoint is unset or blank (the API
        stays a no-op and the SDK is not imported). If something else set a global provider
        first (``opentelemetry-instrument``), the API keeps that one and only logs a warning.

    Raises:
        TelemetryConfigError: The endpoint is set but the ``[observability]`` extra is missing.
    """
    if not env.get(ENDPOINT_VARIABLE, "").strip():
        return None
    try:
        handle = build_providers(env)
    except ImportError as e:
        raise TelemetryConfigError(
            f"{ENDPOINT_VARIABLE} is set but the OpenTelemetry SDK is not installed; "
            f"install it with: {INSTALL_HINT}"
        ) from e
    trace.set_tracer_provider(handle.tracer_provider)
    metrics.set_meter_provider(handle.meter_provider)
    return handle


def with_telemetry(env: Mapping[str, str], body: Callable[[], int]) -> int:
    """Runs an entry point's ``body`` with telemetry started, and flushes it however it ends.

    Args:
        env: The environment (``os.environ``).
        body: The entry point's work; returns its exit code.

    Returns:
        The body's exit code, or 2 (with ``error: ...`` on stderr, before the body runs) when the
        endpoint is set but the ``[observability]`` extra is missing.
    """
    try:
        handle = configure_telemetry(env)
    except TelemetryConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:
        return body()
    finally:
        if handle is not None:
            handle.shutdown()
