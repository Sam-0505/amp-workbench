"""Optional operational tracing for workbench-owned AMP processes.

The original AMP environment needs no OpenTelemetry dependency to run normally.
Only explicit workbench launches enable these spans; existing AMP trace files remain
the detailed agent record. Telemetry deliberately excludes prompts and tool payloads.
"""
from contextlib import contextmanager
import logging
import os
from pathlib import Path
import threading


log = logging.getLogger(__name__)
_pid = None
_provider = None
_tracer = None
_attempted = None


class _NoopSpan:
    def set_attribute(self, *_):
        pass


def initialize():
    """Create an independent SDK provider in this process, or leave tracing off."""
    global _pid, _provider, _tracer, _attempted
    pid = os.getpid()
    if _pid == pid and _provider is not None:
        return _provider
    if _pid != pid:
        # Never flush/shutdown an inherited exporter after fork: its locks/threads
        # belong to the parent. Each process writes its own file and SDK instance.
        _pid, _provider, _tracer, _attempted = pid, None, None, None
    directory = os.environ.get("WORKBENCH_TELEMETRY_DIR")
    parent = os.environ.get("WORKBENCH_TRACEPARENT")
    if not directory or not parent:
        return None
    attempted = (pid, directory, parent)
    if _attempted == attempted:
        return None
    _attempted = attempted
    provider = None
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

        class LocalExporter(SpanExporter):
            def __init__(self):
                self.path = Path(directory) / f"amp-{pid}.jsonl"
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.lock = threading.Lock()

            def export(self, spans):
                try:
                    payload = "".join(span.to_json(indent=None) + "\n" for span in spans)
                    with self.lock:
                        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                            stream.write(payload)
                    return SpanExportResult.SUCCESS
                except Exception:
                    log.warning("Local AMP telemetry export failed; evaluation continues.")
                    return SpanExportResult.FAILURE

            def shutdown(self):
                pass

        provider = TracerProvider(resource=Resource.create({
            "service.name": "amp-execution", "service.namespace": "amp-workbench",
            "service.version": "0.1.0", "process.pid": pid,
        }))
        provider.add_span_processor(SimpleSpanProcessor(LocalExporter()))
        endpoint = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            provider.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=endpoint, timeout=2, headers={}),
                max_queue_size=1024, max_export_batch_size=128,
                schedule_delay_millis=1000, export_timeout_millis=3000))
        _provider, _tracer = provider, provider.get_tracer("amp.routing.telemetry", "0.1.0")
        return provider
    except Exception:
        if provider is not None:
            try:
                provider.shutdown()
            except Exception:
                pass
        log.warning("AMP operational tracing is unavailable; evaluation continues.")
        return None


@contextmanager
def span(name, **attributes):
    """Trace safe caller-selected metadata, without exception messages or stack traces."""
    if initialize() is None:
        yield _NoopSpan()
        return
    from opentelemetry import trace
    from opentelemetry.trace import Status, StatusCode
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    context = None
    if not trace.get_current_span().get_span_context().is_valid:
        context = TraceContextTextMapPropagator().extract({
            "traceparent": os.environ.get("WORKBENCH_TRACEPARENT", ""),
        })
    safe = {key: value for key, value in attributes.items() if value is not None}
    experiment_id = os.environ.get("WORKBENCH_EXPERIMENT_ID")
    if experiment_id:
        safe["amp.experiment.id"] = experiment_id
    with _tracer.start_as_current_span(name, context=context, attributes=safe,
                                      record_exception=False, set_status_on_exception=False) as current:
        try:
            yield current
        except BaseException as error:
            current.set_attribute("error.type", type(error).__name__)
            current.set_status(Status(StatusCode.ERROR))
            raise


def propagated_environment():
    """Pass the current span, rather than a stale launcher parent, to children."""
    if initialize() is None:
        return {}
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    carrier = {}
    TraceContextTextMapPropagator().inject(carrier)
    return {"WORKBENCH_TRACEPARENT": carrier["traceparent"]} if carrier.get("traceparent") else {}


@contextmanager
def child_environment():
    """Publish a launcher span to subprocesses started from its worker threads."""
    values = propagated_environment()
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def shutdown():
    """Flush this process's finished spans; never operate on a parent's provider."""
    global _provider, _tracer, _attempted
    if _pid == os.getpid() and _provider is not None:
        try:
            _provider.shutdown()
        except Exception:
            log.warning("AMP telemetry shutdown failed; evaluation is unaffected.")
    _provider, _tracer, _attempted = None, None, None
