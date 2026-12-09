"""Isolated workbench tests; no production records, credentials or model calls."""
import json
import os
import shutil
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from amp_workbench.api import create_app
from amp_workbench.configurations import make_configuration
from amp_workbench.db import Store
from amp_workbench.schemas import ConfigurationInput
from amp_workbench.settings import Settings

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    for relative in ("configs/tamu-models.yaml", "configs/routing-stages.yaml", "src/amp/agents/prompts/amp1.md",
                     "scripts/project-env.sh", "scripts/workbench-execute.sh", "src/amp/routing/cube_variants.py",
                     "src/amp/routing/manipulation_adapter.py", "src/amp/robots/capgym/official_robosuite.py",
                     "src/amp/robots/capgym/adapter.py"):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / relative, target)
    (root / "runs").mkdir()
    return root


@pytest.fixture
def database_url(tmp_path):
    url = os.environ.get("WORKBENCH_TEST_DATABASE_URL")
    if not url:
        yield f"sqlite:///{tmp_path / 'test.sqlite'}"
        return
    schema = "wb_test_" + uuid.uuid4().hex
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = make_url(url).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield isolated.render_as_string(hide_password=False)
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def settings(project, database_url):
    return Settings(root=project, database_url=database_url,
                    redis_url="redis://127.0.0.1:1/0",
                    amp_python=str(Path.home() / ".local/share/amp-routing/venv/bin/python"))


@pytest.fixture
def store(database_url):
    result = Store(database_url)
    result.initialize()
    yield result
    result.engine.dispose()


@pytest.fixture
def client(settings, store):
    with TestClient(create_app(settings, store)) as result:
        yield result


@pytest.fixture
def config(settings, store):
    result = make_configuration(settings, ConfigurationInput(name="Baseline GPT-4.1"))
    with store.session() as session:
        session.add(result)
        session.flush()
    return result


@pytest.fixture
def native_run(project):
    """Write the smallest original AMP record/trace format, not a fake report."""
    def build(name="sample", *, tasks=("cube_stack",), episodes=1, rows=None, final_newline=True):
        root = project / "runs" / name
        root.mkdir(parents=True)
        manifest = {"benchmark": "routing_manipulation", "harness": "amp1_assistive", "tasks": list(tasks),
                    "episodes": episodes, "episode_start": 0, "timeout_s": 300,
                    "reset_protocol": "robosuite_rng_in_place_v1", "task_variant_version": 1,
                    "routing": {"policy": "cheap", "cheap_model": "tamu-strong", "strong_model": "tamu-gpt54"}}
        (root / "routing_manifest.json").write_text(json.dumps(manifest))
        rows = rows if rows is not None else [{"task": task, "episode": index, "success": True}
                                               for task in tasks for index in range(episodes)]
        for number, row in enumerate(rows):
            task, index = row["task"], row["episode"]
            episode_id = f"test{number}"
            arm = "amp1_assistive__test"
            units = root / arm / "agentic/units"
            units.mkdir(parents=True, exist_ok=True)
            episode = root / arm / "agentic/episodes" / f"{task}__{episode_id}"
            (episode / "trace").mkdir(parents=True)
            success = row.get("success")
            record = {"arm_id": arm, "task": task, "episode": index, "episode_id": episode_id,
                      "status": row.get("status", "ok" if success is not None else "infra_error"), "success": success,
                      "wall_s": 5.0, "end_reason": "report", "attempted": True}
            (units / f"{task}__{index:04d}__{number}.json").write_text(json.dumps(record))
            (episode / "robot_result.json").write_text(json.dumps({"capx": {"fingerprint": f"state-{task}-{index}"}}))
            events = [{"kind": "agent.run.begin", "data": {}},
                      {"kind": "agent.routing.decision", "data": {"tier": "cheap", "model": "protected.gpt-4.1"}},
                      {"kind": "agent.llm.usage", "data": {"input_tokens": 100, "output_tokens": 20, "cost_usd": None}},
                      {"kind": "agent.run.end", "data": {"end_reason": "report", "totals": {"wall_s": 5}}}]
            payload = "\n".join(json.dumps(event) for event in events) + ("\n" if final_newline else "")
            (episode / "trace/agent.jsonl").write_text(payload)
            (episode / "images").mkdir()
            (episode / "images/scene.png").write_bytes(b"test-image")
        return root
    return build
