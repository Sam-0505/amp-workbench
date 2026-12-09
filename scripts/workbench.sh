#!/usr/bin/env bash
set -euo pipefail
wb_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export WORKBENCH_ROOT="$wb_root"
export PYTHONPATH="$wb_root/workbench:$wb_root/src${PYTHONPATH:+:$PYTHONPATH}"
wb_home="$HOME/.local/share/amp-workbench"
wb_python="$wb_home/venv/bin/python"
wb_state="$wb_root/.local/workbench"
mkdir -p "$wb_state"
cd "$wb_root"
case "${1:-start}" in
  setup)
    if [[ ! -x "$wb_python" ]]; then uv venv --python 3.11 "$wb_home/venv"; fi
    uv pip sync --python "$wb_python" "$wb_root/workbench/requirements.lock"
    uv pip install --python "$wb_python" --no-deps -e "$wb_root/workbench"
    # AMP's standalone environment only needs the optional tracing packages, not
    # FastAPI, SQLAlchemy or the rest of the workbench stack.
    wb_amp_python="${WORKBENCH_AMP_PYTHON:-$HOME/.local/share/amp-routing/venv/bin/python}"
    if [[ -x "$wb_amp_python" ]]; then
      uv pip install --python "$wb_amp_python" \
        'opentelemetry-api==1.46.1' 'opentelemetry-sdk==1.46.1' 'opentelemetry-exporter-otlp-proto-http==1.46.1'
    fi
    ;;
  start)
    if [[ ! -x "$wb_python" ]]; then bash "$wb_root/scripts/workbench.sh" setup; fi
    if [[ -f "$wb_state/observability.env" ]]; then source "$wb_state/observability.env"; fi
    bash "$wb_root/scripts/workbench-services.sh" start
    "$wb_python" -m amp_workbench.cli init
    for wb_component in api worker; do
      if [[ -f "$wb_state/$wb_component.pid" ]] && "$wb_python" "$wb_root/workbench/processes.py" check "$wb_state/$wb_component.pid" "$wb_root" "$wb_component"; then
        echo "$wb_component is already running"
      else
        nohup "$wb_python" -m amp_workbench.cli "$wb_component" >"$wb_state/$wb_component.log" 2>&1 < /dev/null &
        echo "$!" > "$wb_state/$wb_component.pid"
      fi
    done
    "$wb_python" "$wb_root/workbench/processes.py" ready
    echo 'AMP Workbench: http://localhost:8765'
    ;;
  stop)
    for wb_component in api worker; do
      "$wb_python" "$wb_root/workbench/processes.py" stop "$wb_state/$wb_component.pid" "$wb_root" "$wb_component"
    done
    bash "$wb_root/scripts/workbench-services.sh" stop
    ;;
  test)
    "$wb_python" -m pytest "$wb_root/workbench/tests" -q
    ;;
  *) exec "$wb_python" -m amp_workbench.cli "$@" ;;
esac
