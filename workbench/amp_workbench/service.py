import json
import time
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .configurations import fingerprint
from .db import Configuration, Experiment, RunEvent, add_event
from .reports import build_report, complete_coverage, contained_path
from .schemas import TERMINAL
from .telemetry import trace_id


class Conflict(ValueError):
    pass


def get_run(session, run_id):
    run = session.get(Experiment, run_id)
    if run is None:
        raise LookupError("experiment not found")
    return run


def serialize_run(run):
    return {**{k: getattr(run, k) for k in ("id", "name", "config_id", "status", "mode", "origin", "spec", "created_at", "started_at", "finished_at", "heartbeat_at", "message", "report")},
            "trace_id": trace_id(run.spec.get("_trace_context") or {})}


def submit(store, body, key=None, *, trace_context=None):
    request_hash = fingerprint(body.model_dump())
    try:
        with store.session() as session:
            if not session.get(Configuration, body.config_id):
                raise LookupError("configuration not found")
            if key:
                existing = session.scalar(select(Experiment).where(Experiment.idempotency_key == key))
                if existing:
                    if existing.request_hash != request_hash:
                        raise Conflict("this idempotency key was already used with a different request")
                    return serialize_run(existing)
            spec = body.model_dump()
            if trace_context:
                spec["_trace_context"] = {key: trace_context[key] for key in ("traceparent", "tracestate") if trace_context.get(key)}
            run = Experiment(name=body.name, config_id=body.config_id, spec=spec,
                             mode=body.mode, idempotency_key=key, request_hash=request_hash)
            session.add(run)
            session.flush()
            add_event(session, run.id, "queued", "Saved to the durable queue; waiting for the worker.")
            return serialize_run(run)
    except IntegrityError:
        if not key:
            raise
        with store.session() as session:
            existing = session.scalar(select(Experiment).where(Experiment.idempotency_key == key))
            if not existing or existing.request_hash != request_hash:
                raise Conflict("this idempotency key was already used with a different request")
            return serialize_run(existing)


def cancel(store, run_id):
    while True:
        with store.session() as session:
            run = get_run(session, run_id)
            if run.status in TERMINAL or run.status == "cancelling":
                return serialize_run(run)
            status = "cancelled" if run.status == "queued" else "cancelling"
            result = session.execute(update(Experiment).where(Experiment.id == run_id, Experiment.status == run.status).values(
                status=status, message="Cancellation requested.", **({"finished_at": time.time()} if status == "cancelled" else {})))
            if result.rowcount:
                add_event(session, run_id, status, "Cancelled before execution." if status == "cancelled" else "Worker will stop this experiment and release its execution slot.")
                session.expire(run)
                return serialize_run(run)
            # A worker may claim queued -> running during our update. Re-read
            # in a fresh transaction so cancellation cannot be silently lost.


def import_run(settings, store, body):
    root = contained_path(settings.root / "runs", body.relative_path)
    if not root.is_dir() or not (root / "routing_manifest.json").is_file():
        raise ValueError("select an AMP run directory containing routing_manifest.json")
    report = build_report(root)
    manifest = json.loads((root / "routing_manifest.json").read_text())
    routing = manifest.get("routing") or {}
    parent_manifest = next((p / "routing_manifest.json" for p in root.parents if p.is_relative_to(settings.root / "runs") and (p / "routing_manifest.json").is_file()), None)
    parent = json.loads(parent_manifest.read_text()) if parent_manifest else {}
    snapshot = {"routing": routing, "model": routing.get("cheap_model") if routing.get("policy") == "cheap" else routing.get("strong_model", "historical"),
                "episode_timeout_s": manifest.get("timeout_s"), "harness": manifest.get("harness"),
                "task_protocol": manifest.get("reset_protocol"), "variant_version": manifest.get("task_variant_version"),
                "execution_sha256": parent.get("execution_source_sha256"), "provenance": "historical_recorded",
                "original_manifest": manifest, "benchmark_manifest": parent}
    key = fingerprint({"path": str(root), "manifest": manifest})
    with store.session() as session:
        existing = session.scalar(select(Experiment).where(Experiment.import_key == key))
        if existing:
            return serialize_run(existing)
        config = Configuration(name=f"Imported · {body.name}"[:100], fingerprint=fingerprint(snapshot), snapshot=snapshot)
        session.add(config)
        session.flush()
        episodes = report["episodes"]
        complete = complete_coverage(report, manifest)
        run = Experiment(name=body.name, config_id=config.id, status="completed" if complete else "failed", mode="evaluation", origin="imported",
                         spec={"tasks": sorted({r["task"] for r in episodes}), "episodes": manifest.get("episodes"),
                               "episode_start": manifest.get("episode_start", 0)},
                         output_path=root.relative_to(settings.root).as_posix(), report=report, import_key=key, finished_at=time.time(),
                         message="Imported existing AMP records; no new model requests." if complete else "Imported incomplete records; inspect missing or unscored episodes.")
        session.add(run)
        session.flush()
        add_event(session, run.id, "imported", run.message)
        return serialize_run(run)


def recover_expired(store, lease_seconds=60):
    with store.session() as session:
        rows = session.scalars(select(Experiment).where(Experiment.status.in_(["running", "cancelling"]), Experiment.heartbeat_at < time.time() - lease_seconds)).all()
        for run in rows:
            result = session.execute(update(Experiment).where(Experiment.id == run.id, Experiment.status.in_(["running", "cancelling"]), Experiment.heartbeat_at == run.heartbeat_at).values(
                status="interrupted", finished_at=time.time(), message="Worker heartbeat expired. Review artifacts and submit a fresh run; execution is never automatically replayed."))
            if result.rowcount:
                add_event(session, run.id, "interrupted", "Worker heartbeat expired; no automatic retry.")
        return len(rows)
