"""Durable database submissions -> RQ -> one original AMP execution at a time."""
import fcntl
import json
import logging
import os
import subprocess
import sys
import threading
import time

from redis import Redis
from rq import Queue, Worker
from rq.exceptions import DuplicateJobError
from sqlalchemy import select, update

from .configurations import execution_digest, fingerprint
from .db import Configuration, Experiment, Store, add_event
from .reports import build_report, complete_coverage
from .service import recover_expired
from .settings import Settings
from .telemetry import Telemetry, parent_context
from opentelemetry.trace import SpanKind, Status, StatusCode

QUEUE = "amp-workbench"
logger = logging.getLogger(__name__)


def dispatch(settings, store, connection):
    """The DB is an outbox: broker downtime cannot lose a submitted experiment."""
    queue = Queue(QUEUE, connection=connection)
    with store.session() as session:
        pending = session.scalars(select(Experiment).where(Experiment.status == "queued").order_by(Experiment.created_at)).all()
        for run in pending:
            if queue.fetch_job(run.id):
                continue
            config = session.get(Configuration, run.config_id)
            timeout = 180 + len(run.spec["tasks"]) * run.spec["episodes"] * (config.snapshot["episode_timeout_s"] + 180)
            try:
                queue.enqueue_call("amp_workbench.worker.execute", args=(run.id,), job_id=run.id,
                                   timeout=timeout, result_ttl=604800, failure_ttl=604800, unique=True,
                                   meta={"trace_context": run.spec.get("_trace_context") or {}})
            except DuplicateJobError:
                pass
    connection.set("amp-workbench:dispatcher", str(time.time()), ex=15)


def progress(store, run_id, output, offsets):
    messages = []
    for path in output.glob("*/agentic/episodes/*/trace/agent.jsonl"):
        with path.open() as stream:
            stream.seek(offsets.get(str(path), 0))
            while True:
                position = stream.tell()
                line = stream.readline()
                if not line.endswith("\n"):
                    offsets[str(path)] = position
                    break
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind, data = event.get("kind"), event.get("data") or {}
                if kind == "agent.routing.decision":
                    messages.append((kind, f"{path.parents[1].name}: request to {data.get('model', 'model')}"))
                elif kind in {"agent.llm.error", "agent.budget.exhausted", "agent.run.end"}:
                    messages.append((kind, f"{path.parents[1].name}: {data.get('end_reason') or data.get('error') or kind}"[:500]))
    if messages:
        with store.session() as session:
            for kind, message in messages:
                add_event(session, run_id, kind, message)


def run_command(settings, snapshot, spec, output):
    registry = output / "model-registry.yaml"
    routing = output / "routing-config.json"
    registry.write_text(json.dumps(snapshot["registry"], indent=2))
    routing.write_text(json.dumps(snapshot["routing"], indent=2))
    command = ["bash", str(settings.root / "scripts/workbench-execute.sh"), str(registry),
               "--config", str(routing), "manipulation", "--policy", snapshot["routing"]["policy"],
               "--harness", snapshot["harness"],
               "--episodes", str(spec["episodes"]), "--episode-start", str(spec["episode_start"]),
               "--timeout-s", str(snapshot["episode_timeout_s"]), "--output", str(output)]
    for task in spec["tasks"]:
        command.extend(["--task", task])
    if spec["mode"] == "preflight":
        command.append("--dry-run")
    return command


def execute(run_id):
    settings = Settings()
    store = Store(settings.database_url)
    telemetry = Telemetry(settings, "worker")
    try:
        with store.session() as session:
            run = session.get(Experiment, run_id)
            saved = (run.spec.get("_trace_context") or {}) if run else {}
            if run and run.status == "queued":
                queued = telemetry.tracer.start_span("workbench.queue.wait", context=parent_context(saved), kind=SpanKind.CONSUMER,
                    start_time=int(run.created_at * 1_000_000_000), attributes={"workbench.experiment.id": run_id})
                queued.end()
        with telemetry.span("workbench.experiment.execute", context=parent_context(saved), kind=SpanKind.CONSUMER,
                            attributes={"workbench.experiment.id": run_id}) as span:
            telemetry.event("experiment.delivery", experiment_id=run_id)
            _execute(run_id, settings, store, telemetry)
            with store.session() as session:
                run = session.get(Experiment, run_id)
                span.set_attributes({"workbench.status": run.status, "workbench.mode": run.mode})
                if run.status in {"failed", "interrupted"}:
                    span.set_status(Status(StatusCode.ERROR))
                telemetry.event("experiment.finished", experiment_id=run_id, status=run.status)
    finally:
        telemetry.shutdown()
        store.engine.dispose()


def _execute(run_id, settings, store, telemetry):
    settings.data.mkdir(parents=True, exist_ok=True)
    process = None
    claimed = False
    slot = (settings.data / "gpu.lock").open("a")
    try:
        with telemetry.span("workbench.gpu.wait"):
            while True:
                try:
                    fcntl.flock(slot.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    with store.session() as session:
                        if session.get(Experiment, run_id).status != "queued":
                            return
                    time.sleep(0.5)
        with store.session() as session:
            result = session.execute(update(Experiment).where(Experiment.id == run_id, Experiment.status == "queued").values(
                status="running", started_at=time.time(), heartbeat_at=time.time(), message="Executing through original AMP."))
            if result.rowcount != 1:
                return
            claimed = True
            run = session.get(Experiment, run_id)
            config = session.get(Configuration, run.config_id)
            snapshot, spec = config.snapshot, run.spec
            output = settings.data / "runs" / run_id
            run.output_path = output.relative_to(settings.root).as_posix()
            add_event(session, run_id, "running", "Acquired the local execution slot.")
        output.mkdir(parents=True, exist_ok=False)
        if fingerprint(snapshot) != config.fingerprint or execution_digest(settings.root) != snapshot["execution_sha256"]:
            raise ValueError("AMP execution source changed since this configuration was saved. Create a new configuration.")
        (output / "configuration.json").write_text(json.dumps(snapshot, indent=2))
        command = run_command(settings, snapshot, spec, output)
        with (output / "worker.log").open("w") as log, telemetry.span("amp.execute", attributes={
                "workbench.mode": spec["mode"], "amp.harness": snapshot["harness"],
                "amp.model": snapshot.get("served_model") or snapshot["model"]}) as amp_span:
            env = dict(os.environ, WORKBENCH_AMP_PYTHON=settings.amp_python,
                       WORKBENCH_EXPERIMENT_ID=run_id, **telemetry.environment())
            process = subprocess.Popen([sys.executable, "-m", "amp_workbench.guardian", *command],
                                       cwd=settings.root, env=env, stdin=subprocess.PIPE,
                                       stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            offsets = {}
            deadline = time.monotonic() + 150 + len(spec["tasks"]) * spec["episodes"] * (snapshot["episode_timeout_s"] + 180)
            while process.poll() is None:
                with store.session() as session:
                    run = session.get(Experiment, run_id)
                    cancelled = run.status == "cancelling"
                    lost_lease = run.status not in {"running", "cancelling"}
                    if not lost_lease:
                        run.heartbeat_at = time.time()
                progress(store, run_id, output, offsets)
                if cancelled or lost_lease:
                    process.stdin.close()
                    process.wait(timeout=20)
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError("Experiment exceeded its total execution deadline.")
                time.sleep(0.5)
            progress(store, run_id, output, offsets)
            amp_span.set_attribute("process.exit.code", process.returncode)
            if process.returncode != 0:
                amp_span.set_status(Status(StatusCode.ERROR))
        report = None
        message = "Preflight passed. No simulator or model was executed."
        if spec["mode"] == "evaluation" and list(output.glob("*/agentic/units/*.json")):
            with telemetry.span("workbench.report.build"):
                report = build_report(output)
                (output / "report.json").write_text(json.dumps(report, indent=2))
        with store.session() as session:
            run = session.get(Experiment, run_id)
            if run.status == "interrupted":
                status, message = "interrupted", run.message
            elif run.status == "cancelling":
                status, message = "cancelled", "Execution stopped and the local slot was released."
            elif process.returncode != 0:
                status, message = "failed", f"AMP exited with code {process.returncode}; inspect worker.log."
            elif spec["mode"] == "evaluation":
                complete = report and complete_coverage(report, spec)
                status = "completed" if complete else "failed"
                message = "Evaluation finished; physical task outcomes are in the report." if complete else "AMP exited without all expected scored episode records."
            else:
                status = "completed"
                try:
                    preflight = json.loads((output / "worker.log").read_text())
                    (output / "preflight.json").write_text(json.dumps(preflight, indent=2))
                except ValueError:
                    pass
            run.status, run.message, run.report, run.finished_at = status, message, report, time.time()
            add_event(session, run_id, status, message)
    except BaseException as error:
        if process and process.poll() is None:
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=15)
        if claimed:
            with store.session() as session:
                run = session.get(Experiment, run_id)
                if run.status != "interrupted":
                    run.status = "cancelled" if run.status == "cancelling" else "failed"
                    run.message = str(error)[:1000] or type(error).__name__
                run.finished_at = time.time()
                add_event(session, run_id, run.status, run.message)
        raise
    finally:
        if process and process.stdin and not process.stdin.closed:
            process.stdin.close()
        slot.close()


def worker_main():
    settings = Settings()
    store = Store(settings.database_url)
    store.initialize()
    connection = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=3)
    stopped = threading.Event()

    def pump():
        while not stopped.is_set():
            try:
                recover_expired(store, settings.lease_seconds)
                dispatch(settings, store, connection)
            except Exception:
                logger.exception("Dispatcher unavailable; pending work remains in PostgreSQL")
            stopped.wait(2)

    thread = threading.Thread(target=pump, daemon=True)
    thread.start()
    try:
        Worker([Queue(QUEUE, connection=connection)], connection=connection).work(logging_level="INFO")
    finally:
        stopped.set()
        thread.join(timeout=5)
