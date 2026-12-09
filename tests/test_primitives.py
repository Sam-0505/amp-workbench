import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from amp.agents.loop import Agent
from amp.contracts.trace import MemoryTracer
from amp.contracts.eval import Arm
from amp.agents.models import profile
from amp.routing.errors import ModelCallLimit
from amp.routing.primitive_tasks import achieved
from amp.routing.primitives import PrimitiveStudy, run as primitive_run
from amp.routing.report import summarize
from test_routing import Client


class PrimitiveTests(unittest.TestCase):
    def test_manifest_versions_the_reset_without_running_models(self):
        config = Path(__file__).resolve().parents[1] / "configs/routing.yaml"
        plan = primitive_run(config, policy="cheap", tasks=["reach_up"], episodes=1,
                             timeout_s=60, output="unused-dry-run", dry_run=True)
        self.assertEqual(plan["reset_version"], 2)
        self.assertFalse(plan["official_benchmark"])

    def test_project_study_keeps_primitive_names_and_marks_nonofficial(self):
        study = PrimitiveStudy(arms=(Arm("amp1_assistive", profile("haiku-5.5")),),
                               tasks=("reach_up",), episodes=1)
        self.assertEqual(study.units[0].task, "reach_up")
        self.assertEqual(study.units[0].task_set, "capgym_robosuite_cube")
        self.assertIsNone(study.eval_name)
        self.assertFalse(study.protocol.official)

    def test_task_success_requires_motion_and_correct_state(self):
        self.assertFalse(achieved("open_gripper", steps=0, distance_m=0, gripper_closed=0))
        self.assertFalse(achieved("open_gripper", steps=5, distance_m=0, gripper_closed=1))
        self.assertTrue(achieved("open_gripper", steps=5, distance_m=0, gripper_closed=0.1))
        self.assertTrue(achieved("close_gripper", steps=5, distance_m=0, gripper_closed=0.9))
        self.assertFalse(achieved("reach_up", steps=5, distance_m=0.05, gripper_closed=0))
        self.assertTrue(achieved("reach_up", steps=5, distance_m=0.01, gripper_closed=0))
        self.assertFalse(achieved("reach_up", steps=5, distance_m=float("nan"), gripper_closed=0))

    def test_budget_stop_finishes_once_and_is_not_an_api_error(self):
        class BudgetAgent(Agent):
            def start_kernel(self):
                pass

            def observe(self):
                self.last_obs = {"step": 0, "max_steps": 100, "steps_left": 100,
                                 "instruction": "test", "cameras": {}}
                return self.last_obs

            def storyboard(self, _):
                pass

            def build_system(self):
                super().build_system()
                self.phase = self.test_phase

            def call_model_fitting(self):
                raise ModelCallLimit("model-call limit (1 calls)")

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "episode.json").write_text(json.dumps({"episode_id": "budget-test"}))
            for phase in ("work", "report"):
                with self.subTest(phase=phase):
                    finished = []
                    episode = SimpleNamespace(finish=lambda: finished.append(True),
                                              status=lambda: {"state": "over", "end": "ended"})
                    trace = MemoryTracer("agent")
                    agent = BudgetAgent(root, llm=Client("test"), kernel_factory=lambda: None,
                                        episode=episode, system_text="test", tracer=trace)
                    agent.test_phase = phase
                    agent.run()
                    self.assertEqual(agent.end_reason, "model_call_limit")
                    self.assertEqual(len(finished), 1 if phase == "work" else 0)
                    self.assertTrue(any(e.kind == "agent.budget.exhausted" for e in trace.events))
                    self.assertFalse(any(e.kind == "agent.llm.error" for e in trace.events))

    def test_legacy_budget_diagnostic_is_separate_from_real_api_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            units = root / "arm/agentic/units"
            units.mkdir(parents=True)
            (units / "task__0000.json").write_text(json.dumps({"success": False}))
            trace = root / "arm/agentic/episodes/episode/trace"
            trace.mkdir(parents=True)
            events = [{"kind": "agent.llm.error", "data": {"error": "model-call limit (8 calls)"}},
                      {"kind": "agent.run.end", "data": {"end_reason": "api_error"}}]
            path = trace / "agent.jsonl"
            path.write_text("\n".join(json.dumps(e) for e in events))
            report = summarize(root)
            self.assertEqual(report["termination_reasons"], {"model_call_limit": 1})
            self.assertEqual(report["api_error_events"], 0)
            second_attempt = [{"kind": "agent.llm.error", "data": {"error": "HTTP 401"}},
                              {"kind": "agent.run.end", "data": {"end_reason": "api_error"}}]
            path.write_text("\n".join(json.dumps(e) for e in events + second_attempt))
            report = summarize(root)
            self.assertEqual(report["termination_reasons"], {"model_call_limit": 1, "api_error": 1})
            self.assertEqual(report["api_error_events"], 1)
            events[0]["data"]["error"] = "HTTP 401"
            path.write_text("\n".join(json.dumps(e) for e in events))
            report = summarize(root)
            self.assertEqual(report["termination_reasons"], {"api_error": 1})
            self.assertEqual(report["api_error_events"], 1)


if __name__ == "__main__":
    unittest.main()
