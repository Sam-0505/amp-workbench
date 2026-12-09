#!/usr/bin/env python3
"""ROS uses the system Python; original AMP keeps its pinned Python 3.11 process."""
import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

import rclpy
from amp_routing_ros.action import RunEvaluation
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_msgs.msg import String


class EvaluationServer(Node):
    def __init__(self):
        super().__init__("amp_evaluation_server")
        self.declare_parameter("project_root", os.environ.get("AMP_PROJECT_ROOT", ""))
        root = self.get_parameter("project_root").value
        if not root:
            raise ValueError("set project_root or source scripts/project-env.sh")
        self.root = Path(root).resolve()
        if not (self.root / "scripts/run.sh").is_file():
            raise ValueError(f"AMP runner not found in {self.root}")
        self.busy = threading.Lock()
        self.decisions = self.create_publisher(String, "/amp/routing/decisions", 10)
        self.server = ActionServer(
            self, RunEvaluation, "/amp/run_evaluation", self.execute,
            goal_callback=self.accept, cancel_callback=lambda _: CancelResponse.ACCEPT,
            callback_group=ReentrantCallbackGroup())
        self.get_logger().info("Ready: /amp/run_evaluation; one evaluation job at a time")

    def accept(self, request):
        if (request.policy not in ("cheap", "strong", "adaptive")
                or request.suite not in ("", "capgym", "primitives")
                or request.episodes < 1
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", request.output_name)
                or any(not re.fullmatch(r"[a-z0-9_]+", task) for task in request.tasks)):
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT if self.busy.acquire(blocking=False) else GoalResponse.REJECT

    @staticmethod
    def stop(process):
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()

    def publish_decisions(self, output, offsets):
        for path in output.glob("*/agentic/episodes/*/trace/agent.jsonl"):
            offset = offsets.get(path, 0)
            if path.stat().st_size < offset:
                offset = 0
            with path.open() as stream:
                stream.seek(offset)
                while True:
                    start = stream.tell()
                    line = stream.readline()
                    if not line or not line.endswith("\n"):
                        offsets[path] = start
                        break
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if event.get("kind") == "agent.routing.decision":
                        self.decisions.publish(String(data=json.dumps(event)))

    def execute(self, goal):
        request = goal.request
        output = self.root / "runs" / request.output_name
        command_name = "primitives" if request.suite == "primitives" else "eval"
        command = ["bash", str(self.root / "scripts/run.sh"), command_name, "--policy", request.policy,
                   "--episodes", str(request.episodes), "--output", str(output)]
        for task in request.tasks:
            command.extend(["--task", task])
        if request.dry_run:
            command.append("--dry-run")
        result = RunEvaluation.Result(output_directory=str(output))
        process = None
        started = time.monotonic()
        try:
            output.mkdir(parents=True, exist_ok=True)
            log_path = output / "ros_job.log"
            with log_path.open("a", encoding="utf-8") as log:
                process = subprocess.Popen(command, cwd=self.root, stdout=log,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                offsets = {}
                while process.poll() is None:
                    if goal.is_cancel_requested or not rclpy.ok():
                        self.stop(process)
                        if goal.is_cancel_requested:
                            goal.canceled()
                        else:
                            goal.abort()
                        result.exit_code = -15
                        result.message = "Evaluation stopped; inspect ros_job.log"
                        return result
                    goal.publish_feedback(RunEvaluation.Feedback(
                        elapsed_seconds=time.monotonic() - started,
                        status="dry_run" if request.dry_run else "evaluating"))
                    self.publish_decisions(output, offsets)
                    time.sleep(0.2)
                self.publish_decisions(output, offsets)
            result.exit_code = process.returncode
            result.success = process.returncode == 0
            result.message = ("Dry run completed; no robot or model was executed" if request.dry_run
                              and result.success else f"See {log_path}")
            if result.success:
                goal.succeed()
            else:
                goal.abort()
        except Exception as error:
            result.exit_code = 1
            result.message = str(error)
            goal.abort()
        finally:
            if process is not None:
                self.stop(process)
            self.busy.release()
        return result


def main():
    rclpy.init()
    node = EvaluationServer()
    executor = MultiThreadedExecutor(num_threads=2)
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        executor.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
