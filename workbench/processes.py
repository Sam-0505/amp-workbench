"""Manage only workbench-owned processes, verifying PID identity before stopping."""
import json
import sys
import time
import urllib.request
from pathlib import Path

import psutil


def owned(path, root, component):
    if not path.is_file():
        return None
    try:
        process = psutil.Process(int(path.read_text().strip()))
        command = process.cmdline()
        if Path(process.cwd()).resolve() != Path(root).resolve() or "amp_workbench.cli" not in command or component not in command:
            return None
        return process
    except (ValueError, psutil.NoSuchProcess):
        return None


def main():
    action = sys.argv[1]
    if action == "ready":
        for _ in range(40):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8765/api/health", timeout=1) as response:
                    health = json.load(response)
                if health["worker"] == "ready" and health["broker"] == "ready":
                    return 0
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        print("API/worker not ready; inspect .local/workbench/api.log and worker.log", file=sys.stderr)
        return 1
    path, root, component = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
    process = owned(path, root, component)
    if action == "check":
        return 0 if process else 1
    if process:
        process.terminate()
        try:
            process.wait(timeout=2 if component == "api" else 5)
        except psutil.TimeoutExpired:
            # RQ's second SIGTERM requests a cold shutdown; guardians clean up AMP.
            process.terminate()
            try:
                process.wait(timeout=20)
            except psutil.TimeoutExpired:
                process.kill()
    path.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
