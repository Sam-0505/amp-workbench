#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"
cd "$AMP_PROJECT_ROOT"
export MUJOCO_GL=egl
export MUJOCO_EGL_DEVICE_ID="${AMP_EGL_DEVICE_MAP:-0}"
export PYTHONPATH="$AMP_PROJECT_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$AMP_CAPX_ROBOSUITE_PYTHON" "$AMP_PROJECT_ROOT/scripts/smoke-cube-variants.py"
