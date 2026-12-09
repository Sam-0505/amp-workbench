import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from amp_workbench.configurations import execution_digest
from amp_workbench.db import Experiment, RunEvent
from amp_workbench.schemas import ExperimentInput
from amp_workbench.service import cancel, recover_expired, submit

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="The execution worker runs in Linux/WSL")
REPO = Path(__file__).resolve().parents[2]


def test_expired_worker_becomes_interrupted_without_automatic_retry(store, config):
    run = submit(store, ExperimentInput(name="Interrupted", config_id=config.id))
    with store.session() as session:
        row = session.get(Experiment, run["id"])
        row.status, row.heartbeat_at = "running", time.time() - 120
    assert recover_expired(store, lease_seconds=60) == 1
    with store.session() as session:
        row = session.get(Experiment, run["id"])
        assert row.status == "interrupted"
        assert row.finished_at is not None
        assert "never automatically replayed" in row.message
    assert recover_expired(store, lease_seconds=60) == 0


def test_fresh_heartbeat_is_not_interrupted(store, config):
    run = submit(store, ExperimentInput(name="Healthy", config_id=config.id))
    with store.session() as session:
        row = session.get(Experiment, run["id"])
        row.status, row.heartbeat_at = "running", time.time()
    assert recover_expired(store, lease_seconds=60) == 0


def test_cancelled_queued_run_cannot_be_claimed_or_create_artifacts(store, settings, config, monkeypatch):
    from amp_workbench import worker
    run = submit(store, ExperimentInput(name="Cancel first", config_id=config.id))
    cancel(store, run["id"])
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    worker.execute(run["id"])
    assert not (settings.data / "runs" / run["id"]).exists()
    with store.session() as session:
        assert session.get(Experiment, run["id"]).status == "cancelled"


def test_changed_execution_source_fails_before_starting_amp(store, settings, config, monkeypatch):
    from amp_workbench import worker
    run = submit(store, ExperimentInput(name="Source changed", config_id=config.id))
    (settings.root / "src/amp/agents/prompts/amp1.md").write_text("changed prompt")
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    with pytest.raises(ValueError, match="source changed"):
        worker.execute(run["id"])
    with store.session() as session:
        row = session.get(Experiment, run["id"])
        assert row.status == "failed"
    assert not (settings.data / "runs" / run["id"] / "worker.log").exists()


def test_real_amp_preflight_runs_through_worker_without_model_calls(store, settings, config, monkeypatch):
    from amp_workbench import worker
    if not Path(settings.amp_python).is_file():
        pytest.skip("existing AMP Python is not installed on this machine")
    run = submit(store, ExperimentInput(name="Original AMP preflight", config_id=config.id, mode="preflight"))
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(REPO / "workbench"), str(REPO / "src")]))
    monkeypatch.delenv("TAMU_API_KEY", raising=False)
    worker.execute(run["id"])
    with store.session() as session:
        row = session.get(Experiment, run["id"])
        assert row.status == "completed", row.message
        assert row.mode == "preflight"
        assert row.report is None
        assert "No simulator or model" in row.message
        event_kinds = list(session.scalars(select(RunEvent.kind).where(RunEvent.experiment_id == run["id"]).order_by(RunEvent.id)))
        assert event_kinds == ["queued", "running", "completed"]
    output = settings.data / "runs" / run["id"]
    assert (output / "preflight.json").is_file()
    assert not list(output.glob("*/agentic/units/*.json"))


def test_running_cancellation_stops_execution_and_releases_slot(store, settings, config, monkeypatch):
    import fcntl
    import psutil
    from amp_workbench import worker
    run = submit(store, ExperimentInput(name="Cancel running", config_id=config.id, mode="evaluation"))
    child_file = settings.root / "child.pid"
    child_code = "import os,time,pathlib; pathlib.Path(" + repr(str(child_file)) + ").write_text(str(os.getpid())); time.sleep(120)"
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    monkeypatch.setattr(worker, "run_command", lambda *_: [sys.executable, "-c", child_code])
    monkeypatch.setenv("PYTHONPATH", str(REPO / "workbench"))
    errors = []

    def execute():
        try:
            worker.execute(run["id"])
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=execute, daemon=True)
    thread.start()
    child_pid = None
    try:
        deadline = time.monotonic() + 8
        while not child_file.exists() and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert child_file.exists(), errors
        child_pid = int(child_file.read_text())
        assert cancel(store, run["id"])["status"] == "cancelling"
        thread.join(timeout=15)
        assert not thread.is_alive()
        assert errors == []
        with store.session() as session:
            row = session.get(Experiment, run["id"])
            assert row.status == "cancelled"
            assert row.report is None
        assert not psutil.pid_exists(child_pid)
        with (settings.data / "gpu.lock").open("a") as slot:
            fcntl.flock(slot.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        if child_pid and psutil.pid_exists(child_pid):
            psutil.Process(child_pid).kill()
        thread.join(timeout=15)


@pytest.mark.parametrize("stop_mode", ["owner_pipe_closed", "termination_signal"])
def test_guardian_stops_child_when_owner_disappears_or_cancels(tmp_path, stop_mode):
    import psutil
    pid_file = tmp_path / "child.pid"
    child_code = "import os,time,pathlib; pathlib.Path(" + repr(str(pid_file)) + ").write_text(str(os.getpid())); time.sleep(120)"
    env = dict(os.environ, PYTHONPATH=str(REPO / "workbench"))
    guardian = subprocess.Popen([sys.executable, "-m", "amp_workbench.guardian", sys.executable, "-c", child_code],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    child_pid = None
    try:
        deadline = time.monotonic() + 5
        while not pid_file.is_file() and guardian.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert pid_file.is_file(), guardian.communicate(timeout=1)
        child_pid = int(pid_file.read_text())
        assert psutil.pid_exists(child_pid)
        if stop_mode == "owner_pipe_closed":
            guardian.stdin.close()
        else:
            guardian.send_signal(signal.SIGTERM)
        guardian.wait(timeout=15)
        assert guardian.returncode == 130
        assert not psutil.pid_exists(child_pid)
    finally:
        if guardian.poll() is None:
            guardian.kill()
            guardian.wait()
        if guardian.stdin and not guardian.stdin.closed:
            guardian.stdin.close()
        if child_pid and psutil.pid_exists(child_pid):
            psutil.Process(child_pid).kill()


def test_guardian_cleans_orphaned_simulator_when_launcher_exits_abruptly(tmp_path):
    import psutil
    pid_file = tmp_path / "orphan.pid"
    launcher = (
        "import os,subprocess,sys,pathlib; "
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'],start_new_session=True); "
        f"pathlib.Path({str(pid_file)!r}).write_text(str(child.pid)); "
        "os._exit(9)"
    )
    env = dict(os.environ, PYTHONPATH=str(REPO / "workbench"))
    guardian = subprocess.Popen([sys.executable, "-m", "amp_workbench.guardian", sys.executable, "-c", launcher],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    try:
        guardian.wait(timeout=15)
        assert guardian.returncode == 9
        assert pid_file.is_file()
        child_pid = int(pid_file.read_text())
        assert not psutil.pid_exists(child_pid), "An abruptly exiting launcher must not leak its simulator subprocess"
    finally:
        if guardian.poll() is None:
            guardian.kill()
            guardian.wait()
        guardian.stdin.close()
        if pid_file.exists():
            child_pid = int(pid_file.read_text())
            if psutil.pid_exists(child_pid):
                psutil.Process(child_pid).kill()


def test_revoked_lease_stops_execution_and_stays_interrupted(store, settings, config, monkeypatch):
    import psutil
    from amp_workbench import worker
    run = submit(store, ExperimentInput(name="Lease revoked", config_id=config.id, mode="evaluation"))
    child_file = settings.root / "revoked-child.pid"
    command = "import os,time,pathlib; pathlib.Path(" + repr(str(child_file)) + ").write_text(str(os.getpid())); time.sleep(120)"
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    monkeypatch.setattr(worker, "run_command", lambda *_: [sys.executable, "-c", command])
    monkeypatch.setenv("PYTHONPATH", str(REPO / "workbench"))
    errors = []

    def execute():
        try:
            worker.execute(run["id"])
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=execute, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 8
        while not child_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert child_file.exists(), errors
        with store.session() as session:
            row = session.get(Experiment, run["id"])
            row.status, row.message = "interrupted", "Worker heartbeat expired."
        thread.join(timeout=15)
        assert not thread.is_alive()
        assert errors == []
        with store.session() as session:
            row = session.get(Experiment, run["id"])
            assert row.status == "interrupted"
            assert row.message == "Worker heartbeat expired."
        assert not psutil.pid_exists(int(child_file.read_text()))
    finally:
        if child_file.exists() and psutil.pid_exists(int(child_file.read_text())):
            psutil.Process(int(child_file.read_text())).kill()
        thread.join(timeout=15)
