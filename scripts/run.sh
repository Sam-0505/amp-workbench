#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"
cd "$AMP_PROJECT_ROOT"
exec "$UV_PROJECT_ENVIRONMENT/bin/python" -m amp.routing "$@"
