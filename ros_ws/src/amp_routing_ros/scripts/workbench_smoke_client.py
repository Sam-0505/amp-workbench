#!/usr/bin/env python3
"""Check ROS -> HTTP API -> queue -> AMP preflight without a model request."""
import json
import time

import rclpy
from amp_routing_ros.action import RunEvaluation
from rclpy.action import ActionClient
from std_msgs.msg import String


def main():
    rclpy.init()
    node = rclpy.create_node("amp_workbench_smoke_client")
    try:
        feedback, events = [], []
        subscription = node.create_subscription(String, "/amp/workbench/events", lambda item: events.append(json.loads(item.data)), 10)
        client = ActionClient(node, RunEvaluation, "/amp/workbench/run_evaluation")
        if not client.wait_for_server(timeout_sec=15):
            raise RuntimeError("workbench action server not discovered; start workbench-ros.sh with config_id")
        goal = RunEvaluation.Goal(policy="", tasks=["cube_stack"], episodes=1, suite="manipulation",
                                  output_name=f"ROS workbench preflight {time.time_ns()}", dry_run=True)
        accepted = client.send_goal_async(goal, feedback_callback=lambda item: feedback.append(item.feedback.status))
        rclpy.spin_until_future_complete(node, accepted, timeout_sec=15)
        if not accepted.done() or not accepted.result().accepted:
            raise RuntimeError("workbench bridge rejected the preflight goal")
        completed = accepted.result().get_result_async()
        rclpy.spin_until_future_complete(node, completed, timeout_sec=90)
        if not completed.done():
            accepted.result().cancel_goal_async()
            raise RuntimeError("workbench preflight timed out; verify the queue worker is running")
        result = completed.result().result
        if not result.success:
            raise RuntimeError(result.message)
        if not feedback:
            raise RuntimeError("no action feedback received")
        print(json.dumps({"ros_workbench_roundtrip": "passed", "feedback_messages": len(feedback),
                          "event_messages": len(events), "no_model_calls": True,
                          "message": result.message}))
        node.destroy_subscription(subscription)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
