"""Own the AMP process tree and stop it when its controlling worker disappears."""
import ctypes
import os
import select
import signal
import subprocess
import sys
import time

import psutil


def stop_tree(process):
    owner = psutil.Process()
    children = owner.children(recursive=True)
    # Give the original launcher a chance to run its own slot/gateway cleanup.
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=7)
        except subprocess.TimeoutExpired:
            pass
    children = list({child.pid: child for child in [*children, *owner.children(recursive=True)]}.values())
    for child in reversed(children):
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(children, timeout=2)
    for child in alive:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    if process.poll() is None:
        process.kill()
    process.wait()


def main():
    # Adopt grandchildren if the AMP launcher exits unexpectedly, so a crashed
    # launcher cannot leave simulator/gateway processes outside our cleanup tree.
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "could not enable child subreaper")
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    process = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
    try:
        while process.poll() is None:
            if stopped:
                return 130
            readable, _, _ = select.select([sys.stdin.buffer], [], [], 0.25)
            if readable and not os.read(sys.stdin.fileno(), 1):
                # stdin is a pipe owned only by the RQ work horse, never an interactive terminal.
                return 130
        return process.returncode
    finally:
        stop_tree(process)


if __name__ == "__main__":
    raise SystemExit(main())
