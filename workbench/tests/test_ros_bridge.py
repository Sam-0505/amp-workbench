import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest


source = Path(__file__).resolve().parents[2] / "ros_ws/src/amp_routing_ros/scripts/workbench_bridge.py"
spec = importlib.util.spec_from_file_location("workbench_ros_bridge", source)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


@pytest.fixture
def configuration():
    return {"id": "fixed-config", "snapshot": {"routing": {"policy": "cheap"}}}


def goal(**overrides):
    return SimpleNamespace(**({"suite": "manipulation", "policy": "cheap", "tasks": ["cube_stack"],
                               "episodes": 1, "output_name": "ROS preflight", "dry_run": True} | overrides))


def test_ros_goal_preserves_mode_and_fixed_configuration(configuration):
    request = goal()
    assert bridge.validate_goal(request, configuration) is None
    assert bridge.goal_body(request, configuration["id"]) == {
        "name": "ROS preflight", "config_id": "fixed-config", "tasks": ["cube_stack"],
        "episodes": 1, "episode_start": 0, "mode": "preflight"}
    assert bridge.goal_body(goal(dry_run=False), "fixed-config")["mode"] == "evaluation"


@pytest.mark.parametrize("overrides", [
    {"policy": "strong"}, {"suite": "primitives"}, {"tasks": ["cube_stack", "cube_stack"]},
    {"tasks": ["unknown"]}, {"episodes": 0}, {"episodes": 6},
    {"tasks": list(bridge.TASKS), "episodes": 5}, {"output_name": "../../other-job"},
])
def test_ros_goals_cannot_change_saved_policy_or_bypass_task_limits(configuration, overrides):
    assert bridge.validate_goal(goal(**overrides), configuration)


@pytest.mark.parametrize("url", ["https://127.0.0.1:8765", "http://example.com", "http://user:secret@localhost", "http://localhost/path", "http://localhost?token=secret"])
def test_bridge_accepts_only_local_api_origins(url):
    with pytest.raises(ValueError):
        bridge.WorkbenchAPI(url)


def test_http_client_carries_idempotency_key_and_configuration_lookup(configuration):
    captured = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            payload = json.dumps([configuration]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            captured.append((self.path, self.headers.get("Idempotency-Key"), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(202)
            self.end_headers()
            self.wfile.write(b'{"id":"run-123"}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api = bridge.WorkbenchAPI(f"http://127.0.0.1:{server.server_port}")
        assert api.configuration("fixed-config") == configuration
        with pytest.raises(ValueError, match="saved workbench"):
            api.configuration("missing")
        body = bridge.goal_body(goal(), "fixed-config")
        assert api.request("POST", "/api/experiments", body, key="ros-test") == {"id": "run-123"}
        assert captured == [("/api/experiments", "ros-test", body)]
        assert api.experiment_link("run-123").endswith("/?run=run-123")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
