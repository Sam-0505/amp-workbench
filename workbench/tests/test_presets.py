from copy import deepcopy
import json

import pytest

from amp_workbench.configurations import execution_digest
from amp_workbench.db import Configuration
from amp_workbench.presets import PRESETS
from amp_workbench.worker import run_command


@pytest.mark.parametrize("preset_id", list(PRESETS))
def test_presets_are_snapshotted_and_reach_the_original_launcher(client, settings, tmp_path, preset_id):
    response = client.post("/api/configurations", json={"name": preset_id, "preset_id": preset_id})
    assert response.status_code == 201
    snapshot = response.json()["snapshot"]
    assert snapshot["harness"] == PRESETS[preset_id]["harness"]
    assert snapshot["architecture"] == PRESETS[preset_id]
    assert snapshot["grader_sha256"]
    output = tmp_path / "output"
    output.mkdir()
    command = run_command(settings, snapshot, {"tasks": ["cube_lifting"], "episodes": 1, "episode_start": 0, "mode": "preflight"}, output)
    assert command[command.index("--harness") + 1] == snapshot["harness"]
    assert "--dry-run" in command


def test_invalid_combinations_are_not_accepted(client):
    assert client.post("/api/configurations", json={"name": "unsupported", "preset_id": "assistive_no_perception"}).status_code == 422
    assert client.post("/api/configurations", json={"name": "arbitrary", "harness": "arbitrary"}).status_code == 422


def test_generated_overlay_cache_does_not_change_execution_fingerprint(project):
    before = execution_digest(project)
    generated = project / "src/amp/harnesses/amp1_basic_noperc"
    generated.mkdir(parents=True)
    (generated / ".generated").write_text("original AMP generated cache")
    (generated / "manifest.json").write_text('{"name":"amp1_basic_noperc"}')
    assert execution_digest(project) == before
    source = project / "src/amp/harnesses/_overlays/no_perception"
    source.mkdir(parents=True)
    (source / "overlay.json").write_text('{"tag":"noperc"}')
    assert execution_digest(project) != before


def test_cross_harness_comparison_allows_intended_change_but_checks_grader(client, store, native_run):
    left = client.post("/api/imports", json={"relative_path": native_run("left").name, "name": "Basic"}).json()
    right = client.post("/api/imports", json={"relative_path": native_run("right").name, "name": "Assistive"}).json()
    with store.session() as session:
        for row, preset in ((left, "basic_full"), (right, "assistive_full")):
            config = session.get(Configuration, row["config_id"])
            config.snapshot = {**config.snapshot, "harness": PRESETS[preset]["harness"], "preset_id": preset,
                               "architecture": PRESETS[preset], "grader_sha256": "same-grading-source"}
    payload = {"baseline_id": left["id"], "candidate_id": right["id"]}
    result = client.post("/api/comparisons", json=payload).json()
    assert result["decision"] == "pass", result
    assert result["baseline"]["architecture"] == "Basic control"
    assert result["candidate"]["architecture"] == "Assistive control"
    assert {change["field"] for change in result["configuration_changes"]} >= {"harness", "preset_id"}
    with store.session() as session:
        config = session.get(Configuration, right["config_id"])
        config.snapshot = {**config.snapshot, "grader_sha256": "different-grader"}
    assert client.post("/api/comparisons", json=payload).json()["decision"] == "blocked"
    with store.session() as session:
        config = session.get(Configuration, right["config_id"])
        config.snapshot = {key: value for key, value in config.snapshot.items() if key != "grader_sha256"}
    result = client.post("/api/comparisons", json=payload).json()
    assert result["decision"] == "blocked"
    assert "fingerprints" in result["reasons"][0]
