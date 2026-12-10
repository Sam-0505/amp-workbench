"""Measure an isolated real control plane with an explicitly synthetic executor."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import re
import signal
import socket
import subprocess
import sys
import time
import uuid

import httpx
import psutil
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url

from amp_workbench.configurations import make_configuration
from amp_workbench.db import Experiment, RunEvent, Store, add_event
from amp_workbench.schemas import ConfigurationInput
from amp_workbench.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
HOST = "http://127.0.0.1:8766"
WARMUP_S = 5
ARCHIVE_RECORDS = 200
TARGETS = {"api_p95_ms": 500, "api_failure_rate_below": 0.01,
           "job_loss": 0, "duplicate_executions": 0}


def capture_sources(destination):
    paths = list((ROOT / "workbench/amp_workbench").glob("*.py")) + list(HERE.glob("*")) + [
        ROOT / "workbench/pyproject.toml", ROOT / "workbench/requirements.lock",
        ROOT / "scripts/benchmark-workbench.sh", ROOT / "scripts/benchmark-workbench.ps1"]
    files = {}
    for path in paths:
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        payload = path.read_bytes()
        files[relative.as_posix()] = hashlib.sha256(payload).hexdigest()
        saved = destination / "source-files" / relative
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(payload)
    manifest = {"captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "working_tree_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)),
        "files_sha256": files}
    (destination / "source-manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def cpu_model():
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return platform.processor()


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def parse_stats(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    aggregate = next(row for row in rows if row["Name"] == "Aggregated")
    def normalize(row):
        count = int(row["Request Count"])
        failures = int(row["Failure Count"])
        return {"name": row["Name"], "requests": count, "failures": failures,
                "failure_rate": failures / count if count else None,
                "rps": float(row["Requests/s"]), "p50_ms": float(row["50%"]),
                "p95_ms": float(row["95%"]), "p99_ms": float(row["99%"]),
                "mean_ms": float(row["Average Response Time"])}
    result = normalize(aggregate)
    result["endpoints"] = [normalize(row) for row in rows if row["Name"] != "Aggregated"]
    return result


def port_free(port):
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def request(client, method, path, *, body=None, key=None):
    response = client.request(method, path, json=body,
                              headers={"Idempotency-Key": key} if key else None)
    response.raise_for_status()
    return response.json()


def main():
    def terminate(signum, _frame):
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, terminate)
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, nargs="+", default=[1, 5, 10])
    parser.add_argument("--seconds", type=int, default=20, help="Measurement seconds after five-second warmup")
    parser.add_argument("--jobs", type=int, default=10)
    parser.add_argument("--locust-python", type=Path, default=Path.home() / ".local/share/amp-workbench/benchmark-venv/bin/python")
    args = parser.parse_args()
    if not (5 <= args.seconds <= 120 and 1 <= args.jobs <= 20 and all(1 <= value <= 50 for value in args.users)):
        parser.error("Use 5–120 seconds, 1–20 jobs, and 1–50 concurrent users")
    for port in (8766, 56380):
        if not port_free(port):
            raise RuntimeError(f"Benchmark port {port} is already occupied; no process was stopped")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    destination = ROOT / ".local/loadtests" / run_id
    destination.mkdir(parents=True)
    (destination / "redis").mkdir()
    source_manifest = capture_sources(destination)
    schema = "wb_loadtest_" + uuid.uuid4().hex
    base_url = Settings().database_url
    database = make_url(base_url)
    if database.get_backend_name() != "postgresql" or database.host not in {"127.0.0.1", "localhost"} or database.port != 54329:
        raise RuntimeError("This benchmark is restricted to the local development PostgreSQL server on port 54329")
    admin = create_engine(base_url)
    isolated_url = database.update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string(hide_password=False)
    environment = dict(os.environ, WORKBENCH_ROOT=str(ROOT), WORKBENCH_DATABASE_URL=isolated_url,
                       WORKBENCH_REDIS_URL="redis://127.0.0.1:56380/0", WORKBENCH_DATA_DIR=str(destination / "service"),
                       WORKBENCH_BENCHMARK="1", PYTHONPATH=f"{ROOT / 'workbench'}:{ROOT / 'src'}",
                       OTEL_TRACES_SAMPLER="parentbased_always_on")
    for name in list(environment):
        if name.startswith("OTEL_EXPORTER_") or name in {"TAMU_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"}:
            environment.pop(name, None)
    settings = Settings(root=ROOT, database_url=isolated_url, redis_url=environment["WORKBENCH_REDIS_URL"],
                        data_dir=destination / "service")
    owned, logs = [], []
    store = None
    result = {"run_id": run_id, "created_at_utc": datetime.now(timezone.utc).isoformat(),
              "targets": TARGETS, "profile": {"users": args.users, "measurement_seconds_per_stage": args.seconds,
              "warmup_seconds_per_stage": WARMUP_S, "spawn_rate": "all users per second", "dataset_records": ARCHIVE_RECORDS,
              "arrival_model": "closed-loop concurrent users, zero think time", "api_processes": 1, "worker_processes": 1,
              "synthetic_subprocess_delay_s": 0.1, "tracing": "Local JSON spans enabled; OTLP export disabled",
              "read_mix_weights": {"history_100": 3, "stats": 2, "detail": 2, "events": 1, "configurations": 1, "catalog": 1}},
              "environment": {"platform": platform.platform(), "python": platform.python_version(),
              "cpu": cpu_model(), "logical_cpu_count": psutil.cpu_count(),
              "visible_ram_gib": round(psutil.virtual_memory().total / 1024**3, 2),
              "source_commit": source_manifest["source_commit"], "source_working_tree_dirty": source_manifest["working_tree_dirty"],
              "package_versions": {name: importlib.metadata.version(name) for name in (
                  "fastapi", "uvicorn", "sqlalchemy", "redis", "rq", "opentelemetry-sdk", "httpx")}},
              "isolation": {"postgres_schema": schema, "api_port": 8766, "redis_port": 56380,
              "data_directory": destination.relative_to(ROOT).as_posix()}, "api_stages": [], "no_model_calls": True,
              "no_gpu_or_simulator": True}

    def launch(name, command):
        log = (destination / f"{name}.log").open("w")
        logs.append(log)
        process = subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        owned.append(process)
        return process

    try:
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        store = Store(isolated_url)
        store.initialize()
        config = make_configuration(settings, ConfigurationInput(name="Synthetic benchmark configuration", max_model_calls=1))
        result["environment"]["amp_execution_sha256"] = config.snapshot["execution_sha256"]
        with store.session() as session:
            session.add(config)
            session.flush()
            ids = []
            for index in range(ARCHIVE_RECORDS):
                run = Experiment(name=f"Synthetic archived preflight {index:03d}", config_id=config.id,
                    mode="preflight", origin="workbench", status="completed", created_at=time.time() - 1000 - index,
                    started_at=time.time() - 999 - index, finished_at=time.time() - 998 - index,
                    spec={"tasks": ["cube_lifting"], "episodes": 1, "episode_start": 0, "mode": "preflight"},
                    message="Synthetic archived fixture; no robot or model execution.")
                session.add(run)
                session.flush()
                ids.append(run.id)
                add_event(session, run.id, "completed", "Synthetic archive fixture")
        (destination / "ids.json").write_text(json.dumps(ids))
        environment["WORKBENCH_BENCHMARK_IDS"] = str(destination / "ids.json")
        launch("redis", ["redis-server", "--bind", "127.0.0.1", "--port", "56380", "--save", "", "--appendonly", "no",
                         "--dir", str(destination / "redis"), "--daemonize", "no"])
        api_process = launch("api", [sys.executable, "-m", "amp_workbench.cli", "api", "--port", "8766"])
        launch("worker", [sys.executable, str(HERE / "worker.py")])
        with httpx.Client(base_url=HOST, timeout=15) as client:
            deadline = time.monotonic() + 30
            while True:
                try:
                    health = request(client, "GET", "/api/health")
                    if all(health[key] == "ready" for key in ("database", "broker", "worker")):
                        break
                except (httpx.HTTPError, ValueError):
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("Isolated services did not become ready; inspect run logs")
                time.sleep(0.25)
            # Warm the real API routes before starting the generator's timed warmup.
            for path in ("/api/catalog", "/api/configurations", "/api/experiments/stats", "/api/experiments?limit=100"):
                request(client, "GET", path)
            result["environment"]["locust"] = subprocess.check_output([str(args.locust_python), "-m", "locust", "--version"], text=True).strip()
            for users in args.users:
                prefix = destination / f"users-{users}"
                environment["WORKBENCH_BENCHMARK_STAGE_METADATA"] = str(prefix) + "-metadata.json"
                environment["WORKBENCH_BENCHMARK_WARMUP_S"] = str(WARMUP_S)
                command = [str(args.locust_python), "-m", "locust", "-f", str(HERE / "locustfile.py"), "--headless",
                           "--host", HOST, "--users", str(users), "--spawn-rate", str(users),
                           "--run-time", str(args.seconds + WARMUP_S + 1) + "s", "--stop-timeout", "5",
                           "--reset-stats", "--only-summary", "--csv", str(prefix), "--csv-full-history", "--html", str(prefix) + ".html"]
                process = launch(f"locust-{users}", command)
                generator, api_stats = psutil.Process(process.pid), psutil.Process(api_process.pid)
                generator.cpu_percent(); api_stats.cpu_percent()
                observations = []
                deadline = time.monotonic() + args.seconds + WARMUP_S + 45
                while process.poll() is None:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Locust did not stop within its bounded test duration")
                    time.sleep(0.5)
                    try:
                        observations.append((generator.cpu_percent(), api_stats.cpu_percent(), api_stats.memory_info().rss))
                    except psutil.NoSuchProcess:
                        pass
                stage = parse_stats(Path(str(prefix) + "_stats.csv"))
                metadata = json.loads(Path(str(prefix) + "-metadata.json").read_text())
                stage.update(users=users, spawned_users=metadata["spawned_users"], locust_exit_code=process.returncode,
                             measurement_started_at=metadata["measurement_started_at"], warmup_s=WARMUP_S)
                stage["observed_statistics_window_s"] = stage["requests"] / stage["rps"] if stage["rps"] else None
                stage["target_passed"] = stage["p95_ms"] <= TARGETS["api_p95_ms"] and stage["failure_rate"] < TARGETS["api_failure_rate_below"]
                stage["warnings"] = []
                if stage["requests"] < 100:
                    stage["warnings"].append("Fewer than 100 measured requests; tail percentiles are weak")
                if stage["spawned_users"] != users:
                    stage["warnings"].append("Requested concurrency was not reached")
                if observations:
                    stage["generator_mean_cpu_percent_of_one_core"] = round(sum(row[0] for row in observations) / len(observations), 2)
                    stage["api_mean_cpu_percent_of_one_core"] = round(sum(row[1] for row in observations) / len(observations), 2)
                    stage["api_peak_rss_mib"] = round(max(row[2] for row in observations) / 1024**2, 2)
                    if stage["generator_mean_cpu_percent_of_one_core"] > 85:
                        stage["warnings"].append("Load-generator CPU may limit achieved throughput")
                result["api_stages"].append(stage)
                (destination / "summary.json").write_text(json.dumps(result, indent=2))
                print(json.dumps({"stage_users": users, **{key: stage[key] for key in ("requests", "rps", "p95_ms", "failures", "target_passed")}}), flush=True)

            def submit_one(index, duplicate=False):
                body = {"name": f"Synthetic measured job {index:02d}", "config_id": config.id, "mode": "preflight",
                        "tasks": ["cube_lifting"], "episodes": 1, "episode_start": 0}
                began = time.perf_counter()
                value = request(client, "POST", "/api/experiments", body=body, key=f"benchmark-{run_id}-{index}")
                return value, (time.perf_counter() - began) * 1000
            burst_began = time.time()
            with ThreadPoolExecutor(max_workers=min(10, args.jobs)) as pool:
                submitted = list(pool.map(submit_one, range(args.jobs)))
            job_ids = [row[0]["id"] for row in submitted]
            replays = [submit_one(index, True)[0]["id"] for index in range(args.jobs)]
            assert replays == job_ids, "Idempotent replay returned different experiment IDs"
            peak_queued = 0
            deadline = time.monotonic() + 300
            while True:
                with store.session() as session:
                    jobs = list(session.scalars(select(Experiment).where(Experiment.id.in_(job_ids))))
                    peak_queued = max(peak_queued, sum(job.status == "queued" for job in jobs))
                if all(job.status in {"completed", "failed", "cancelled", "interrupted"} for job in jobs):
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError("Synthetic queue burst did not drain within 300 seconds")
                time.sleep(0.25)
            with store.session() as session:
                running_counts = dict(session.execute(select(RunEvent.experiment_id, func.count()).where(
                    RunEvent.experiment_id.in_(job_ids), RunEvent.kind == "running").group_by(RunEvent.experiment_id)).all())
            waits = [job.started_at - job.created_at for job in jobs if job.started_at]
            executions = [job.finished_at - job.started_at for job in jobs if job.started_at and job.finished_at]
            span = max(job.finished_at for job in jobs) - min(job.created_at for job in jobs)
            completed = sum(job.status == "completed" for job in jobs)
            result["queue_burst"] = {"unique_submissions": args.jobs, "idempotent_replays": args.jobs,
                "persisted_unique_jobs": len(set(job_ids)), "completed": completed,
                "status_counts": {status: sum(job.status == status for job in jobs) for status in {job.status for job in jobs}},
                "duplicate_executions": sum(max(0, value - 1) for value in running_counts.values()),
                "jobs_without_execution": sum(running_counts.get(identifier, 0) == 0 for identifier in job_ids),
                "acceptance_p50_ms": percentile([row[1] for row in submitted], 0.50),
                "acceptance_p95_ms": percentile([row[1] for row in submitted], 0.95),
                "queue_wait_p50_s": percentile(waits, 0.50), "queue_wait_p95_s": percentile(waits, 0.95),
                "execution_p50_s": percentile(executions, 0.50), "execution_p95_s": percentile(executions, 0.95),
                "drain_s_from_first_submission": span, "completed_jobs_per_minute": completed / span * 60,
                "peak_observed_queued": peak_queued, "observation_wall_s": time.time() - burst_began,
                "target_passed": completed == args.jobs and len(set(job_ids)) == args.jobs and all(running_counts.get(identifier) == 1 for identifier in job_ids)}
            print(json.dumps({"queue_burst": result["queue_burst"]}), flush=True)
        result["completed"] = True
    except BaseException as error:
        result["completed"] = False
        result["error_type"] = type(error).__name__
        raise
    finally:
        for process in reversed(owned):
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    continue
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
        for log in logs:
            log.close()
        if store:
            store.engine.dispose()
        if re.fullmatch(r"wb_loadtest_[0-9a-f]{32}", schema):
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin.dispose()
        result["cleanup"] = {"owned_processes_stopped": all(process.poll() is not None for process in owned),
                             "isolated_schema_dropped": True}
        (destination / "summary.json").write_text(json.dumps(result, indent=2))
        print("Report: " + str(destination / "summary.json"), flush=True)


if __name__ == "__main__":
    main()
