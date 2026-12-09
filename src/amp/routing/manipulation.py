"""Launch native manipulation tasks with paired resets through AMP's original runner."""
import os
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path

from amp.agents.factory import build_llm
from amp.agents.models import get_model, profile
from amp.contracts.eval import Arm, EvalProtocol
from amp.eval import gpus
from amp.eval.capgym_official import Launcher, check_pythons, egl_map
from amp.eval.capgym_slot import CapgymSlot
from amp.eval.robolab_official import stop_on_signals
from amp.eval.study import Study, Unit
from amp.robots.capgym.backend import CapgymBackend
from amp.routing.config import RoutingConfig
from amp.routing.manipulation_tasks import TASK_SET, TASKS, RESET_PROTOCOL, HARNESSES
from amp.routing.cube_variants import INSTRUCTIONS, VARIANT_VERSION
from amp.routing import telemetry


@dataclass(frozen=True)
class ManipulationStudy(Study):
    episode_start: int = 0

    @cached_property
    def units(self):
        return tuple(Unit(task, episode, TASK_SET, 0.0) for task in self.tasks
                     for episode in range(self.episode_start, self.episode_start + self.episodes))


class ManipulationBackend(CapgymBackend):
    def command(self, slot, server_url):
        command = super().command(slot, server_url)
        command[command.index("--adapter") + 1] = "routing-manipulation"
        return command


class ObservedSlot(CapgymSlot):
    def prepare(self, code_ref, harness):
        with telemetry.span("amp.simulator.prepare", **{"amp.harness": harness, "amp.task_set": self.task_set}):
            return super().prepare(code_ref, harness)


def run(config_path, *, policy, tasks, episodes, episode_start, timeout_s, output, dry_run=False,
        harness="amp1_assistive"):
    try:
        with telemetry.span("amp.manipulation", **{"amp.harness": harness, "amp.mode": "preflight" if dry_run else "evaluation"}), telemetry.child_environment():
            return _run(config_path, policy=policy, tasks=tasks, episodes=episodes,
                        episode_start=episode_start, timeout_s=timeout_s, output=output,
                        dry_run=dry_run, harness=harness)
    finally:
        telemetry.shutdown()


def _run(config_path, *, policy, tasks, episodes, episode_start, timeout_s, output, dry_run=False,
         harness="amp1_assistive"):
    from amp.routing.__main__ import write_manifest
    config = replace(RoutingConfig.read(config_path), policy=policy)
    if harness not in HARNESSES:
        raise ValueError(f"choose a supported manipulation harness from {HARNESSES}")
    from amp.harnesses import registry
    spec = registry.load(harness)
    tasks = tuple(tasks or ("cube_stack",))
    if not tasks or len(set(tasks)) != len(tasks) or set(tasks) - set(TASKS):
        raise ValueError(f"choose unique manipulation tasks from {TASKS}")
    if not 0 <= episode_start < 100 or not 1 <= episodes <= 100 - episode_start or timeout_s < 1:
        raise ValueError("episode indices must be 0..99 and timeout must be positive")
    manifest = {"benchmark": "routing_manipulation", "official_benchmark": False,
                "harness": harness, "harness_version": spec.version, "tasks": list(tasks), "episodes": episodes,
                "episode_start": episode_start, "timeout_s": timeout_s,
                "routing": config.to_dict(), "routing_sha256": config.sha256,
                "reset_protocol": RESET_PROTOCOL,
                "grader": ("native_stacking_plus_declared_project_constraints"
                           if set(tasks) & set(INSTRUCTIONS) else "original_capx_task_completed"),
                "task_variant_version": VARIANT_VERSION,
                "grader_by_task": {task: "native_plus_sequence_constraints" if task in INSTRUCTIONS
                                   else "original_capx_task_completed" for task in tasks}}
    if dry_run:
        return manifest
    os.environ["AMP_ROUTING_CONFIG"] = str(Path(config_path).resolve())
    os.environ["AMP_ROUTING_POLICY"] = policy
    agent = profile(get_model(config.cheap_model), config.cheap_reasoning,
                    max_cost_usd=config.episode_max_cost_usd, wall_s=float(timeout_s))
    build_llm(agent)
    backend = ManipulationBackend(python={"robosuite": os.environ.get("AMP_CAPX_ROBOSUITE_PYTHON")},
                                  task_set=TASK_SET)
    problems = check_pythons(backend, [TASK_SET])
    if problems:
        raise ValueError("; ".join(problems))
    chosen, _ = gpus.select("0", gpus.query())
    mapping, _ = egl_map(chosen, backend.python_for(TASK_SET))
    study = ManipulationStudy(arms=(Arm(harness, agent),), tasks=tasks,
                              episodes=episodes, episode_start=episode_start,
                              protocol=EvalProtocol(episode_timeout_s=float(timeout_s), sandbox="bwrap"),
                              job_id=Path(output).resolve().name,
                              note="Routing experiment with native tasks/graders and paired resets")
    write_manifest(output, manifest)
    launcher = Launcher(study=study, backend=backend, output=Path(output), gpu_list=chosen,
                        slots_per_gpu=1, egl_map=mapping, retries=0, slot_factory=ObservedSlot)
    launcher.prog = "amp routing manipulation"
    stop_on_signals()
    try:
        return launcher.run()
    except KeyboardInterrupt:
        return 130
