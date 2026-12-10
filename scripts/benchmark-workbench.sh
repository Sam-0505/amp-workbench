#!/usr/bin/env bash
set -euo pipefail
bench_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
bench_python="$HOME/.local/share/amp-workbench/venv/bin/python"
bench_generator="$HOME/.local/share/amp-workbench/benchmark-venv/bin/python"
if [[ ! -x "$bench_python" ]]; then
  echo 'Install the workbench environment first: bash scripts/workbench.sh setup' >&2
  exit 1
fi
if [[ ! -x "$bench_generator" ]]; then
  uv venv --python 3.11 "$(dirname -- "$(dirname -- "$bench_generator")")"
fi
uv pip sync --python "$bench_generator" "$bench_root/workbench/benchmarks/requirements.lock"
cd "$bench_root"
export PYTHONPATH="$bench_root/workbench:$bench_root/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$bench_python" "$bench_root/workbench/benchmarks/run.py" --locust-python "$bench_generator" "$@"
