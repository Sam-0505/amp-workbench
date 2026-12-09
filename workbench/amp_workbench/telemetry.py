"""Explicit, payload-free instrumentation across HTTP, durable jobs and subprocesses."""
import json
import logging
import os
import time
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.metrics import Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import CollectorRegistry, generate_latest
from sqlalchemy import func, select

from .db import Experiment

PROPAGATOR = TraceContextTextMapPropagator()
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
STATUSES = {"queued", "running", "cancelling", "completed", "failed", "cancelled", "interrupted"}


def carrier(context=None):
    """Only W3C trace context; never baggage, credentials or arbitrary headers."""
    result = {}
    PROPAGATOR.inject(result, context=context)
    return result


def parent_context(saved):
    return PROPAGATOR.extract({key: str(saved[key])[:512] for key in ("traceparent", "tracestate") if saved.get(key)})


def trace_id(saved):
    context = trace.get_current_span(parent_context(saved)).get_span_context()
    return f"{context.trace_id:032x}" if context.is_valid else None


def safe_error(span, error):
    # Exception messages/stacks can contain model responses, request data or credentials.
    kind = type(error).__name__
    span.set_attribute("error.type", kind)
    span.add_event("exception", {"exception.type": kind})
    span.set_status(Status(StatusCode.ERROR))


class LocalSpanExporter(SpanExporter):
    """Bounded JSONL per process; usable even when the optional OTLP backend is offline."""
    def __init__(self, directory, role):
        self.handler = None
        try:
            directory.mkdir(parents=True, exist_ok=True)
            self.handler = RotatingFileHandler(directory / f"{role}-{os.getpid()}.jsonl",
                                               maxBytes=10 * 1024 * 1024, backupCount=2, encoding="utf-8", delay=True)
            self.handler.setFormatter(logging.Formatter("%(message)s"))
        except OSError:
            logging.getLogger(__name__).warning("Local telemetry storage unavailable; application continues.")

    def export(self, spans):
        if self.handler is None:
            return SpanExportResult.FAILURE
        for span in spans:
            record = logging.LogRecord("workbench.telemetry", logging.INFO, "", 0, span.to_json(indent=None), (), None)
            self.handler.handle(record)
        return SpanExportResult.SUCCESS

    def shutdown(self):
        if self.handler:
            self.handler.close()


class Telemetry:
    def __init__(self, settings, role, *, exporter=None):
        # Construct in each RQ work horse, never in its forking parent. Do not set a
        # global provider: tests and separate apps must not share exporters or state.
        self.settings = settings
        resource = Resource.create({"service.name": f"amp-workbench-{role}", "service.version": "0.1.0"})
        self.provider = TracerProvider(resource=resource, shutdown_on_exit=False)
        self.provider.add_span_processor(SimpleSpanProcessor(exporter or LocalSpanExporter(settings.data / "telemetry", role)))
        endpoint = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
        if endpoint:
            self.provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=2),
                                                                schedule_delay_millis=500, export_timeout_millis=2000))
        self.tracer = self.provider.get_tracer("amp_workbench", "0.1.0")
        self.log_handler = None
        self.meter_provider = None

    @contextmanager
    def span(self, name, *, context=None, kind=SpanKind.INTERNAL, attributes=None):
        with self.tracer.start_as_current_span(name, context=context, kind=kind, attributes=attributes,
                                               record_exception=False, set_status_on_exception=False) as span:
            try:
                yield span
            except BaseException as error:
                safe_error(span, error)
                raise

    def environment(self, span=None):
        context = trace.set_span_in_context(span) if span is not None else None
        saved = carrier(context)
        return {"WORKBENCH_TRACEPARENT": saved.get("traceparent", ""),
                "WORKBENCH_TELEMETRY_DIR": str(self.settings.data / "telemetry")}

    def event(self, name, **fields):
        """A structured operational log; callers supply identifiers/statuses only."""
        try:
            self._event(name, **fields)
        except Exception:
            logging.getLogger(__name__).warning("Operational telemetry log unavailable; application continues.")

    def _event(self, name, **fields):
        if self.log_handler is None:
            directory = self.settings.data / "telemetry"
            directory.mkdir(parents=True, exist_ok=True)
            self.log_handler = RotatingFileHandler(directory / f"operations-{os.getpid()}.jsonl",
                                                   maxBytes=5 * 1024 * 1024, backupCount=2, encoding="utf-8", delay=True)
            self.log_handler.setFormatter(logging.Formatter("%(message)s"))
        context = trace.get_current_span().get_span_context()
        payload = {"time": time.time(), "event": name, "trace_id": f"{context.trace_id:032x}",
                   "span_id": f"{context.span_id:016x}", **fields}
        self.log_handler.handle(logging.LogRecord("workbench.operations", logging.INFO, "", 0, json.dumps(payload), (), None))

    def setup_metrics(self, store):
        self.registry = CollectorRegistry()
        reader = PrometheusMetricReader(registry=self.registry, scope_info_enabled=False)
        self.meter_provider = MeterProvider(resource=self.provider.resource, metric_readers=[reader], shutdown_on_exit=False)
        meter = self.meter_provider.get_meter("amp_workbench")
        self.http_duration = meter.create_histogram("workbench.http.server.duration", unit="s", description="HTTP server duration; route templates only")
        self.http_requests = meter.create_counter("workbench.http.server.requests", description="HTTP requests handled by this API process")

        def jobs(_):
            with store.session() as session:
                rows = session.execute(select(Experiment.status, Experiment.mode, Experiment.origin, func.count()).group_by(
                    Experiment.status, Experiment.mode, Experiment.origin)).all()
            counts = {(status, mode, origin): count for status, mode, origin, count in rows}
            return [Observation(counts.get((status, mode, origin), 0), {"status": status, "mode": mode, "origin": origin})
                    for status in sorted(STATUSES) for mode in ("preflight", "evaluation") for origin in ("workbench", "imported")]

        def queue_age(_):
            with store.session() as session:
                oldest = session.scalar(select(func.min(Experiment.created_at)).where(Experiment.status == "queued"))
            return [Observation(max(0, time.time() - oldest) if oldest else 0)]

        def usage(_):
            keys = ("input_tokens", "output_tokens", "model_requests", "api_error_events")
            with store.session() as session:
                rows = session.execute(select(Experiment.origin, *(func.sum(Experiment.report["summary"][key].as_integer()) for key in keys))
                                       .where(Experiment.report.is_not(None)).group_by(Experiment.origin)).all()
            return [Observation(value or 0, {"origin": origin, "kind": key})
                    for origin, *values in rows if origin in {"workbench", "imported"} for key, value in zip(keys, values)]

        def guarded(callback):
            def observe(options):
                try:
                    return callback(options)
                except Exception:
                    # Missing samples are preferable to fabricated zero workload.
                    return []
            return observe

        meter.create_observable_gauge("workbench.experiments", callbacks=[guarded(jobs)], description="Durable experiment counts, including explicit zero states")
        meter.create_observable_gauge("workbench.queue.oldest.age", callbacks=[guarded(queue_age)], unit="s", description="Oldest queued experiment age")
        meter.create_observable_gauge("workbench.recorded.usage", callbacks=[guarded(usage)], description="Reported usage in persisted reports; historical imports separate, partial provider usage possible")

        def database_up(_):
            try:
                with store.session() as session:
                    session.execute(select(1))
                return [Observation(1)]
            except Exception:
                return [Observation(0)]
        meter.create_observable_gauge("workbench.database.up", callbacks=[database_up], description="Database reachable during scrape")

    def metrics(self):
        return generate_latest(self.registry)

    def shutdown(self):
        for cleanup in (lambda: self.provider.force_flush(timeout_millis=3000), self.provider.shutdown,
                        self.meter_provider.shutdown if self.meter_provider else lambda: None,
                        self.log_handler.close if self.log_handler else lambda: None):
            try:
                cleanup()
            except Exception:
                logging.getLogger(__name__).warning("Telemetry cleanup failed; application state is unaffected.")


class HTTPTracingMiddleware:
    """ASGI middleware avoids capturing headers, query strings, bodies or raw paths."""
    def __init__(self, app, telemetry):
        self.app, self.telemetry = app, telemetry

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/metrics":
            return await self.app(scope, receive, send)
        method = scope["method"] if scope["method"] in METHODS else "OTHER"
        headers = {key.decode("ascii"): value.decode("ascii", errors="ignore") for key, value in scope.get("headers", [])
                   if key in (b"traceparent", b"tracestate")}
        began, status = time.monotonic(), 500
        with self.telemetry.span(f"HTTP {method}", context=parent_context(headers), kind=SpanKind.SERVER,
                                 attributes={"http.request.method": method}) as span:
            async def traced_send(message):
                nonlocal status
                if message["type"] == "http.response.start":
                    status = message["status"]
                    message = {**message, "headers": [*message.get("headers", []),
                               (b"x-trace-id", f"{span.get_span_context().trace_id:032x}".encode("ascii"))]}
                await send(message)
            try:
                await self.app(scope, receive, traced_send)
            finally:
                route = getattr(scope.get("route"), "path", "/unmatched")
                # StaticFiles mounts are one route, not one label per asset/file.
                span.update_name(f"{method} {route}")
                span.set_attributes({"http.route": route, "http.response.status_code": status})
                if status >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                labels = {"http.request.method": method, "http.route": route, "http.response.status_code": status}
                self.telemetry.http_requests.add(1, labels)
                self.telemetry.http_duration.record(time.monotonic() - began, labels)
