"""Friendly trace projection is bounded, read-only and limited to one experiment."""
from io import BytesIO
import json
from types import SimpleNamespace

import pytest

from amp_workbench import trace_view

TRACE = "0123456789abcdef0123456789abcdef"
PARENT = f"00-{TRACE}-0123456789abcdef-01"
JAEGER_READER = trace_view._jaeger_spans


def run(status="completed", traced=True):
    return SimpleNamespace(status=status, spec={"_trace_context": {"traceparent": PARENT}} if traced else {})


def sdk_span(name="amp.execute", *, identifier="1234567890abcdef", parent=None, trace=TRACE,
             start="2026-12-06T12:00:01Z", end="2026-12-06T12:00:03Z", status="UNSET", attributes=None):
    return {"name": name, "context": {"trace_id": "0x" + trace, "span_id": "0x" + identifier},
            "parent_id": "0x" + parent if parent else None, "start_time": start, "end_time": end,
            "status": {"status_code": status, "description": "private error message"},
            "attributes": attributes or {}, "events": [{"name": "private tool arguments"}],
            "resource": {"attributes": {"service.name": "amp-workbench-worker"}}}


def local_file(settings, spans, name="worker-1.jsonl"):
    directory = settings.data / "telemetry"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    target.write_text("".join(json.dumps(span) + "\n" for span in spans))
    return target


@pytest.fixture(autouse=True)
def no_real_viewer(monkeypatch):
    monkeypatch.setattr(trace_view, "_jaeger_spans", lambda _: ([], False))


def test_historical_run_does_not_contact_viewer(settings, monkeypatch):
    def unexpected(_):
        raise AssertionError("Historical records have no operational trace")
    monkeypatch.setattr(trace_view, "_jaeger_spans", unexpected)
    result = trace_view.build_trace_view(settings, run(traced=False))
    assert result["state"] == "not_recorded"
    assert result["trace_id"] is None
    assert result["spans"] == []
    assert all(value is None for value in result["summary"].values())


@pytest.mark.parametrize(("status", "state"), [("queued", "pending"), ("running", "pending"), ("completed", "unavailable"), ("failed", "unavailable")])
def test_no_finished_spans_distinguishes_waiting_from_unavailable(settings, status, state):
    result = trace_view.build_trace_view(settings, run(status=status))
    assert result["state"] == state
    assert result["source"] is None
    assert result["duration_s"] is None


def test_local_fallback_keeps_trace_tree_and_hides_payloads(settings):
    local_file(settings, [sdk_span("amp.execute", parent="1111111111111111", attributes={"amp.model": "protected.gpt-4.1",
                              "prompt": "private prompt", "exception.message": "private error message"}),
                          sdk_span("workbench.experiment.execute", identifier="1111111111111111",
                                   start="2026-12-06T12:00:00Z", end="2026-12-06T12:00:04Z"),
                          sdk_span(trace="ffffffffffffffffffffffffffffffff")])
    result = trace_view.build_trace_view(settings, run())
    assert result["state"] == "ready"
    assert result["source"] == "local"
    assert result["span_count"] == 2
    assert result["duration_s"] == 4
    assert result["summary"]["amp_execution_s"] == 2
    assert result["summary"]["model_s"] is None
    child = result["spans"][1]
    assert child["parent_id"] == result["spans"][0]["id"]
    assert child["start_offset_s"] == 1
    assert child["label"] == "Run AMP"
    assert child["attributes"] == {"amp.model": "protected.gpt-4.1"}
    assert "private" not in json.dumps(result)


def test_bad_lines_rotations_duplicate_spans_and_error_statuses(settings):
    target = local_file(settings, [sdk_span("amp.tool.execute", attributes={"amp.tool.name": "python", "amp.tool.error": True})])
    with target.open("a") as stream:
        stream.write("not json\n")
        stream.write(json.dumps(sdk_span(end="2026-12-06T11:00:00Z")) + "\n")
        stream.write(json.dumps(sdk_span(identifier="not-an-id")) + "\n")
    local_file(settings, [sdk_span("amp.tool.execute", attributes={"amp.tool.name": "python", "amp.tool.error": True})], name="worker-1.jsonl.1")
    result = trace_view.build_trace_view(settings, run())
    assert result["span_count"] == 1
    assert result["spans"][0]["status"] == "error"
    assert result["summary"]["tool_s"] == 2


def test_response_and_local_read_limits_are_reported(settings, monkeypatch):
    local_file(settings, [sdk_span(identifier=f"{index + 1:016x}") for index in range(5)])
    monkeypatch.setattr(trace_view, "MAX_SPANS", 2)
    result = trace_view.build_trace_view(settings, run())
    assert result["span_count"] == 5
    assert len(result["spans"]) == 2
    assert result["truncated"] is True
    monkeypatch.setattr(trace_view, "MAX_LOCAL_BYTES", 20)
    result = trace_view.build_trace_view(settings, run())
    assert result["state"] == "unavailable"
    assert result["truncated"] is True


def test_symlink_and_non_sdk_logs_are_not_read(settings, tmp_path):
    root = settings.data / "telemetry"
    root.mkdir(parents=True)
    external = tmp_path / "private.jsonl"
    external.write_text(json.dumps(sdk_span()) + "\n")
    (root / "worker-linked.jsonl").symlink_to(external)
    (root / "operations-1.jsonl").write_text(external.read_text())
    assert trace_view.build_trace_view(settings, run())["state"] == "unavailable"


def test_jaeger_otlp_projection_uses_fixed_endpoint_and_safe_fields(settings, monkeypatch):
    document = {"result": {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "amp-execution"}}]},
                 "scopeSpans": [{"spans": [{"traceId": TRACE, "spanId": "1234567890abcdef", "parentSpanId": "1111111111111111",
                     "name": "amp.model.request", "startTimeUnixNano": "1000000000", "endTimeUnixNano": "3500000000",
                     "status": {"code": 2, "message": "private failure text"},
                     "attributes": [{"key": "gen_ai.usage.input_tokens", "value": {"intValue": "128"}},
                                    {"key": "gen_ai.request.model", "value": {"stringValue": "protected.gpt-4.1"}},
                                    {"key": "prompt", "value": {"stringValue": "private prompt"}}]}]}]}]}}
    calls = []
    class Opener:
        def open(self, url, timeout):
            calls.append((url, timeout))
            return BytesIO(json.dumps(document).encode())
    monkeypatch.setattr(trace_view.urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(trace_view, "_jaeger_spans", JAEGER_READER)
    result = trace_view.build_trace_view(settings, run())
    assert calls == [(trace_view.JAEGER + TRACE, 1.5)]
    assert result["source"] == "jaeger"
    assert result["duration_s"] == 2.5
    assert result["summary"]["model_s"] == 2.5
    assert result["spans"][0]["status"] == "error"
    assert result["spans"][0]["attributes"]["gen_ai.usage.input_tokens"] == 128
    assert "private" not in json.dumps(result)


def test_error_class_is_allowed_without_exception_message_or_payload():
    assert trace_view._attributes({"error.type": "RuntimeError", "exception.message": "private"}) == {"error.type": "RuntimeError"}
    assert trace_view._attributes({"error.type": "RuntimeError: private response"}) == {}


def test_infrastructure_route_checks_ownership_and_historical_state(client, config):
    run_data = client.post("/api/experiments", json={"name": "Awaiting trace", "config_id": config.id}).json()
    response = client.get(f"/api/experiments/{run_data['id']}/infrastructure")
    assert response.status_code == 200
    assert response.json()["trace_id"] == run_data["trace_id"]
    # The API submission spans are already finished in its independent local exporter.
    assert response.json()["state"] == "ready"
    assert client.get("/api/experiments/not-a-run/infrastructure").status_code == 404
