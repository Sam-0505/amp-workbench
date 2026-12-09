from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select

from amp_workbench.db import Configuration, Experiment, RunEvent
from amp_workbench.schemas import ExperimentInput
from amp_workbench.service import submit


def payload(config):
    return {"name": "Cube baseline", "config_id": config.id, "tasks": ["cube_stack"], "mode": "preflight"}


def test_configuration_is_immutable_and_budget_changes_are_versioned(client):
    body = {"name": "Baseline", "model": "tamu-strong", "max_model_calls": 8}
    a = client.post("/api/configurations", json=body)
    b = client.post("/api/configurations", json={**body, "max_model_calls": 12})
    assert a.status_code == b.status_code == 201
    left, right = a.json(), b.json()
    assert left["id"] != right["id"]
    assert left["fingerprint"] != right["fingerprint"]
    assert left["snapshot"]["prompt_sha256"] == right["snapshot"]["prompt_sha256"]
    assert left["snapshot"]["routing"]["episode_max_model_calls"] == 8
    assert right["snapshot"]["routing"]["episode_max_model_calls"] == 12
    assert client.patch(f"/api/configurations/{left['id']}", json={"name": "edit"}).status_code in {404, 405}
    saved = next(row for row in client.get("/api/configurations").json() if row["id"] == left["id"])
    assert saved["snapshot"] == left["snapshot"]


def test_submit_is_durable_when_broker_is_down_and_default_is_preflight(client, config, store):
    health = client.get("/api/health").json()
    assert health["broker"] == "unavailable"
    response = client.post("/api/experiments", json={"name": "No broker", "config_id": config.id})
    assert response.status_code == 202
    run = response.json()
    assert run["mode"] == "preflight"
    assert run["status"] == "queued"
    assert run["report"] is None
    with store.session() as session:
        assert session.get(Experiment, run["id"]).status == "queued"
        assert session.scalar(select(func.count()).select_from(RunEvent).where(RunEvent.experiment_id == run["id"])) == 1


def test_repeated_submission_returns_same_run_and_different_payload_conflicts(client, config):
    headers = {"Idempotency-Key": "submit-123"}
    first = client.post("/api/experiments", json=payload(config), headers=headers)
    second = client.post("/api/experiments", json=payload(config), headers=headers)
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    conflict = client.post("/api/experiments", json={**payload(config), "tasks": ["cube_restack"]}, headers=headers)
    assert conflict.status_code == 409
    assert len(client.get("/api/experiments").json()) == 1


def test_concurrent_identical_submissions_create_one_run(store, config):
    barrier = Barrier(6)
    body = ExperimentInput(**payload(config))
    def send(_):
        barrier.wait(timeout=10)
        return submit(store, body, "same-concurrent-key")["id"]
    with ThreadPoolExecutor(max_workers=6) as executor:
        ids = list(executor.map(send, range(6)))
    assert len(set(ids)) == 1
    with store.session() as session:
        assert session.scalar(select(func.count()).select_from(Experiment)) == 1
        assert session.scalar(select(func.count()).select_from(RunEvent)) == 1


@pytest.mark.parametrize("changes", [
    {"tasks": ["cube_stack", "cube_stack"]}, {"tasks": ["arbitrary_shell_command"]},
    {"episodes": 0}, {"episodes": 999}, {"mode": "shell"}, {"unknown": "value"},
])
def test_invalid_experiment_never_reaches_queue(client, config, changes):
    assert client.post("/api/experiments", json={**payload(config), **changes}).status_code == 422
    assert client.get("/api/experiments").json() == []


def test_missing_configuration_and_run_are_404(client):
    assert client.post("/api/experiments", json={"name": "Missing", "config_id": "missing"}).status_code == 404
    assert client.get("/api/experiments/missing").status_code == 404
    assert client.post("/api/experiments/missing/cancel").status_code == 404


def test_cancel_queued_is_final_and_idempotent(client, config):
    run = client.post("/api/experiments", json=payload(config)).json()
    url = f"/api/experiments/{run['id']}/cancel"
    first, second = client.post(url).json(), client.post(url).json()
    assert first["status"] == second["status"] == "cancelled"
    assert first["finished_at"] == second["finished_at"]
    events = client.get(f"/api/experiments/{run['id']}/events").json()
    assert [row["kind"] for row in events] == ["queued", "cancelled"]
    stream = client.get(f"/api/experiments/{run['id']}/stream")
    assert stream.status_code == 200
    assert "event: finished" in stream.text
    assert '"status": "cancelled"' in stream.text


def test_registry_rejects_literal_secret_before_persisting(client, project, store):
    target = project / "configs/tamu-models.yaml"
    target.write_text(target.read_text().replace("api_key_env: TAMU_API_KEY", "api_key: forbidden-literal-secret"))
    response = client.post("/api/configurations", json={"name": "bad registry"})
    assert response.status_code == 422
    assert "forbidden-literal-secret" not in response.text
    with store.session() as session:
        assert session.scalar(select(func.count()).select_from(Configuration)) == 0


def test_cancel_request_is_not_lost_when_worker_claims_during_request(store, config, monkeypatch):
    from sqlalchemy import update
    from amp_workbench.service import cancel
    run = submit(store, ExperimentInput(**payload(config)))
    session_class = store.sessions.class_
    original = session_class.execute
    raced = False

    def execute_with_worker_claim(session, statement, *args, **kwargs):
        nonlocal raced
        if not raced and getattr(statement, "is_update", False) and statement.table.name == "experiments":
            raced = True
            # Another transaction claims the run after cancel read `queued`, before its CAS.
            with store.session() as claimant:
                original(claimant, update(Experiment).where(Experiment.id == run["id"]).values(status="running"))
        return original(session, statement, *args, **kwargs)

    monkeypatch.setattr(session_class, "execute", execute_with_worker_claim)
    result = cancel(store, run["id"])
    assert raced
    assert result["status"] == "cancelling", "Cancellation must survive a concurrent queue-to-running transition"
