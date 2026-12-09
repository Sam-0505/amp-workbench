"""Own only our checksum-pinned Jaeger process; no Python packages required."""
import json
import fcntl
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.request


def process_identity(pid):
    try:
        proc = Path('/proc') / str(pid)
        return {
            'pid': pid,
            'start': (proc / 'stat').read_text().rsplit(')', 1)[1].split()[19],
            'binary': str((proc / 'exe').resolve(strict=True)),
            'cwd': str((proc / 'cwd').resolve(strict=True)),
            'command': (proc / 'cmdline').read_bytes().decode().strip('\0').split('\0'),
        }
    except (OSError, ValueError, IndexError):
        return None


def owned(pidfile, root, binary, config):
    try:
        saved = json.loads(pidfile.read_text())
        identity = process_identity(saved['pid'])
        return identity if (identity == saved and identity['binary'] == str(binary)
                            and identity['cwd'] == str(root)
                            and identity['command'] == [str(binary), '--config', str(config)]) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ready():
    try:
        with urllib.request.urlopen('http://127.0.0.1:16686/api/v3/services', timeout=1) as response:
            return response.status == 200
    except OSError:
        return False


def run():
    action, root, binary = sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
    config = root / 'workbench/observability/jaeger.yaml'
    state = root / '.local/workbench'
    state.mkdir(parents=True, exist_ok=True)
    pidfile = state / 'jaeger.pid.json'
    environment = state / 'observability.env'
    existing = owned(pidfile, root, binary, config)
    if action == 'status':
        print('Jaeger ready: http://localhost:16686' if existing and ready() else 'Jaeger is stopped or unavailable.')
        return 0 if existing and ready() else 1
    if action == 'stop':
        if existing:
            os.kill(existing['pid'], signal.SIGTERM)
            for _ in range(100):
                if process_identity(existing['pid']) != existing:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError('Jaeger did not stop; leaving its identity record for inspection.')
        pidfile.unlink(missing_ok=True)
        environment.unlink(missing_ok=True)
        print('Owned Jaeger process stopped.')
        return 0
    if existing:
        if not ready():
            raise RuntimeError('Owned Jaeger process is running but unavailable; inspect .local/workbench/jaeger.log.')
        environment.write_text('export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:4318/v1/traces\n')
        print('Jaeger already running: http://localhost:16686')
        return 0
    # Refuse to replace unrelated listeners; we never stop a process based on a port.
    for port in (4317, 4318, 8888, 16685, 16686):
        with socket.socket() as probe:
            probe.settimeout(0.2)
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError(f'Port {port} is already occupied. No process was stopped.')
    with (state / 'jaeger.log').open('a') as log:
        process = subprocess.Popen([str(binary), '--config', str(config)], cwd=root,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
    identity = process_identity(process.pid)
    if not identity:
        raise RuntimeError('Jaeger exited before startup; inspect .local/workbench/jaeger.log.')
    pidfile.write_text(json.dumps(identity))
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError('Jaeger exited during startup; inspect .local/workbench/jaeger.log.')
        if ready():
            environment.write_text('export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:4318/v1/traces\n')
            print('Jaeger UI: http://localhost:16686')
            print('OTLP traces: http://127.0.0.1:4318/v1/traces')
            return 0
        time.sleep(0.1)
    raise RuntimeError('Jaeger startup timed out; inspect .local/workbench/jaeger.log.')


if __name__ == '__main__':
    # Serialize start/stop so concurrent commands cannot overwrite a live PID record.
    control = Path(sys.argv[2]).resolve() / '.local/workbench/jaeger.control.lock'
    control.parent.mkdir(parents=True, exist_ok=True)
    with control.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raise SystemExit(run())
