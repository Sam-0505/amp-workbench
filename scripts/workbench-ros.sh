#!/usr/bin/env bash
# Run the ROS adapter without importing rclpy into AMP's Python 3.11 environment.
set -euo pipefail
workbench_repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
set +u
source /opt/ros/lyrical/setup.bash
source "$HOME/.local/share/amp-routing/ros/install/setup.bash"
set -u
exec ros2 run amp_routing_ros workbench_bridge "$@"
