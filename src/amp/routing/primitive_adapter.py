"""Reuse AMP's original Panda scene and simulator adapter; replace only the task and grader."""
import numpy as np

from amp.robots.capgym.official_robosuite import RobosuiteAdapter, fingerprint_of
from amp.routing.primitive_tasks import MAX_STEPS, POSITION_TOLERANCE_M, RESET_VERSION, TASK_SET, TASKS, achieved


class PrimitiveAdapter:
    features = ("grade",)

    def __init__(self):
        self.base = RobosuiteAdapter(task_set=TASK_SET)
        self.task = None
        self.steps = 0
        self.target = None
        self.orientation = None
        self.unit = None
        self.initial_fingerprint = None

    def embodiment(self):
        return self.base.embodiment()

    def robot_description(self):
        return self.base.robot_description()

    def tasks(self):
        return [{"name": name, "instruction": instruction,
                 "attributes": ["routing_primitives", "project_specific"],
                 "episode_length_s": MAX_STEPS * self.control_dt()}
                for name, instruction in TASKS.items()]

    def load(self, task):
        if task not in TASKS:
            raise ValueError(f"unknown primitive task {task!r}")
        self.base.load("cube_lifting")
        self.task = task
        self.target = self.orientation = self.unit = self.initial_fingerprint = None

    def reset(self, episode):
        # CaP-X seeds its wrapper generator; robosuite's separate generator also controls
        # arm initialization and object placement. Seed it explicitly for paired trials.
        self.base.env.robosuite_env.seed = episode + 1
        # Placement samplers retain this generator object; reseed its state in place.
        self.base.env.robosuite_env.rng.bit_generator.state = np.random.default_rng(episode + 1).bit_generator.state
        self.base.reset(episode)
        frame = self.base.observe()
        # Start opposite to the requested gripper state so doing nothing cannot pass.
        initial_gripper = 1.0 if self.task == "open_gripper" else 0.0
        for _ in range(20):
            self.base.apply([*frame.q, initial_gripper])
        frame = self.base.observe()
        closed = float(next(iter(frame.grippers.values())))
        if ((self.task == "open_gripper" and closed < 0.8)
                or (self.task != "open_gripper" and closed > 0.2)):
            raise RuntimeError("could not establish the primitive's initial gripper state")
        position, orientation = next(iter(frame.ee.values()))
        self.target = np.array(position, copy=True)
        if self.task == "reach_up":
            self.target[2] += 0.05
        self.orientation = np.array(orientation, copy=True)
        self.steps = 0
        self.initial_fingerprint = fingerprint_of(self.base.env)
        self.unit = {"seed": episode + 1, "trial": episode + 1, "max_steps": MAX_STEPS,
                     "source": "routing_primitives", "instruction_source": "project_specific"}
        if self.success()[0]:
            raise RuntimeError("a primitive must not pass before an agent action")

    def success_checks(self):
        return "step"

    def control_dt(self):
        return self.base.control_dt()

    def horizon(self):
        return max(0, MAX_STEPS - self.steps)

    def observe(self):
        return self.base.observe()

    def apply(self, action):
        self.base.apply(action)
        self.steps += 1

    def grading_metrics(self):
        if self.target is None:
            return None
        frame = self.base.observe()
        position, orientation = next(iter(frame.ee.values()))
        return {"agent_steps": self.steps, "target_position": self.target.tolist(),
                "actual_position": position.tolist(),
                "position_error_m": float(np.linalg.norm(position - self.target)),
                "gripper_closed": float(next(iter(frame.grippers.values()))),
                "orientation_dot": float(abs(np.dot(orientation, self.orientation)))}

    def success(self):
        metrics = self.grading_metrics()
        if metrics is None:
            return False, 0.0
        ok = achieved(self.task, steps=metrics["agent_steps"],
                      distance_m=metrics["position_error_m"],
                      gripper_closed=metrics["gripper_closed"],
                      orientation_dot=metrics["orientation_dot"])
        return bool(ok), float(ok)

    def sim_steps(self):
        return self.steps

    def fingerprint(self):
        return self.initial_fingerprint

    def provenance(self):
        return {**self.base.provenance(), "benchmark": "routing_primitives",
                "official_benchmark": False, "grader_version": 1,
                "reset_version": RESET_VERSION,
                "position_tolerance_m": POSITION_TOLERANCE_M}

    def state_record(self):
        # AMP caches provenance across episodes; its existing state-record hook is dynamic.
        return {"benchmark": "routing_primitives", "official_benchmark": False,
                "grader_version": 1, "reset_version": RESET_VERSION, "task": self.task,
                "grading_metrics": self.grading_metrics()}

    def close(self):
        self.base.close()
        self.task = self.target = self.orientation = self.unit = None


def make_adapter(*, task_set, cameras, seed):
    if task_set != TASK_SET:
        raise ValueError(f"project primitives require {TASK_SET}")
    return PrimitiveAdapter()
