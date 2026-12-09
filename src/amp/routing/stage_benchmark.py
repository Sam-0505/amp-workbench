"""A frozen small stage-routing experiment; native records remain the source of truth."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from amp.routing.config import RoutingConfig
from amp.routing.report import summarize

ARMS = ("strong", "cheap", "staged")
SPLITS = {"development": (0, 1), "heldout": (1, 2)}


def protocol(config_path, timeout_s):
    if timeout_s < 1:
        raise ValueError("timeout must be positive")
    config = RoutingConfig.read(config_path)
    root = Path(__file__).resolve().parents[3]
    digest = hashlib.sha256()
    for directory in (root / "src/amp/agents", root / "src/amp/routing", root / "src/amp/harnesses"):
        for path in sorted(directory.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update(str(path.relative_to(root)).encode())
                digest.update(path.read_bytes())
    model_file = Path(os.environ.get("AMP_MODELS_FILE", root / "configs/tamu-models.yaml"))
    return {"version": 1, "benchmark": "routing_manipulation", "official_benchmark": False,
            "task": "cube_stack", "harness": "amp1_assistive", "timeout_s": timeout_s,
            "config": config.to_dict(), "config_sha256": config.sha256,
            "execution_source_sha256": digest.hexdigest(),
            "model_registry_sha256": hashlib.sha256(model_file.read_bytes()).hexdigest(),
            "arms": list(ARMS), "splits": {k: list(v) for k, v in SPLITS.items()},
            "split_encoding": "[zero_based_episode_start, episode_count]",
            "primary_split": "heldout", "policy_tuning_after_start": False,
            "primary_metric": "original_simulator_full_task_success",
            "secondary_metrics": ["agent_wall_seconds_all_attempts", "model_requests_by_identity"],
            "cost_comparison": "unavailable_without_TAMU_pricing",
            "scope": "small feasibility pilot; not a reliability or general-robotics claim"}


def run(config_path, output, *, timeout_s=300, dry_run=False):
    from amp.routing.__main__ import write_manifest
    output = Path(output).resolve()
    plan = protocol(config_path, timeout_s)
    if dry_run:
        return plan
    write_manifest(output, plan)
    snapshot = output / "routing-config.json"
    if not snapshot.exists():
        snapshot.write_text(json.dumps(plan["config"], indent=2))
    elif json.loads(snapshot.read_text()) != plan["config"]:
        raise ValueError("benchmark snapshot changed; use a new output directory")
    model_file = Path(os.environ.get("AMP_MODELS_FILE", "configs/tamu-models.yaml"))
    model_snapshot = output / "model-config.yaml"
    contents = model_file.read_bytes()
    if model_snapshot.exists() and model_snapshot.read_bytes() != contents:
        raise ValueError("model registry snapshot changed; use a new output directory")
    model_snapshot.write_bytes(contents)
    env = dict(os.environ, AMP_MODELS_FILE=str(model_snapshot))
    for split, (start, count) in SPLITS.items():
        # Reverse the arm order in the primary split; record the exact schedule.
        arms = ARMS if split == "development" else tuple(reversed(ARMS))
        for arm in arms:
            destination = output / split / arm
            print(f"[stage benchmark] {split}: {arm}, episodes {start}..{start + count - 1}", flush=True)
            command = [sys.executable, "-m", "amp.routing", "--config", str(snapshot),
                       "manipulation", "--policy", arm, "--task", "cube_stack",
                       "--episodes", str(count), "--episode-start", str(start),
                       "--timeout-s", str(timeout_s), "--output", str(destination)]
            result = subprocess.run(command, check=False, env=env)
            # Preserve records and expose interruption rather than silently rerunning failures.
            if result.returncode:
                print(f"[stage benchmark] child launcher exit={result.returncode}; see {destination}", flush=True)
                if result.returncode in (130, -2, -15):
                    return result.returncode
    report = compare(output)
    print(json.dumps(report, indent=2))
    return 0


def compare(output):
    output = Path(output)
    plan = json.loads((output / "routing_manifest.json").read_text())
    splits = {}
    for split, split_spec in plan["splits"].items():
        if isinstance(split_spec, dict):
            start, count = split_spec["episode_start"], split_spec["episodes"]
            tasks = split_spec["tasks"]
        else:
            start, count = split_spec
            tasks = plan.get("tasks", [plan.get("task", "cube_stack")])
        arms = {}
        for arm in plan["arms"]:
            root = output / split / arm
            records = list(root.glob("*/agentic/units/*.json"))
            if not records:
                continue
            rows = []
            for path in records:
                unit = json.loads(path.read_text())
                episode = root / unit["arm_id"] / "agentic/episodes" / f'{unit["task"]}__{unit["episode_id"]}'
                robot_path = episode / "robot_result.json"
                robot = json.loads(robot_path.read_text()) if robot_path.exists() else {}
                decisions = []
                model_calls = {}
                trace = episode / "trace/agent.jsonl"
                for line in trace.read_text().splitlines() if trace.exists() else []:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    data = event.get("data") or {}
                    if event.get("kind") == "agent.routing.decision":
                        model = data.get("model", "unknown")
                        model_calls[model] = model_calls.get(model, 0) + 1
                        if data.get("phase") == "work":
                            decisions.append({k: data.get(k) for k in ("turn", "tier", "reason", "model")})
                tiers = [d["tier"] for d in decisions]
                changes = [tiers[i] for i in range(len(tiers)) if i == 0 or tiers[i] != tiers[i-1]]
                rows.append({"task": unit["task"], "episode": unit["episode"],
                             "success": unit.get("success"), "status": unit.get("status"),
                             "end_reason": unit.get("end_reason"), "agent_wall_s": unit.get("wall_s"),
                             "initial_fingerprint": (robot.get("capx") or {}).get("fingerprint"),
                             "model_calls": model_calls, "work_decisions": decisions,
                             "work_switches": max(0, len(changes) - 1),
                             "bidirectional_work_switching": any(changes[i:i+3] == ["strong", "cheap", "strong"]
                                                                  for i in range(max(0, len(changes)-2)))})
            task_results = {}
            for task in tasks:
                selected = [r for r in rows if r["task"] == task]
                walls = [r["agent_wall_s"] for r in selected if isinstance(r["agent_wall_s"], (float, int))]
                task_results[task] = {"episodes": len(selected),
                                      "succeeded": sum(r["success"] is True for r in selected),
                                      "success_fields_missing": sum(r["success"] is None for r in selected),
                                      "mean_agent_wall_s": sum(walls)/len(walls) if walls else None}
            arms[arm] = {"summary": summarize(root), "per_task": task_results,
                         "episodes": sorted(rows, key=lambda r: (r["task"], r["episode"]))}
        expected = {(task, index) for task in tasks for index in range(start, start + count)}
        complete = (set(arms) == set(plan["arms"]) and all(
            len(arms[a]["episodes"]) == len(expected) and
            {(r["task"], r["episode"]) for r in arms[a]["episodes"]} == expected for a in arms))
        matched = complete and all(
            len({next(r for r in arms[a]["episodes"] if (r["task"], r["episode"]) == key)["initial_fingerprint"]
                 for a in arms}) == 1 and all(
                     next(r for r in arms[a]["episodes"] if (r["task"], r["episode"]) == key)["initial_fingerprint"]
                     for a in arms) for key in expected)
        splits[split] = {"complete": complete, "initial_states_match": matched, "arms": arms}
    report = {"official_benchmark": False, "primary_split": plan["primary_split"],
              "scope": plan["scope"], "splits": splits}
    (output / "comparison.json").write_text(json.dumps(report, indent=2))
    return report
