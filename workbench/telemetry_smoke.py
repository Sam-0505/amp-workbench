"""Verify real API -> Redis/RQ -> original AMP -> Jaeger, without paid requests."""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8765/api"
VIEWER = "http://127.0.0.1:16686"


def request(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.load(response)


def main():
    request(VIEWER + "/api/v3/services")
    health = request(BASE + "/health")
    assert all(health[key] == "ready" for key in ("database", "broker", "worker")), health
    config = request(BASE + "/configurations", {"name": "OpenTelemetry integration · GPT-4.1",
                     "preset_id": "assistive_full", "model": "tamu-strong", "max_model_calls": 2, "episode_timeout_s": 180})
    run = request(BASE + "/experiments", {"name": "OpenTelemetry preflight · no model calls", "config_id": config["id"],
                  "tasks": ["cube_lifting"], "episodes": 1, "episode_start": 0, "mode": "preflight"})
    deadline = time.monotonic() + 120
    while run["status"] in {"queued", "running", "cancelling"} and time.monotonic() < deadline:
        time.sleep(0.5)
        run = request(BASE + f"/experiments/{run['id']}")
    assert run["status"] == "completed", run
    assert run["report"] is None
    assert run["trace_id"]
    expected = {"POST /api/experiments", "workbench.experiment.submit", "workbench.queue.wait",
                "workbench.experiment.execute", "workbench.gpu.wait", "amp.execute", "amp.manipulation"}
    deadline = time.monotonic() + 45
    names, services = set(), set()
    while time.monotonic() < deadline:
        try:
            document = request(VIEWER + f"/api/v3/traces/{run['trace_id']}")
            resources = document.get("result", {}).get("resourceSpans", [])
            spans = [span for resource in resources for scope in resource.get("scopeSpans", []) for span in scope.get("spans", [])]
            names = {span["name"] for span in spans}
            services = {attribute["value"]["stringValue"] for resource in resources
                        for attribute in resource.get("resource", {}).get("attributes", []) if attribute["key"] == "service.name"}
            if expected <= names:
                break
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
        time.sleep(0.5)
    assert expected <= names, {"missing": sorted(expected - names), "found": sorted(names)}
    assert not {"amp.model.request", "amp.simulator.prepare"} & names
    assert not any(attribute["key"].startswith("gen_ai.") for span in spans for attribute in span.get("attributes", [])), "Preflight must not be classified as a model call"
    assert {"amp-workbench-api", "amp-workbench-worker", "amp-execution"} <= services, services
    evidence = {"experiment_id": run["id"], "trace_id": run["trace_id"], "status": run["status"],
                "viewer_url": VIEWER + "/trace/" + run["trace_id"], "span_names": sorted(names),
                "services": sorted(services), "no_model_calls": True, "no_simulator": True}
    target = Path(__file__).resolve().parents[1] / ".local/workbench/telemetry-verification.json"
    target.write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
