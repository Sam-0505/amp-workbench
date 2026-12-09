"""Context survives durable delivery; telemetry never contains application payloads."""
import json
import sys
import time
from pathlib import Path

import pytest
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client.parser import text_string_to_metric_families

from amp_workbench.db import Experiment
from amp_workbench.telemetry import Telemetry, trace_id

REPO = Path(__file__).resolve().parents[2]
PARENT = "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"


def samples(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    return [sample for family in text_string_to_metric_families(response.text) for sample in family.samples]


def test_api_parent_route_templates_and_no_payload_capture(client, config):
    exporter = InMemorySpanExporter()
    client.app.state.telemetry.provider.add_span_processor(SimpleSpanProcessor(exporter))
    response = client.post("/api/experiments?api_key=never-export-this", headers={
        "traceparent": PARENT, "baggage": "credential=never-export-this", "Authorization": "Bearer never-export-this"},
        json={"name": "never-export-this", "config_id": config.id, "mode": "preflight"})
    assert response.status_code == 202
    run = response.json()
    assert response.headers["x-trace-id"] == run["trace_id"] == PARENT.split("-")[1]
    assert set(run["spec"]["_trace_context"]) == {"traceparent"}
    client.get(f"/api/experiments/{run['id']}?secret=never-export-this")
    spans = exporter.get_finished_spans()
    submit = next(span for span in spans if span.name == "workbench.experiment.submit")
    request = next(span for span in spans if span.name == "POST /api/experiments")
    assert request.parent.span_id == int(PARENT.split("-")[2], 16)
    assert submit.parent.span_id == request.context.span_id
    assert run["spec"]["_trace_context"]["traceparent"].split("-")[2] == f"{submit.context.span_id:016x}"
    assert "GET /api/experiments/{run_id}" in {span.name for span in spans}
    assert "never-export-this" not in "".join(span.to_json() for span in spans)


def test_idempotent_submission_keeps_original_trace_context(client, config):
    payload = {"name": "Replay", "config_id": config.id, "mode": "preflight"}
    original = client.post("/api/experiments", json=payload, headers={"Idempotency-Key": "traced-replay", "traceparent": PARENT}).json()
    replay = client.post("/api/experiments", json=payload, headers={"Idempotency-Key": "traced-replay"}).json()
    assert original["id"] == replay["id"]
    assert replay["trace_id"] == original["trace_id"]
    assert replay["spec"]["_trace_context"] == original["spec"]["_trace_context"]


def test_metrics_use_durable_counts_and_bounded_labels(client, config, store):
    run = client.post("/api/experiments", json={"name": "Private run name", "config_id": config.id, "mode": "evaluation"}).json()
    client.get(f"/api/experiments/{run['id']}")
    observed = samples(client)
    assert any(sample.name == "workbench_experiments" for sample in observed), repr(observed)
    queued = next(sample for sample in observed if sample.name == "workbench_experiments" and sample.labels == {
        "mode": "evaluation", "origin": "workbench", "status": "queued"})
    assert queued.value == 1
    duration = next(sample for sample in observed if sample.name == "workbench_http_server_duration_seconds_count"
                    and sample.labels.get("http_route") == "/api/experiments/{run_id}")
    assert duration.value == 1
    assert all(run["id"] not in str(sample.labels) and "Private run name" not in str(sample.labels) for sample in observed)
    with store.session() as session:
        row = session.get(Experiment, run["id"])
        row.status, row.finished_at = "completed", time.time()
        row.report = {"summary": {"input_tokens": 100, "output_tokens": 10, "model_requests": 2, "api_error_events": 0}}
    observed = samples(client)
    assert next(sample.value for sample in observed if sample.name == "workbench_experiments" and sample.labels == {
        "mode": "evaluation", "origin": "workbench", "status": "queued"}) == 0
    assert next(sample.value for sample in observed if sample.name == "workbench_recorded_usage" and sample.labels == {
        "kind": "model_requests", "origin": "workbench"}) == 2
    # Scrapes do not double-count usage or increment the instrumented HTTP request count.
    again = samples(client)
    assert next(sample.value for sample in again if sample.name == "workbench_recorded_usage" and sample.labels == {
        "kind": "model_requests", "origin": "workbench"}) == 2
    assert not any(sample.labels.get("http_route") == "/metrics" for sample in again)


@pytest.mark.skipif(sys.platform != "linux", reason="AMP worker runs in Linux/WSL")
def test_preflight_connects_api_worker_and_original_amp(client, config, store, settings, monkeypatch):
    from amp_workbench import worker
    if not Path(settings.amp_python).is_file():
        pytest.skip("original AMP environment unavailable")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    monkeypatch.setenv("PYTHONPATH", f"{REPO / 'workbench'}:{REPO / 'src'}")
    run = client.post("/api/experiments", json={"name": "Traced preflight", "config_id": config.id, "mode": "preflight"}).json()
    worker.execute(run["id"])
    assert client.get(f"/api/experiments/{run['id']}").json()["status"] == "completed"
    spans = [json.loads(line) for path in (settings.data / "telemetry").glob("*.jsonl")
             if not path.name.startswith("operations-") for line in path.read_text().splitlines()]
    selected = [span for span in spans if span["context"]["trace_id"] == "0x" + run["trace_id"]]
    names = {span["name"] for span in selected}
    assert {"POST /api/experiments", "workbench.experiment.submit", "workbench.queue.wait",
            "workbench.experiment.execute", "workbench.gpu.wait", "amp.execute", "amp.manipulation"} <= names
    parent = next(span for span in selected if span["name"] == "amp.execute")
    child = next(span for span in selected if span["name"] == "amp.manipulation")
    assert child["parent_id"] == parent["context"]["span_id"]
    assert not {"amp.model.request", "amp.simulator.prepare"} & names
    assert not any(key.startswith("gen_ai.") for span in selected for key in span["attributes"])
    assert all(span["parent_id"] is None or span["parent_id"] in {entry["context"]["span_id"] for entry in selected} for span in selected)


@pytest.mark.skipif(sys.platform != "linux", reason="AMP worker runs in Linux/WSL")
def test_failed_execution_exports_error_type_without_error_message(client, config, settings, monkeypatch):
    from amp_workbench import worker
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    def broken(*_):
        raise RuntimeError("do-not-export-error-payload")
    monkeypatch.setattr(worker, "run_command", broken)
    run = client.post("/api/experiments", json={"name": "Failure", "config_id": config.id, "mode": "preflight"}).json()
    with pytest.raises(RuntimeError):
        worker.execute(run["id"])
    payload = "\n".join(path.read_text() for path in (settings.data / "telemetry").glob("*.jsonl"))
    assert "do-not-export-error-payload" not in payload
    spans = [json.loads(line) for line in payload.splitlines() if '"name"' in line]
    failed = next(span for span in spans if span["name"] == "workbench.experiment.execute")
    assert failed["status"]["status_code"] == "ERROR"
    assert failed["attributes"]["error.type"] == "RuntimeError"


def test_exporter_failure_does_not_change_application_result(settings):
    class OfflineExporter(SpanExporter):
        def export(self, spans):
            raise ConnectionError("simulated collector failure")
        def shutdown(self):
            pass
    telemetry = Telemetry(settings, "test", exporter=OfflineExporter())
    try:
        with telemetry.span("workbench.test"):
            result = 42
        assert result == 42
    finally:
        telemetry.shutdown()
    assert trace_id({"traceparent": "invalid"}) is None


def test_unwritable_telemetry_storage_does_not_break_durable_submission(settings, store, config):
    from fastapi.testclient import TestClient
    from amp_workbench.api import create_app
    directory = settings.data / "telemetry"
    directory.parent.mkdir(parents=True, exist_ok=True)
    directory.write_text("A file blocks telemetry storage, even for privileged test processes.")
    with TestClient(create_app(settings, store)) as client:
        response = client.post("/api/experiments", json={"name": "Storage unavailable", "config_id": config.id})
        assert response.status_code == 202
        assert response.json()["trace_id"]
        assert client.get(f"/api/experiments/{response.json()['id']}").json()["status"] == "queued"
