"""Balanced task diversity, with complete task families reserved for final testing."""
import json
import os
import subprocess
import sys
from pathlib import Path

from amp.routing.cube_variants import VARIANT_VERSION
from amp.routing.stage_benchmark import ARMS, compare, protocol as base_protocol

SPLITS = {
    "development": {"tasks": ["cube_stack", "cube_relocate_stack"], "episode_start": 3, "episodes": 1},
    "heldout_states": {"tasks": ["cube_stack", "cube_relocate_stack"], "episode_start": 4, "episodes": 2},
    "heldout_tasks": {"tasks": ["cube_restack", "cube_select_stack"], "episode_start": 3, "episodes": 3},
}


def protocol(config_path, timeout_s):
    plan = base_protocol(config_path, timeout_s)
    plan.pop("task", None)
    plan.update(version=2, task_variant_version=VARIANT_VERSION, splits=SPLITS,
                split_encoding="explicit task families and zero-based episode ranges",
                tasks=["cube_stack", "cube_restack", "cube_relocate_stack", "cube_select_stack"],
                primary_split="heldout_tasks", primary_metric="full_task_success_by_task_family",
                planned_episodes=sum(len(s["tasks"])*s["episodes"]*len(ARMS) for s in SPLITS.values()),
                scope="task-diverse pilot; descriptive transfer results, not a reliability guarantee",
                graders={"cube_stack": "original_capx_task_completed",
                         "cube_restack": "original_capx_task_completed",
                         "cube_relocate_stack": "native_stack_and_released_waypoint_and_fixed_green",
                         "cube_select_stack": "native_stack_and_blue_max_displacement_le_0.03m"})
    return plan


def run(config_path, output, *, timeout_s=300, dry_run=False):
    from amp.routing.__main__ import write_manifest
    output = Path(output).resolve()
    plan = protocol(config_path, timeout_s)
    if dry_run:
        return plan
    write_manifest(output, plan)
    snapshot = output / "routing-config.json"
    if snapshot.exists() and json.loads(snapshot.read_text()) != plan["config"]:
        raise ValueError("routing snapshot changed; use a new output directory")
    snapshot.write_text(json.dumps(plan["config"], indent=2))
    contents = Path(os.environ.get("AMP_MODELS_FILE", "configs/tamu-models.yaml")).read_bytes()
    registry = output / "model-config.yaml"
    if registry.exists() and registry.read_bytes() != contents:
        raise ValueError("model registry changed; use a new output directory")
    registry.write_bytes(contents)
    env = dict(os.environ, AMP_MODELS_FILE=str(registry))
    for split, spec in plan["splits"].items():
        arms = tuple(reversed(ARMS)) if split == "heldout_states" else ARMS
        for arm in arms:
            destination = output / split / arm
            print(f'[variant benchmark] {split}: {arm}; tasks={spec["tasks"]}; '
                  f'episodes={spec["episode_start"]}..{spec["episode_start"]+spec["episodes"]-1}', flush=True)
            command = [sys.executable, "-m", "amp.routing", "--config", str(snapshot),
                       "manipulation", "--policy", arm, "--episodes", str(spec["episodes"]),
                       "--episode-start", str(spec["episode_start"]), "--timeout-s", str(timeout_s),
                       "--output", str(destination)]
            for task in spec["tasks"]:
                command.extend(["--task", task])
            result = subprocess.run(command, env=env, check=False)
            if result.returncode:
                print(f'[variant benchmark] launcher exit={result.returncode}; records retained at {destination}', flush=True)
                if result.returncode in (130, -2, -15):
                    return result.returncode
            compare(output)
    report = compare(output)
    print(json.dumps({"result": "completed", "planned_episodes": plan["planned_episodes"],
                      "split_complete": {k: v["complete"] for k, v in report["splits"].items()},
                      "comparison": str(output / "comparison.json")}), flush=True)
    return 0
