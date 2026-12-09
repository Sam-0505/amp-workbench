#!/usr/bin/env bash
# Follow upstream docs/capgym.md, installing only the robosuite simulator family.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"
cd "$AMP_PROJECT_ROOT"
make capx-sim
uv python install 3.10
sim_env="$HOME/.local/share/amp-routing/robosuite-venv"
if [[ ! -x "$sim_env/bin/python" ]]; then
    uv venv "$sim_env" --managed-python --python 3.10
fi
cd "$AMP_PROJECT_ROOT/external/cap-x"
unset CUDA_HOME
UV_PROJECT_ENVIRONMENT="$sim_env" VIRTUAL_ENV="$sim_env" uv sync --frozen --active --extra robosuite
"$sim_env/bin/python" -c 'import mujoco, robosuite; print("MuJoCo", mujoco.__version__, "robosuite", robosuite.__version__)'
