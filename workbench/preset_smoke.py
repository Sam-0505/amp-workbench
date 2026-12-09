"""Validate all architecture presets through the real queue without model/simulator calls."""
import json
from pathlib import Path
import time
import urllib.request

from amp_workbench.configurations import execution_digest
from amp_workbench.settings import Settings


def request(method, path, body=None, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    req = urllib.request.Request("http://127.0.0.1:8765/api" + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=90) as response:
        return json.load(response)


def main():
    settings = Settings()
    before = execution_digest(settings.root)
    results = []
    for preset in request("GET", "/catalog")["presets"]:
        config = request("POST", "/configurations", {"name": f"Architecture baseline · {preset['name']}",
                         "preset_id": preset["id"], "model": "tamu-strong", "max_model_calls": 16, "episode_timeout_s": 180})
        run = request("POST", "/experiments", {"name": f"Preset preflight · {preset['name']}", "config_id": config["id"],
                      "tasks": ["cube_lifting"], "episodes": 1, "episode_start": 0, "mode": "preflight"},
                      "preset-preflight-" + config["id"])
        deadline = time.monotonic() + 120
        while run["status"] in {"queued", "running", "cancelling"} and time.monotonic() < deadline:
            time.sleep(0.5)
            run = request("GET", f"/experiments/{run['id']}")
        assert run["status"] == "completed", run
        manifest = request("GET", f"/experiments/{run['id']}/artifact?path=preflight.json")
        assert manifest["harness"] == preset["harness"], manifest
        assert manifest["reset_protocol"] == config["snapshot"]["task_protocol"]
        assert run["report"] is None
        results.append({"preset": preset["id"], "harness": manifest["harness"], "harness_version": manifest["harness_version"],
                        "configuration_id": config["id"], "experiment_id": run["id"], "status": run["status"]})
        print(json.dumps(results[-1]), flush=True)
    assert execution_digest(settings.root) == before, "Generated harness cache changed the source fingerprint"
    target = settings.data / "preset-verification.json"
    target.write_text(json.dumps({"no_model_calls": True, "no_simulator": True, "source_unchanged": True, "presets": results}, indent=2))


if __name__ == "__main__":
    main()
