import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from amp.agents.models import profile
from amp.contracts.eval import Arm
from amp.routing.client import RoutedClient
from amp.routing.config import RoutingConfig
from amp.routing.manipulation import ManipulationStudy, run
from amp.routing.staged import StagedPolicy, read_public_events
from amp.routing.stage_benchmark import compare
from test_routing import Client, result


def event(seq, kind="plan", **data):
    return {"seq": seq, "proc": "kernel-1", "kind": kind,
            "data": {"ok": True, "plan_id": 7, **data}}


class StageTests(unittest.TestCase):
    def test_stage_switches_in_both_directions_without_errors(self):
        policy = StagedPolicy(replace(RoutingConfig(), policy="staged"))
        self.assertEqual(policy.choose([]).tier, "strong")
        events = [event(1)]
        self.assertEqual(policy.choose([result(False)], events=events).tier, "cheap")
        self.assertEqual(policy.choose([result(False)], events=events).tier, "strong")
        events.append(event(2, "verify"))
        self.assertEqual(policy.choose([result(False)], events=events).tier, "cheap")
        events.append(event(3, "plan", ok=False))
        self.assertEqual(policy.choose([result(False)], events=events).tier, "strong")

    def test_execution_error_invalidates_earlier_plan(self):
        policy = StagedPolicy(replace(RoutingConfig(), policy="staged"))
        events = [event(1)]
        self.assertEqual(policy.choose([result(True)], events=events).tier, "strong")
        self.assertEqual(policy.choose([result(False)], events=events).tier, "strong")
        self.assertEqual(policy.choose([result(False)], events=[event(2)]).tier, "cheap")

    def test_runtime_handoff_preserves_history_and_returns_to_planner(self):
        routine, planner = Client("routine"), Client("planner")
        router = RoutedClient(routine, planner, replace(RoutingConfig(), policy="staged"))
        events = []
        router.observer = SimpleNamespace(routing_events=lambda: events)
        history = [result(False)]
        for expected in ("strong", "cheap", "strong"):
            if expected == "cheap":
                events.append(event(1))
            router.create(system=[], messages=history, tools=[])
            self.assertEqual(router.last_route["tier"], expected)
            self.assertIs(router.active.calls[-1]["messages"], history)

    def test_reader_uses_only_public_top_level_sdk_events_and_refuses_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "kernel_cwd"
            folder.mkdir()
            trace = folder / "trace.jsonl"
            observations = [
                {"kind": "grader.success", "data": {"success": True}},
                {"kind": "harness.amp1_assistive.plan", "seq": 3, "proc": "kernel-1",
                 "data": {"depth": 0, "call": "plan_pick", "ok": True, "plan_id": 7,
                          "private_ignored_field": "not forwarded"}},
                {"kind": "harness.amp1_assistive.execute", "data": {"depth": 1}},
                ["malformed"], {"kind": None},
            ]
            trace.write_text("\n".join(json.dumps(e) for e in observations) + '\n{"partial":')
            parsed = read_public_events(root)
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0]["data"], {"call": "plan_pick", "ok": True, "plan_id": 7})
            trace.unlink()
            target = root / "secret.txt"
            target.write_text("never read")
            os.symlink(target, trace)
            self.assertEqual(read_public_events(root), [])

    def test_native_task_protocol_has_explicit_held_out_episode_indices(self):
        study = ManipulationStudy(arms=(Arm("amp1_assistive", profile("haiku-5.5")),),
                                  tasks=("cube_stack",), episodes=2, episode_start=1)
        self.assertEqual([u.episode for u in study.units], [1, 2])
        config = Path(__file__).resolve().parents[1] / "configs/routing-stages.yaml"
        plan = run(config, policy="staged", tasks=["cube_stack"], episodes=2,
                   episode_start=1, timeout_s=300, output="unused", dry_run=True)
        self.assertEqual(plan["grader"], "original_capx_task_completed")
        self.assertFalse(plan["official_benchmark"])
        self.assertEqual(plan["episode_start"], 1)

    def test_comparison_requires_matching_states_and_ignores_report_switches(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan = {"splits": {"heldout": [1, 1]}, "arms": ["strong", "cheap", "staged"],
                    "primary_split": "heldout", "scope": "test fixture"}
            (root / "routing_manifest.json").write_text(json.dumps(plan))
            for arm in plan["arms"]:
                folder = root / "heldout" / arm / "testarm/agentic"
                units = folder / "units"
                units.mkdir(parents=True)
                unit = {"arm_id": "testarm", "task": "cube_stack", "episode": 1,
                        "episode_id": "fixture", "success": arm != "cheap", "wall_s": 12}
                (units / "unit.json").write_text(json.dumps(unit))
                episode = folder / "episodes/cube_stack__fixture"
                (episode / "trace").mkdir(parents=True)
                (episode / "robot_result.json").write_text(json.dumps({"capx": {"fingerprint": "same"}}))
                events = [{"kind": "agent.routing.decision", "data": {"phase": phase, "tier": tier}}
                          for phase, tier in (("work", "strong"), ("work", "cheap"),
                                              ("work", "strong"), ("report", "cheap"))]
                (episode / "trace/agent.jsonl").write_text("\n".join(json.dumps(e) for e in events))
            report = compare(root)["splits"]["heldout"]
            self.assertTrue(report["initial_states_match"])
            row = report["arms"]["staged"]["episodes"][0]
            self.assertEqual(row["work_switches"], 2)
            self.assertTrue(row["bidirectional_work_switching"])
            self.assertEqual(report["arms"]["cheap"]["summary"]["succeeded"], 0)
            target = root / "heldout/cheap/testarm/agentic/episodes/cube_stack__fixture/robot_result.json"
            target.write_text(json.dumps({"capx": {"fingerprint": "different"}}))
            self.assertFalse(compare(root)["splits"]["heldout"]["initial_states_match"])
            # Matching seed indices are insufficient when a second task is missing.
            plan["tasks"] = ["cube_stack", "cube_restack"]
            (root / "routing_manifest.json").write_text(json.dumps(plan))
            self.assertFalse(compare(root)["splits"]["heldout"]["complete"])


if __name__ == "__main__":
    unittest.main()
