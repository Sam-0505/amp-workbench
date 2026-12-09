#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"
set +u
source /opt/ros/lyrical/setup.bash
source "$HOME/.local/share/amp-routing/ros/install/setup.bash"
set -u
exec ros2 "$@"
