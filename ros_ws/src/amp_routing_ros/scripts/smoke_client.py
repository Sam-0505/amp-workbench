#!/usr/bin/env python3
"""Exercise actual ROS action discovery, goal execution, feedback, and completion without API calls."""
import json
import time

import rclpy
from amp_routing_ros.action import RunEvaluation
from rclpy.action import ActionClient


def main():
    rclpy.init()
    node = rclpy.create_node("amp_routing_smoke_client")
    try:
        client = ActionClient(node, RunEvaluation, "/amp/run_evaluation")
        if not client.wait_for_server(timeout_sec=15):
            raise RuntimeError("evaluation action server not discovered")
        feedback = []
        goal = RunEvaluation.Goal(policy="adaptive", tasks=["reach_up"], episodes=1, suite="primitives",
                                  output_name=f"ros-smoke-{time.time_ns()}", dry_run=True)
        accepted = client.send_goal_async(goal, feedback_callback=lambda message: feedback.append(message))
        rclpy.spin_until_future_complete(node, accepted, timeout_sec=15)
        if not accepted.done() or not accepted.result().accepted:
            raise RuntimeError("evaluation goal was not accepted")
        completed = accepted.result().get_result_async()
        rclpy.spin_until_future_complete(node, completed, timeout_sec=45)
        if not completed.done() or not completed.result().result.success:
            raise RuntimeError("evaluation dry run did not complete successfully")
        result = completed.result().result
        if not feedback:
            raise RuntimeError("no progress feedback received")
        print(json.dumps({"ros_action_roundtrip": "passed", "feedback_messages": len(feedback),
                          "output_directory": result.output_directory, "message": result.message}))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
