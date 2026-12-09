import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from redis import Redis
from sqlalchemy import case, func, select, text

from .configurations import make_configuration, serialize_configuration
from .db import Configuration, Experiment, RunEvent, Store
from .reports import artifact_root, compare_reports, discover_imports, list_artifacts, resolve_artifact
from .schemas import MODELS, TASKS, TERMINAL, ComparisonInput, ConfigurationInput, ExperimentInput, ImportInput
from .service import Conflict, cancel, get_run, import_run, serialize_run, submit
from .settings import Settings
from .presets import PRESETS, architecture
from .telemetry import HTTPTracingMiddleware, Telemetry, carrier
from .trace_view import build_trace_view
from opentelemetry.trace import SpanKind
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST


def create_app(settings=None, store=None):
    settings = settings or Settings()
    store = store or Store(settings.database_url)
    telemetry = Telemetry(settings, "api")
    telemetry.setup_metrics(store)

    @asynccontextmanager
    async def lifespan(_):
        store.initialize()
        try:
            yield
        finally:
            telemetry.shutdown()
            store.engine.dispose()

    app = FastAPI(title="AMP Workbench", version="0.1.0", lifespan=lifespan)
    app.state.store = store
    app.state.telemetry = telemetry
    app.add_middleware(HTTPTracingMiddleware, telemetry=telemetry)

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(telemetry.metrics(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.exception_handler(ValueError)
    async def invalid(_, error):
        return JSONResponse(status_code=409 if isinstance(error, Conflict) else 422, content={"detail": str(error)})

    @app.exception_handler(LookupError)
    async def missing(_, error):
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @app.get("/api/health")
    def health():
        with store.session() as session:
            session.execute(text("SELECT 1"))
        broker, worker = False, False
        try:
            connection = Redis.from_url(settings.redis_url, socket_connect_timeout=0.5, socket_timeout=0.5)
            broker = connection.ping()
            worker = bool(connection.get("amp-workbench:dispatcher"))
            connection.close()
        except Exception:
            pass
        return {"database": "ready", "broker": "ready" if broker else "unavailable",
                "worker": "ready" if worker else "offline", "execution_slots": 1,
                "version": "0.1.0", "local_only": True}

    @app.get("/api/catalog")
    def catalog():
        return {"models": [{"id": key, "name": value} for key, value in MODELS.items()], "tasks": list(TASKS),
                "presets": list(PRESETS.values()),
                "prompt": "Original AMP1 prompt (fingerprinted; editing is outside this MVP)",
                "billing": "TAMU prices unavailable; token counts are reported without dollar estimates."}

    @app.get("/api/configurations")
    def configurations():
        with store.session() as session:
            return [serialize_configuration(c) for c in session.scalars(select(Configuration).order_by(Configuration.created_at.desc()))]

    @app.post("/api/configurations", status_code=201)
    def create_configuration(body: ConfigurationInput):
        config = make_configuration(settings, body)
        with store.session() as session:
            session.add(config)
            session.flush()
            return serialize_configuration(config)

    @app.get("/api/experiments")
    def experiments(limit: int = Query(default=100, ge=1, le=200), offset: int = Query(default=0, ge=0)):
        with store.session() as session:
            return [serialize_run(r) for r in session.scalars(select(Experiment).order_by(Experiment.created_at.desc(), Experiment.id.desc()).offset(offset).limit(limit))]

    @app.get("/api/experiments/stats")
    def experiment_stats():
        with store.session() as session:
            columns = [func.count(Experiment.id),
                       func.sum(case((Experiment.origin == "imported", 1), else_=0))]
            columns.extend(func.sum(case((Experiment.status == status, 1), else_=0)) for status in ("queued", "running", "cancelling"))
            columns.extend(func.sum(Experiment.report["summary"][key].as_integer()) for key in ("scored", "model_requests"))
            values = session.execute(select(*columns)).one()
            return dict(zip(("total", "imported", "queued", "running", "cancelling", "scored_episodes", "model_requests"), (value or 0 for value in values)))

    @app.post("/api/experiments", status_code=202)
    def create_experiment(body: ExperimentInput, idempotency_key: str | None = Header(default=None, min_length=1, max_length=128)):
        with store.session() as session:
            config = session.get(Configuration, body.config_id)
            if config and config.snapshot.get("provenance") == "historical_recorded":
                raise ValueError("create a new configuration to launch an experiment; historical configurations are read-only")
        with telemetry.span("workbench.experiment.submit", kind=SpanKind.PRODUCER,
                            attributes={"messaging.system": "redis", "messaging.destination.name": "amp-workbench",
                                        "workbench.mode": body.mode}) as span:
            result = submit(store, body, idempotency_key, trace_context=carrier())
            span.set_attribute("workbench.experiment.id", result["id"])
            telemetry.event("experiment.submitted", experiment_id=result["id"], status=result["status"])
            return result

    @app.get("/api/experiments/{run_id}")
    def experiment(run_id: str):
        with store.session() as session:
            return serialize_run(get_run(session, run_id))

    @app.get("/api/experiments/{run_id}/infrastructure")
    def infrastructure(run_id: str):
        with store.session() as session:
            run = get_run(session, run_id)
        return build_trace_view(settings, run)

    @app.post("/api/experiments/{run_id}/cancel")
    def cancel_experiment(run_id: str):
        return cancel(store, run_id)

    @app.get("/api/experiments/{run_id}/events")
    def events(run_id: str, after: int = Query(default=0, ge=0)):
        with store.session() as session:
            get_run(session, run_id)
            return [{"id": e.id, "created_at": e.created_at, "kind": e.kind, "message": e.message}
                    for e in session.scalars(select(RunEvent).where(RunEvent.experiment_id == run_id, RunEvent.id > after).order_by(RunEvent.id).limit(500))]

    @app.get("/api/experiments/{run_id}/stream")
    async def stream(run_id: str, request: Request, after: int = Query(default=0, ge=0)):
        with store.session() as session:
            get_run(session, run_id)

        async def generate():
            cursor = after
            while not await request.is_disconnected():
                rows = events(run_id, cursor)
                for row in rows:
                    cursor = row["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(row)}\n\n"
                with store.session() as session:
                    status = get_run(session, run_id).status
                if status in TERMINAL and len(rows) < 500:
                    yield f"event: finished\ndata: {json.dumps({'status': status})}\n\n"
                    break
                yield ": heartbeat\n\n"
                await asyncio.sleep(1)
        return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    def root_for(run_id):
        with store.session() as session:
            return artifact_root(settings, get_run(session, run_id))

    @app.get("/api/experiments/{run_id}/artifacts")
    def artifacts(run_id: str):
        return list_artifacts(root_for(run_id))

    @app.get("/api/experiments/{run_id}/artifact")
    def artifact(run_id: str, path: str):
        root = root_for(run_id)
        target = resolve_artifact(root, path)
        return FileResponse(target, headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/experiments/{run_id}/trace")
    def trace(run_id: str, path: str, offset: int = Query(default=0, ge=0), limit: int = Query(default=80, ge=1, le=200)):
        root = root_for(run_id)
        target = resolve_artifact(root, path, required_kind="trace")
        rows, next_offset = [], offset
        with target.open() as source:
            for index, line in enumerate(source):
                if index < offset:
                    continue
                if not line.endswith("\n"):
                    next_offset = index
                    break
                next_offset = index + 1
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                # Keep the event viewer bounded even when a model emits a large tool result.
                detail = json.dumps(event.get("data") or {}, ensure_ascii=False)
                rows.append({"index": index, "kind": event.get("kind"), "time": event.get("t"), "detail": detail[:4000], "truncated": len(detail) > 4000})
                if len(rows) >= limit:
                    break
        return {"events": rows, "next_offset": next_offset}

    @app.get("/api/imports")
    def imports():
        roots = settings.root / "runs"
        return discover_imports(roots)

    @app.post("/api/imports", status_code=201)
    def import_experiment(body: ImportInput):
        return import_run(settings, store, body)

    @app.post("/api/comparisons")
    def compare(body: ComparisonInput):
        with store.session() as session:
            baseline, candidate = get_run(session, body.baseline_id), get_run(session, body.candidate_id)
            result = compare_reports(baseline, candidate, body)
            bc, cc = session.get(Configuration, baseline.config_id), session.get(Configuration, candidate.config_id)
            protocol_keys = ("task_protocol", "variant_version")
            if any(not bc.snapshot.get(k) or bc.snapshot.get(k) != cc.snapshot.get(k) for k in protocol_keys):
                result = {"decision": "blocked", "reasons": ["Reset protocol and task-grader versions must match and be recorded."], "checks": []}
            left_grader, right_grader = bc.snapshot.get("grader_sha256"), cc.snapshot.get("grader_sha256")
            harness_differs = bc.snapshot.get("harness") != cc.snapshot.get("harness")
            if (left_grader and right_grader and left_grader != right_grader) or (harness_differs and (
                    not left_grader or not right_grader or any(c.snapshot.get("harness") not in {p["harness"] for p in PRESETS.values()} for c in (bc, cc)))):
                result = {"decision": "blocked", "reasons": ["Cross-harness comparisons require supported presets and matching recorded grader fingerprints. Create fresh configurations for historical runs without grader provenance."], "checks": []}
            def identity(run, configuration):
                snapshot = configuration.snapshot
                routing = snapshot.get("routing") or {}
                model = snapshot.get("served_model") or snapshot.get("model") or "Not recorded"
                if routing.get("policy") in {"staged", "adaptive"}:
                    model = f"{routing.get('cheap_model', '?')} + {routing.get('strong_model', '?')} ({routing['policy']})"
                return {"id": run.id, "name": run.name, "model": model, "configuration": configuration.name,
                        "architecture": architecture(snapshot)["name"], "harness": snapshot.get("harness")}
            differences = []
            for key, label in (("model", "Model"), ("harness", "Harness"), ("preset_id", "Architecture preset"),
                               ("prompt_sha256", "Prompt fingerprint"), ("episode_timeout_s", "Episode time budget")):
                if bc.snapshot.get(key) != cc.snapshot.get(key):
                    def value(snapshot):
                        raw = snapshot.get(key)
                        return PRESETS[raw]["name"] if key == "preset_id" and raw in PRESETS else raw
                    differences.append({"field": key, "name": label, "baseline": value(bc.snapshot), "candidate": value(cc.snapshot)})
            return {"baseline_id": baseline.id, "candidate_id": candidate.id,
                    "baseline": identity(baseline, bc), "candidate": identity(candidate, cc), "configuration_changes": differences, **result}

    if settings.frontend.is_dir():
        app.mount("/", StaticFiles(directory=settings.frontend, html=True), name="web")
    return app
