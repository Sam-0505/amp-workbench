"""Verify native AMP capability boundaries without a model or simulator."""
import json
from pathlib import Path
import tempfile
import unittest

from amp.harnesses import registry
from amp.contracts.harness import RoutePolicy
from amp.agents.run import install_sdk
from amp.routing.manipulation import run
from amp.routing.manipulation_tasks import HARNESSES


ROOT = Path(__file__).resolve().parents[1]


class ArchitecturePresetTests(unittest.TestCase):
    def test_dry_run_materializes_each_original_harness(self):
        for harness in HARNESSES:
            with self.subTest(harness=harness):
                result = run(ROOT / "configs/routing-stages.yaml", policy="cheap", tasks=["cube_lifting"],
                             episodes=1, episode_start=0, timeout_s=180, output="unused-preflight", dry_run=True, harness=harness)
                self.assertEqual(result["harness"], harness)
                self.assertTrue(result["harness_version"])

    def test_original_route_policy_enforces_perception_removal(self):
        basic = registry.load("amp1_basic")
        restricted = registry.load("amp1_basic_noperc")
        def policy(spec):
            return RoutePolicy.from_dict(json.loads(registry.DEFAULT.path(spec, spec.route_policy).read_text()))
        self.assertIsNotNone(policy(basic).key("GET", "api/scene"))
        self.assertIsNone(policy(restricted).key("GET", "api/scene"))
        self.assertIsNone(policy(restricted).key("POST", "api/agent/segment"))
        self.assertIsNone(policy(restricted).key("POST", "api/agent/define_object"))
        self.assertIn("objects", policy(restricted).drops("api/agent/observation"))
        self.assertEqual(restricted.server.obstacles, "table")
        self.assertIsNotNone(policy(restricted).key("POST", "api/plan/preview"))

    def test_basic_sdk_has_no_assistive_package_and_installs_overlay(self):
        for harness in HARNESSES:
            with tempfile.TemporaryDirectory() as temp:
                spec = registry.load(harness)
                sdk = install_sdk(spec, registry.sdk_source(spec), Path(temp))
                if harness == "amp1_assistive":
                    self.assertTrue((sdk / "robolab_harness/_assist").is_dir())
                else:
                    self.assertFalse((sdk / "robolab_harness/_assist").exists())
                self.assertTrue((sdk / "robolab_harness/__init__.py").is_file())
