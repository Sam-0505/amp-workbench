"""Bounded, payload-free projection of one experiment's infrastructure trace."""
import json
import math
import re
import urllib.error
import urllib.request
from datetime import datetime

from .telemetry import trace_id

JAEGER = "http://127.0.0.1:16686/api/v3/traces/"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_LOCAL_BYTES = 32 * 1024 * 1024
MAX_LOCAL_FILES = 128
MAX_DIRECTORY_ENTRIES = 4096
MAX_LINE_BYTES = 256 * 1024
MAX_SPANS = 1000
ACTIVE = {"queued", "running", "cancelling"}
HEX_ID = re.compile(r"^[0-9a-f]{16}$")
STAGES = {
    "workbench.experiment.submit": ("Submit experiment", "api"),
    "workbench.queue.wait": ("Wait in queue", "queue"),
    "workbench.gpu.wait": ("Acquire GPU", "gpu"),
    "workbench.experiment.execute": ("Execute experiment", "worker"),
    "amp.execute": ("Run AMP", "execution"),
    "amp.manipulation": ("AMP task runner", "execution"),
    "amp.simulator.prepare": ("Prepare simulator", "simulator"),
    "amp.agent.episode": ("Run agent episode", "execution"),
    "amp.model.request": ("Model request", "model"),
    "amp.tool.execute": ("Execute tool", "tool"),
    "workbench.report.build": ("Build evaluation report", "worker"),
}
SAFE_ATTRIBUTES = {
    "workbench.mode", "workbench.status", "amp.mode", "amp.harness", "amp.model", "amp.turn",
    "amp.tool.name", "amp.tool.error", "amp.model.attempts", "amp.agent.exit_code", "process.exit.code",
    "gen_ai.request.model", "gen_ai.provider.name", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
    "http.request.method", "http.response.status_code",
}
SUMMARY_STAGES = {
    "queue_wait_s": "workbench.queue.wait", "gpu_wait_s": "workbench.gpu.wait",
    "amp_execution_s": "amp.execute", "simulator_s": "amp.simulator.prepare",
    "model_s": "amp.model.request", "tool_s": "amp.tool.execute",
}


def _identifier(value):
    value = str(value or "").removeprefix("0x").lower()
    return value if HEX_ID.fullmatch(value) and value != "0" * 16 else None


def _attributes(values):
    if isinstance(values, dict):
        raw = values
    elif isinstance(values, list):
        raw = {}
        for item in values:
            if not isinstance(item, dict) or not isinstance(item.get("value"), dict):
                continue
            value = item["value"]
            for kind in ("stringValue", "boolValue", "intValue", "doubleValue"):
                if kind in value:
                    try:
                        raw[item.get("key")] = int(value[kind]) if kind == "intValue" else float(value[kind]) if kind == "doubleValue" else value[kind]
                    except (ValueError, TypeError, OverflowError):
                        pass
                    break
    else:
        raw = {}
    safe = {key: value[:180] if isinstance(value, str) else value for key, value in raw.items()
            if key in SAFE_ATTRIBUTES and isinstance(value, (str, int, float, bool))
            and (not isinstance(value, float) or math.isfinite(value))}
    error_class = raw.get("error.type")
    if isinstance(error_class, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,127}", error_class):
        safe["error.type"] = error_class
    return safe


def _timestamp(value, nano=False):
    if nano:
        number = int(value)
    else:
        number = int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() * 1_000_000_000)
    if number < 0:
        raise ValueError("invalid span timestamp")
    return number


def _stage(name):
    if name in STAGES:
        return name, *STAGES[name]
    if isinstance(name, str) and re.fullmatch(r"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|OTHER) /[a-zA-Z0-9_/{}/.-]{0,160}", name):
        return name, "Receive experiment" if name == "POST /api/experiments" else "API request", "api"
    return "other", "Execution stage", "other"


def _normalize(raw, service, expected_trace, *, otlp):
    if not isinstance(raw, dict):
        return None
    context = raw if otlp else raw.get("context") or {}
    actual_trace = str(context.get("traceId" if otlp else "trace_id", "")).removeprefix("0x").lower()
    if actual_trace != expected_trace:
        return None
    identifier = _identifier(context.get("spanId" if otlp else "span_id"))
    if not identifier:
        return None
    try:
        start = _timestamp(raw.get("startTimeUnixNano" if otlp else "start_time"), otlp)
        end = _timestamp(raw.get("endTimeUnixNano" if otlp else "end_time"), otlp)
    except (ValueError, TypeError, OverflowError):
        return None
    if end < start:
        return None
    name, label, category = _stage(raw.get("name"))
    status = raw.get("status") or {}
    code = status.get("code" if otlp else "status_code") if isinstance(status, dict) else None
    normalized_status = "error" if code in (2, "2", "ERROR", "STATUS_CODE_ERROR") else "ok" if code in (1, "1", "OK", "STATUS_CODE_OK") else "unset"
    attributes = _attributes(raw.get("attributes"))
    if attributes.get("amp.tool.error") is True:
        normalized_status = "error"
    service = service if service in {"amp-workbench-api", "amp-workbench-worker", "amp-execution"} else "other"
    return {"id": identifier, "parent_id": _identifier(raw.get("parentSpanId" if otlp else "parent_id")),
            "name": name, "label": label, "service": service, "category": category,
            "duration_s": round((end - start) / 1_000_000_000, 9), "status": normalized_status,
            "attributes": attributes, "_start": start, "_end": end}


def _jaeger_spans(identifier):
    """The endpoint and trace ID are server-owned; redirects cannot change the host."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(JAEGER + identifier, timeout=1.5) as response:
            payload = response.read(MAX_RESPONSE_BYTES + 1)
        if len(payload) > MAX_RESPONSE_BYTES:
            return [], True
        document = json.loads(payload)
        resources = document.get("result", {}).get("resourceSpans", [])
        spans = []
        for resource in resources:
            attributes = resource.get("resource", {}).get("attributes", [])
            service = next((item.get("value", {}).get("stringValue") for item in attributes if item.get("key") == "service.name"), "other")
            for scope in resource.get("scopeSpans", []):
                for raw in scope.get("spans", []):
                    span = _normalize(raw, service, identifier, otlp=True)
                    if span:
                        spans.append(span)
        return spans, False
    except (OSError, ValueError, TypeError, AttributeError):
        return [], False


def _local_spans(directory, identifier):
    spans, candidates, scanned, limited = [], [], 0, False
    # Ignore symlinks and any file outside the service-owned directory. Only the
    # known SDK exporter files are eligible; operation logs are never projected.
    if directory.is_symlink() or not directory.is_dir():
        return [], False
    try:
        for path in directory.iterdir():
            scanned += 1
            if scanned > MAX_DIRECTORY_ENTRIES:
                limited = True
                break
            if not path.name.startswith(("api-", "worker-", "amp-")) or ".jsonl" not in path.name or path.is_symlink() or not path.is_file():
                continue
            candidates.append((path.stat().st_mtime_ns, path))
    except OSError:
        return [], False
    candidates.sort(key=lambda pair: (pair[0], pair[1].name), reverse=True)
    limited |= len(candidates) > MAX_LOCAL_FILES
    remaining = MAX_LOCAL_BYTES
    needle = identifier.encode("ascii")
    for _, path in candidates[:MAX_LOCAL_FILES]:
        if remaining <= 0:
            limited = True
            break
        try:
            with path.open("rb") as source:
                while remaining > 0:
                    line = source.readline(min(MAX_LINE_BYTES, remaining) + 1)
                    if not line:
                        break
                    remaining -= len(line)
                    if len(line) > MAX_LINE_BYTES or remaining < 0:
                        limited = True
                        break
                    if not line.endswith(b"\n") or needle not in line:
                        continue
                    try:
                        raw = json.loads(line)
                        service = raw.get("resource", {}).get("attributes", {}).get("service.name", "other")
                        span = _normalize(raw, service, identifier, otlp=False)
                        if span:
                            spans.append(span)
                    except (ValueError, TypeError, AttributeError):
                        continue
        except OSError:
            continue
    return spans, limited


def build_trace_view(settings, run):
    identifier = trace_id(run.spec.get("_trace_context") or {})
    result = {"trace_id": identifier, "state": "not_recorded" if not identifier else "pending" if run.status in ACTIVE else "unavailable",
              "source": None, "duration_s": None, "span_count": 0, "service_count": 0, "truncated": False, "spans": [],
              "summary": {key: None for key in SUMMARY_STAGES}}
    if not identifier:
        return result
    spans, limited = _jaeger_spans(identifier)
    source = "jaeger"
    if not spans:
        spans, local_limited = _local_spans(settings.data / "telemetry", identifier)
        limited |= local_limited
        source = "local"
    if not spans:
        result["truncated"] = limited
        return result
    # A rotated local file or exporter retry may contain the same span twice.
    spans = list({span["id"]: span for span in spans}.values())
    spans.sort(key=lambda span: (span["_start"], -span["_end"], span["id"]))
    began = min(span["_start"] for span in spans)
    ended = max(span["_end"] for span in spans)
    for key, stage in SUMMARY_STAGES.items():
        durations = [span["duration_s"] for span in spans if span["name"] == stage]
        if durations:
            result["summary"][key] = round(sum(durations), 9)
    result.update(state="ready", source=source, duration_s=round((ended - began) / 1_000_000_000, 9),
                  span_count=len(spans), service_count=len({span["service"] for span in spans}),
                  truncated=limited or len(spans) > MAX_SPANS)
    for span in spans[:MAX_SPANS]:
        start, _ = span.pop("_start"), span.pop("_end")
        result["spans"].append({**span, "start_offset_s": round((start - began) / 1_000_000_000, 9)})
    return result
