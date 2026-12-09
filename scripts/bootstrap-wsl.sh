#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"
cd "$AMP_PROJECT_ROOT"
if ! command -v uv >/dev/null 2>&1; then
    installer="$(mktemp)"
    trap 'rm -f -- "$installer"' EXIT
    curl -fsSL https://astral.sh/uv/0.13.4/install.sh -o "$installer"
    UV_NO_MODIFY_PATH=1 sh "$installer"
fi
uv python install 3.11
uv sync --frozen
"$UV_PROJECT_ENVIRONMENT/bin/python" -m amp --version
"$UV_PROJECT_ENVIRONMENT/bin/python" -m unittest discover -s tests -v
