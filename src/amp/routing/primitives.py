"""Project primitive evaluation using AMP's original launcher, slots, agent loop and records."""
import os
from dataclasses import replace
from functools import cached_property
from pathlib import Path

from amp.agents.factory import build_llm
from amp.agents.models import get_model, profile
from amp.contracts.eval import Arm, EvalProtocol
from amp.eval import gpus
from amp.eval.capgym_official import Launcher, check_pythons, egl_map
from amp.eval.robolab_official import stop_on_signals
from amp.eval.study import Study, Unit
from amp.robots.capgym.backend import CapgymBackend
from amp.routing.config import RoutingConfig
from amp.routing.primitive_tasks import RESET_VERSION, TASK_SET, TASKS


class PrimitiveStudy(Study):
    @cached_property
    def units(self):
        return tuple(Unit(task, episode, TASK_SET, 0.0)
                     for task in self.tasks for episode in range(self.episodes))


class PrimitiveBackend(CapgymBackend):
    def command(self, slot, server_url):
        command = super().command(slot, server_url)
        command[command.index("--adapter") + 1] = "primitives"
        return command


def run(config_path, *, policy, tasks, episodes, timeout_s, output, dry_run=False):
    from amp.routing.__main__ import write_manifest
    config = replace(RoutingConfig.read(config_path), policy=policy)
    tasks = tuple(tasks or TASKS)
    if set(tasks) - set(TASKS) or len(set(tasks)) != len(tasks):
        raise ValueError(f"choose unique primitive tasks from {list(TASKS)}")
    if not 1 <= episodes <= 100 or timeout_s < 1:
        raise ValueError("episodes must be 1..100 and timeout must be positive")
    manifest = {"benchmark": "routing_primitives", "official_benchmark": False,
                "harness": "amp1_assistive", "tasks": tasks, "episodes": episodes,
                "timeout_s": timeout_s, "routing": config.to_dict(),
                "routing_sha256": config.sha256, "grader_version": 1, "reset_version": RESET_VERSION}
    if dry_run:
        return manifest
    os.environ["AMP_ROUTING_CONFIG"] = str(Path(config_path).resolve())
    os.environ["AMP_ROUTING_POLICY"] = policy
    agent = profile(get_model(config.cheap_model), config.cheap_reasoning,
                    max_cost_usd=config.episode_max_cost_usd, wall_s=float(timeout_s))
    build_llm(agent)  # Validate using AMP's resolver; no inference is performed here.
    simulator = os.environ.get("AMP_CAPX_ROBOSUITE_PYTHON")
    backend = PrimitiveBackend(python={"robosuite": simulator}, task_set=TASK_SET)
    problems = check_pythons(backend, [TASK_SET])
    if problems:
        raise ValueError("; ".join(problems))
    chosen, _ = gpus.select("0", gpus.query())
    mapping, _ = egl_map(chosen, simulator)
    study = PrimitiveStudy(arms=(Arm("amp1_assistive", agent),), tasks=tasks, episodes=episodes,
                           protocol=EvalProtocol(episode_timeout_s=float(timeout_s), sandbox="bwrap"),
                           job_id=Path(output).resolve().name,
                           note="Project-specific primitive tasks; not official CaP-Gym benchmark results")
    # Store lists rather than tuples so a subsequent manifest read compares identically.
    manifest["tasks"] = list(tasks)
    write_manifest(output, manifest)
    launcher = Launcher(study=study, backend=backend, output=Path(output), gpu_list=chosen,
                        slots_per_gpu=1, egl_map=mapping, retries=0)
    launcher.prog = "amp routing primitives"
    stop_on_signals()
    try:
        return launcher.run()
    except KeyboardInterrupt:
        return 130
