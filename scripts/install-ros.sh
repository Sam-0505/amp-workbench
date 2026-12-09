#!/usr/bin/env bash
# Run as root inside WSL Ubuntu. Uses the official ROS apt-source package.
set -euo pipefail
if [[ "$(id -u)" != 0 ]]; then
    echo 'Run this script with sudo or wsl -d Ubuntu -u root -- bash ...' >&2
    exit 1
fi
source /etc/os-release
if [[ "${VERSION_CODENAME:-}" != resolute ]]; then
    echo 'This bootstrap targets the inspected Ubuntu 26.04 environment.' >&2
    exit 1
fi
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends ca-certificates curl locales
locale-gen en_US.UTF-8
ros_source_deb="$(mktemp --suffix=.deb)"
trap 'rm -f -- "$ros_source_deb"' EXIT
curl -fL --retry 3 https://github.com/ros-infrastructure/ros-apt-source/releases/download/1.3.0/ros2-apt-source_1.3.0.resolute_all.deb -o "$ros_source_deb"
dpkg -i "$ros_source_deb"
apt-get update -qq
apt-get install -y --no-install-recommends ros-lyrical-ros-base ros-lyrical-rosidl-default-generators python3-colcon-common-extensions
