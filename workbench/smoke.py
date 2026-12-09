"""Exercise the real local API/queue. --live adds ONE bounded simulator/model episode."""
import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    args = parser.parse_args()

    def request(method, route, body=None, key=None):
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        req = urllib.request.Request(args.url + route, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"{method} {route}: {error.code} {error.read().decode()}") from error

    def wait(run_id, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = request("GET", f"/api/experiments/{run_id}")
            if run["status"] in {"completed", "failed", "cancelled", "interrupted"}:
                return run
            time.sleep(1)
        raise TimeoutError(f"Experiment {run_id} did not finish in {timeout}s")

    health = request("GET", "/api/health")
    assert health["database"] == health["broker"] == health["worker"] == "ready", health
    configs = request("GET", "/api/configurations")
    config = next((c for c in configs if c["name"] == "GPT-4.1 · bounded evaluation"), None)
    if not config:
        config = request("POST", "/api/configurations", {"name": "GPT-4.1 · bounded evaluation", "model": "tamu-strong",
                                                          "max_model_calls": 8, "max_output_tokens": 4096, "episode_timeout_s": 180})
    spec = {"name": "Queue / AMP preflight verification", "config_id": config["id"], "tasks": ["cube_lifting"], "mode": "preflight"}
    key = "smoke-preflight-" + config["id"]
    first = request("POST", "/api/experiments", spec, key)
    repeated = request("POST", "/api/experiments", spec, key)
    assert first["id"] == repeated["id"], "duplicate submission launched a second experiment"
    preflight = wait(first["id"], timeout=90)
    assert preflight["status"] == "completed" and preflight["report"] is None, preflight

    available = {r["relative_path"] for r in request("GET", "/api/imports")}
    imports = []
    names = {"cheap": "GPT-4.1", "strong": "GPT-5.4", "staged": "Previous router"}
    splits = {"development": "Development", "heldout_states": "Held-out states", "heldout_tasks": "Held-out tasks"}
    primary = {}
    for split, title in splits.items():
        for arm, model in names.items():
            path = f"cube-variants-v1/{split}/{arm}"
            if path not in available:
                continue
            row = request("POST", "/api/imports", {"relative_path": path, "name": f"{title} · {model}"})
            assert row["status"] == "completed", row["message"]
            imports.append({"id": row["id"], "name": row["name"], "episodes": row["report"]["summary"]["episodes"]})
            if split == "heldout_tasks":
                primary[arm] = row["id"]
    comparison = None
    if "cheap" in primary and "strong" in primary:
        comparison = request("POST", "/api/comparisons", {"baseline_id": primary["cheap"], "candidate_id": primary["strong"]})
        assert comparison["decision"] in {"pass", "fail"}, comparison
    live = None
    if args.live:
        row = request("POST", "/api/experiments", {**spec, "name": "Live integration · cube lifting · GPT-4.1", "mode": "evaluation"}, "smoke-live-" + config["id"])
        print(f"Live simulator episode: {row['id']}", flush=True)
        live = wait(row["id"], timeout=480)
        assert live["status"] == "completed", live
    result = {"health": health, "idempotency_verified": True, "preflight_id": preflight["id"], "imports": imports,
              "imported_episodes": sum(r["episodes"] for r in imports), "comparison": comparison,
              "live": {"id": live["id"], "status": live["status"], "summary": live["report"]["summary"]} if live else None}
    output = Path(__file__).resolve().parents[1] / ".local/workbench/verification.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
