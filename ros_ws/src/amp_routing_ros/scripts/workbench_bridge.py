#!/usr/bin/env python3
"""ROS action adapter for the workbench's durable experiment queue.

The workbench owns execution and artifacts. This node never starts a simulator or
loads model credentials; it submits the same jobs as the browser application.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


TASKS = {"cube_lifting", "cube_stack", "cube_restack", "cube_relocate_stack", "cube_select_stack"}
TERMINAL = {"completed", "failed", "cancelled", "interrupted"}


class WorkbenchAPI:
    def __init__(self, base_url, timeout=5):
        parts = urllib.parse.urlsplit(base_url)
        if (parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1"}
                or parts.username or parts.password or parts.path not in {"", "/"}
                or parts.query or parts.fragment):
            raise ValueError("api_url must be a local HTTP origin, for example http://127.0.0.1:8765")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def request(self, method, path, body=None, key=None):
        headers = {"Accept": "application/json"}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if key:
            headers["Idempotency-Key"] = key
        request = urllib.request.Request(self.base_url + path, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            try:
                detail = json.load(error).get("detail", error.reason)
            except (ValueError, AttributeError):
                detail = error.reason
            raise RuntimeError(f"Workbench API returned HTTP {error.code}: {detail}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise ConnectionError("Workbench API is unavailable; verify the API and worker are running") from error

    def configuration(self, config_id):
        configs = self.request("GET", "/api/configurations")
        config = next((item for item in configs if item["id"] == config_id), None)
        if not config:
            raise ValueError("config_id must identify a saved workbench configuration")
        if config["snapshot"].get("provenance") == "historical_recorded":
            raise ValueError("historical configurations cannot launch jobs; create a new configuration")
        if config["snapshot"].get("routing", {}).get("policy") not in {"cheap", "strong"}:
            raise ValueError("the bridge requires a saved fixed-model configuration")
        return config

    def experiment_link(self, run_id):
        return self.base_url + "/?run=" + urllib.parse.quote(run_id, safe="")


def validate_goal(request, config):
    """Return a useful rejection reason without creating any workbench job."""
    if request.suite not in {"", "manipulation"}:
        return "workbench supports the manipulation suite; use suite='manipulation'"
    expected = config["snapshot"]["routing"]["policy"]
    if request.policy not in {"", expected}:
        return f"goal policy must be blank or '{expected}' to match the saved configuration"
    if not 1 <= request.episodes <= 5:
        return "episodes must be between 1 and 5 per task"
    tasks = list(request.tasks) or ["cube_stack"]
    if len(tasks) != len(set(tasks)) or set(tasks) - TASKS or len(tasks) * request.episodes > 20:
        return "select unique supported tasks, with at most 20 total episodes"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,99}", request.output_name):
        return "output_name must be a 1-100 character experiment name"
    return None


def goal_body(request, config_id):
    return {"name": request.output_name, "config_id": config_id,
            "tasks": list(request.tasks) or ["cube_stack"], "episodes": request.episodes,
            "episode_start": 0, "mode": "preflight" if request.dry_run else "evaluation"}


def build_node():
    # ROS uses its system Python. Keeping imports here allows HTTP/validation unit
    # tests in the application environment without requiring rclpy there.
    import rclpy
    from amp_routing_ros.action import RunEvaluation
    from rclpy.action import ActionServer, CancelResponse, GoalResponse
    from rclpy.callback_groups import ReentrantCallbackGroup
    from rclpy.node import Node
    from std_msgs.msg import String

    class WorkbenchBridge(Node):
        def __init__(self):
            super().__init__("amp_workbench_bridge")
            self.declare_parameter("api_url", "http://127.0.0.1:8765")
            self.declare_parameter("config_id", "")
            self.api = WorkbenchAPI(self.get_parameter("api_url").value)
            self.config_id = self.get_parameter("config_id").value
            if not self.config_id:
                raise ValueError("set config_id to a configuration created in the workbench")
            self.config = self.api.configuration(self.config_id)
            self.busy = threading.Lock()
            self.events = self.create_publisher(String, "/amp/workbench/events", 10)
            self.decisions = self.create_publisher(String, "/amp/routing/decisions", 10)
            self.server = ActionServer(
                self, RunEvaluation, "/amp/workbench/run_evaluation", self.execute,
                goal_callback=self.accept, cancel_callback=lambda _: CancelResponse.ACCEPT,
                callback_group=ReentrantCallbackGroup())
            self.get_logger().info(
                f"Ready: /amp/workbench/run_evaluation; configuration {self.config_id}; "
                "execution and queue ownership remain with the workbench")

        def accept(self, request):
            reason = validate_goal(request, self.config)
            if reason:
                self.get_logger().warning("Rejected evaluation goal: " + reason)
                return GoalResponse.REJECT
            if not self.busy.acquire(blocking=False):
                self.get_logger().warning("A bridge goal is active; submit additional work through the application")
                return GoalResponse.REJECT
            return GoalResponse.ACCEPT

        def publish_events(self, run_id, after):
            events = self.api.request("GET", f"/api/experiments/{run_id}/events?after={after}")
            for event in events:
                self.events.publish(String(data=json.dumps({"experiment_id": run_id, **event})))
                if event["kind"] == "agent.routing.decision":
                    self.decisions.publish(String(data=json.dumps({"experiment_id": run_id, **event})))
                after = max(after, event["id"])
            return after

        def execute(self, goal):
            request = goal.request
            result = RunEvaluation.Result(output_directory="")
            run_id = None
            started = time.monotonic()
            cancellation_sent = False
            try:
                if goal.is_cancel_requested:
                    goal.canceled()
                    result.exit_code = 130
                    result.message = "Cancelled before submission; no workbench experiment was created."
                    return result
                body = goal_body(request, self.config_id)
                key = "ros-" + uuid.uuid4().hex
                # A response can be lost after the DB commits. Retrying the exact
                # request with the same key cannot submit a second experiment.
                try:
                    run = self.api.request("POST", "/api/experiments", body, key=key)
                except ConnectionError:
                    run = self.api.request("POST", "/api/experiments", body, key=key)
                run_id = run["id"]
                after, failures = 0, 0
                while True:
                    if goal.is_cancel_requested and not cancellation_sent:
                        run = self.api.request("POST", f"/api/experiments/{run_id}/cancel", {})
                        cancellation_sent = True
                    if not rclpy.ok():
                        self.api.request("POST", f"/api/experiments/{run_id}/cancel", {})
                        raise RuntimeError("ROS shutdown requested cancellation; inspect the workbench for final status")
                    try:
                        run = self.api.request("GET", f"/api/experiments/{run_id}")
                        after = self.publish_events(run_id, after)
                        failures = 0
                    except ConnectionError:
                        failures += 1
                        if failures >= 3:
                            raise
                        time.sleep(0.5)
                        continue
                    goal.publish_feedback(RunEvaluation.Feedback(
                        elapsed_seconds=time.monotonic() - started,
                        status=f"{run['status']} · experiment {run_id}"))
                    if run["status"] in TERMINAL:
                        break
                    time.sleep(0.5)
                result.success = run["status"] == "completed"
                result.exit_code = 0 if result.success else 130 if run["status"] == "cancelled" else 1
                explanation = "Preflight completed; no model or simulator was executed." if request.dry_run and result.success else (
                    "Evaluation completed; physical task success is reported separately in the application."
                    if result.success else f"Experiment {run['status']}: {run.get('message') or 'inspect its events'}")
                result.message = explanation + " " + self.api.experiment_link(run_id)
                if run["status"] == "cancelled" and goal.is_cancel_requested:
                    goal.canceled()
                elif result.success:
                    goal.succeed()
                else:
                    goal.abort()
            except Exception as error:
                # A client/network failure must not leave an unobserved robot run
                # running without even attempting to stop its API-owned job.
                if run_id:
                    try:
                        self.api.request("POST", f"/api/experiments/{run_id}/cancel", {})
                    except Exception:
                        self.get_logger().error("Could not request cancellation; inspect experiment " + run_id)
                result.exit_code = 1
                result.message = str(error)
                if run_id:
                    result.message += " " + self.api.experiment_link(run_id)
                goal.abort()
            finally:
                self.busy.release()
            return result

    return WorkbenchBridge()


def main():
    import rclpy
    from rclpy.executors import MultiThreadedExecutor

    rclpy.init()
    node = None
    executor = MultiThreadedExecutor(num_threads=4)
    try:
        node = build_node()
        executor.add_node(node)
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        executor.shutdown()
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
