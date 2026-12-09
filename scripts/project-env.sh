#!/usr/bin/env bash
# Source this file in Ubuntu/WSL. Keep Linux virtualenvs off the OneDrive mount.
AMP_PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export AMP_PROJECT_ROOT
export PATH="$HOME/.local/bin:$PATH"
export UV_PROJECT_ENVIRONMENT="$HOME/.local/share/amp-routing/venv"
export AMP_ROUTING_CONFIG="$AMP_PROJECT_ROOT/configs/routing.yaml"
export AMP_MODELS_FILE="$AMP_PROJECT_ROOT/configs/tamu-models.yaml"
export AMP_CAPX_ROOT="$AMP_PROJECT_ROOT/external/cap-x"
export AMP_CAPX_ROBOSUITE_PYTHON="$HOME/.local/share/amp-routing/robosuite-venv/bin/python"
if [[ -f "$AMP_PROJECT_ROOT/.local/renderer.env" ]]; then
    source "$AMP_PROJECT_ROOT/.local/renderer.env"
fi
if [[ -f "$AMP_PROJECT_ROOT/.env" ]]; then
    set -a
    source "$AMP_PROJECT_ROOT/.env"
    set +a
fi
