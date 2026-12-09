#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$script_dir/project-env.sh"
mkdir -p "$AMP_PROJECT_ROOT/.local"
# The trap cleans up only this smoke test's server, including failure paths.
bash "$script_dir/ros.sh" run amp_routing_ros evaluation_server \
    > "$AMP_PROJECT_ROOT/.local/ros-smoke-server.log" 2>&1 &
amp_server_pid=$!
trap 'kill -INT "$amp_server_pid" 2>/dev/null || true; wait "$amp_server_pid" 2>/dev/null || true' EXIT
bash "$script_dir/ros.sh" run amp_routing_ros smoke_client
