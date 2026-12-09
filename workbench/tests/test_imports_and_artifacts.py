import json
import os
from pathlib import Path

import pytest
from sqlalchemy import select

from amp_workbench.db import Experiment


def import_sample(client, root):
    response = client.post("/api/imports", json={"relative_path": root.name, "name": "Historical run"})
    assert response.status_code == 201, response.text
    return response.json()


def test_import_preserves_native_scores_and_is_idempotent(client, native_run):
    root = native_run()
    first, second = import_sample(client, root), import_sample(client, root)
    assert first["id"] == second["id"]
    assert first["origin"] == "imported"
    assert first["status"] == "completed"
    assert first["report"]["summary"]["model_requests"] == 1
    assert len(client.get("/api/experiments").json()) == 1
    assert client.post("/api/experiments", json={"name": "Rerun old", "config_id": first["config_id"]}).status_code == 422


@pytest.mark.parametrize("path", ["../outside", "/etc", "missing-run"])
def test_import_rejects_missing_and_outside_directories(client, path):
    response = client.post("/api/imports", json={"relative_path": path})
    assert response.status_code == 422
    assert client.get("/api/experiments").json() == []


def test_import_marks_missing_or_unscored_episodes_failed(client, native_run):
    root = native_run(episodes=2, rows=[{"task": "cube_stack", "episode": 0, "success": None}])
    result = import_sample(client, root)
    assert result["status"] == "failed"
    assert result["report"]["summary"]["unscored"] == 1


def test_import_requires_expected_task_episode_coverage_not_just_count(client, native_run):
    root = native_run(tasks=("cube_stack",), episodes=2, rows=[
        {"task": "cube_stack", "episode": 0, "success": True},
        {"task": "cube_restack", "episode": 0, "success": True},
    ])
    result = import_sample(client, root)
    assert result["status"] == "failed", "A wrong task must not stand in for the expected cube_stack episode 1"


def test_comparison_endpoint_requires_matching_recorded_protocol(client, native_run):
    left = import_sample(client, native_run("left"))
    root = native_run("right")
    manifest = root / "routing_manifest.json"
    body = json.loads(manifest.read_text())
    body["task_variant_version"] = 999
    manifest.write_text(json.dumps(body))
    right = import_sample(client, root)
    result = client.post("/api/comparisons", json={"baseline_id": left["id"], "candidate_id": right["id"]})
    assert result.status_code == 200
    assert result.json()["decision"] == "blocked"
    assert "versions" in result.json()["reasons"][0]


def test_artifacts_exclude_source_registry_and_outside_symlinks(client, native_run, project):
    root = native_run()
    run = import_sample(client, root)
    (root / "model-registry.yaml").write_text("not-public")
    (root / "sdk").mkdir()
    (root / "sdk/worker.log").write_text("source must stay private")
    outside = project / "outside.png"
    outside.write_text("must not be served")
    try:
        (root / "images").mkdir()
        (root / "images/escape.png").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink support is needed for this filesystem boundary test")
    artifacts = client.get(f"/api/experiments/{run['id']}/artifacts").json()
    paths = {a["path"] for a in artifacts}
    assert "routing_manifest.json" in paths
    assert any(path.endswith("images/scene.png") for path in paths)
    assert "model-registry.yaml" not in paths
    assert "sdk/worker.log" not in paths
    assert "images/escape.png" not in paths
    for path in ("../outside.png", str(outside), "images/escape.png", "model-registry.yaml"):
        response = client.get(f"/api/experiments/{run['id']}/artifact", params={"path": path})
        assert response.status_code in {404, 422}, (path, response.text)
        assert "must not be served" not in response.text


def test_image_serving_and_bounded_trace_pagination(client, native_run):
    root = native_run()
    run = import_sample(client, root)
    image_path = run["report"]["episodes"][0]["images"][0]
    response = client.get(f"/api/experiments/{run['id']}/artifact", params={"path": image_path})
    assert response.status_code == 200
    assert response.content == b"test-image"
    trace_path = run["report"]["episodes"][0]["trace_path"]
    url = f"/api/experiments/{run['id']}/trace"
    first = client.get(url, params={"path": trace_path, "limit": 2}).json()
    second = client.get(url, params={"path": trace_path, "limit": 2, "offset": first["next_offset"]}).json()
    assert [e["kind"] for e in first["events"]] == ["agent.run.begin", "agent.routing.decision"]
    assert [e["kind"] for e in second["events"]] == ["agent.llm.usage", "agent.run.end"]
    assert second["next_offset"] == 4
    assert client.get(url, params={"path": "../outside.jsonl"}).status_code == 422
    assert client.get(url, params={"path": trace_path, "limit": 201}).status_code == 422


def test_trace_does_not_skip_partially_written_tail(client, native_run):
    root = native_run(final_newline=False)
    run = import_sample(client, root)
    trace_path = run["report"]["episodes"][0]["trace_path"]
    url = f"/api/experiments/{run['id']}/trace"
    first = client.get(url, params={"path": trace_path}).json()
    assert len(first["events"]) == 3
    with (root / trace_path).open("a") as stream:
        stream.write("\n")
    second = client.get(url, params={"path": trace_path, "offset": first["next_offset"]}).json()
    assert [e["kind"] for e in second["events"]] == ["agent.run.end"]


def test_individual_downloads_do_not_scan_the_entire_experiment(client, native_run, monkeypatch):
    from amp_workbench import api
    root = native_run()
    run = import_sample(client, root)

    def forbid_scan(*_):
        raise AssertionError("a single image or trace must not enumerate all run artifacts")

    monkeypatch.setattr(api, "list_artifacts", forbid_scan)
    episode = run["report"]["episodes"][0]
    assert client.get(f"/api/experiments/{run['id']}/artifact", params={"path": episode["images"][0]}).status_code == 200
    assert client.get(f"/api/experiments/{run['id']}/trace", params={"path": episode["trace_path"]}).status_code == 200


def test_discovery_finds_nested_native_roots_without_walking_sdk_or_external_links(client, native_run, project, monkeypatch):
    from amp_workbench import reports
    left = native_run("benchmark/development/cheap")
    native_run("benchmark/heldout/strong")
    native_run("sdk/copied-fake-run")
    native_run("benchmark/development/cheap/sdk/copied-fake-run")
    external = project / "outside-run"
    (external / "arm/agentic/units").mkdir(parents=True)
    (external / "routing_manifest.json").write_text("{}")
    (external / "arm/agentic/units/record.json").write_text("{}")
    try:
        (project / "runs/external-alias").symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink support needed to check external-directory discovery")
    original_walk = reports.os.walk
    visited = []

    def tracked_walk(*args, **kwargs):
        for directory, children, files in original_walk(*args, **kwargs):
            visited.append(Path(directory))
            yield directory, children, files

    monkeypatch.setattr(reports.os, "walk", tracked_walk)
    response = client.get("/api/imports")
    assert response.status_code == 200
    assert response.json() == [
        {"relative_path": "benchmark/development/cheap", "episodes": 1},
        {"relative_path": "benchmark/heldout/strong", "episodes": 1},
    ]
    assert visited
    assert all("sdk" not in path.relative_to(project / "runs").parts for path in visited)
    assert all("external-alias" not in path.relative_to(project / "runs").parts for path in visited)
    assert all(path != left / "amp1_assistive__test" for path in visited), "A discovered native root should prune its episode tree"


def test_artifact_walk_prunes_copied_source_before_traversing_it(native_run, monkeypatch):
    from amp_workbench import reports
    root = native_run()
    for ignored in ("sdk", "kernel", "kernel_cwd", "private"):
        nested = root / ignored / "deep/images"
        nested.mkdir(parents=True)
        (nested / "should-not-be-served.png").write_bytes(b"ignored")
    original_walk = reports.os.walk
    visited = []

    def tracked_walk(*args, **kwargs):
        for directory, children, files in original_walk(*args, **kwargs):
            visited.append(Path(directory).relative_to(root))
            yield directory, children, files

    monkeypatch.setattr(reports.os, "walk", tracked_walk)
    result = reports.list_artifacts(root)
    assert any(item["path"].endswith("images/scene.png") for item in result)
    assert all(not ({"sdk", "kernel", "kernel_cwd", "private"} & set(path.parts)) for path in visited)
