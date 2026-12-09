"""Native CaP-X tasks/graders, with robosuite explicitly seeded for paired trials."""
import numpy as np
from dataclasses import replace
from amp.benchmarks import capgym
from amp.robots.capgym.official_robosuite import RobosuiteAdapter
from amp.routing.manipulation_tasks import RESET_PROTOCOL
from amp.routing.cube_variants import INSTRUCTIONS, SequenceGrade, VARIANT_VERSION


class PairedRobosuiteAdapter(RobosuiteAdapter):
    def __init__(self, *, task_set):
        tasks = dict(capgym.robosuite_tasks())
        base = tasks["cube_stack"]
        for name, instruction in INSTRUCTIONS.items():
            tasks[name] = replace(base, name=name, instruction=instruction,
                                  instruction_source=f"project:cube_variants_v{VARIANT_VERSION}",
                                  env_class=("amp.routing.distractor_env.DistractorCubeEnv"
                                             if name == "cube_select_stack" else base.env_class))
        self.sequence_grade = None
        self.last_native_success = None
        super().__init__(task_set=task_set, tasks=tasks)

    def reset(self, episode):
        trial = self._trial(episode)
        self.env.robosuite_env.seed = trial
        self.env.robosuite_env.rng.bit_generator.state = np.random.default_rng(trial).bit_generator.state
        super().reset(episode)
        self.sequence_grade = SequenceGrade(self.task, self.positions()) if self.task in INSTRUCTIONS else None
        self.last_native_success = None

    def positions(self):
        rs = self.env.robosuite_env
        sim = rs.sim
        root = sim.model.body_name2id("robot0_base")
        rotation = np.asarray(sim.data.xmat[root]).reshape(3, 3)
        origin = np.asarray(sim.data.xpos[root])
        objects = {"red": rs.cubeA, "green": rs.cubeB}
        if hasattr(rs, "distractor"):
            objects["blue"] = rs.distractor
        return {key: (rotation.T @ (sim.data.body_xpos[sim.model.body_name2id(obj.root_body)] - origin)).tolist()
                for key, obj in objects.items()}

    def apply(self, action):
        super().apply(action)
        if self.sequence_grade is not None:
            robot = self.env.robosuite_env.robots[0]
            finger = robot._ref_gripper_joint_pos_indexes["right"][0]
            closed = float(np.clip(1.0 - self.env.robosuite_env.sim.data.qpos[finger]
                                   / self.env.gripper_metric_length, 0.0, 1.0))
            self.sequence_grade.update(self.positions(), closed)

    def success(self):
        native, _ = super().success()
        self.last_native_success = bool(native)
        ok = self.sequence_grade.success(native) if self.sequence_grade is not None else native
        return bool(ok), float(ok)

    def state_record(self):
        return {"task": self.task, "task_variant_version": VARIANT_VERSION,
                "native_task_success_at_last_grade": self.last_native_success,
                "sequence_grading": self.sequence_grade.metrics() if self.sequence_grade is not None else None}

    def provenance(self):
        return {**super().provenance(), "benchmark": "routing_manipulation",
                "official_benchmark": False, "reset_protocol": RESET_PROTOCOL,
                "grader": "native_stacking_plus_declared_project_constraints",
                "task_variant_version": VARIANT_VERSION}


def make_adapter(*, task_set, cameras, seed):
    return PairedRobosuiteAdapter(task_set=task_set)
