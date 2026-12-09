#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"
export AMP_MODELS_FILE="$1"
shift
cd "$AMP_PROJECT_ROOT"
exec "${WORKBENCH_AMP_PYTHON:-$UV_PROJECT_ENVIRONMENT/bin/python}" -m amp.routing "$@"
