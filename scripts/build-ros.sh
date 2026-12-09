#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"
# ROS's setup scripts can read unset variables.
set +u
source /opt/ros/lyrical/setup.bash
set -u
cd "$AMP_PROJECT_ROOT/ros_ws"
# Build on Linux's filesystem; installed entry points still refer to this source tree.
ros_build="$HOME/.local/share/amp-routing/ros"
mkdir -p "$ros_build"
colcon --log-base "$ros_build/log" build --build-base "$ros_build/build" \
    --install-base "$ros_build/install" --packages-select amp_routing_ros \
    --cmake-args -DPython3_EXECUTABLE=/usr/bin/python3
