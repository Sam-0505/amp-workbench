"""Behavioral checks for escalation, client state, native AMP tracing, and evaluation accounting."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from amp.agents.factory import build_llm
from amp.agents.llm.base import Aborted, Turn
from amp.agents.loop import Agent
from amp.agents.models import profile
from amp.contracts.trace import MemoryTracer
from amp.routing.__main__ import evaluation_command, write_manifest
from amp.routing.client import RoutedClient
from amp.routing.config import RoutingConfig
from amp.routing.policy import RulePolicy
from amp.routing.report import summarize


def result(error):
    return {"role": "user", "content": [{"type": "tool_result", "is_error": error,
                                            "tool_use_id": "call-1", "content": "result"}]}


class Client:
    provider = "anthropic"
    context_tokens = 10000
    context_window = 10000
    thinking = None

    def __init__(self, model):
        self.model, self.calls = model, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.should_abort and self.should_abort():
            raise Aborted(self.should_abort())
        return Turn(content=[{"type": "text", "text": self.model}], stop_reason="end_turn",
                    usage={"input_tokens": 12, "output_tokens": 3}, cost_usd=0.01,
                    request_id="test", latency_s=0.02, attempts=1, ratelimit={})


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.config = RoutingConfig()

    def test_escalation_is_sticky_and_does_not_count_instruction_text(self):
        policy = RulePolicy(self.config)
        messages = [{"role": "user", "content": [{"type": "text", "text": "error error"}]}]
        self.assertEqual(policy.choose(messages).tier, "cheap")
        messages.append(result(True))
        self.assertEqual(policy.choose(messages).tier, "cheap")
        messages.append(result(True))
        self.assertEqual(policy.choose(messages).tier, "strong")
        self.assertEqual(policy.choose([result(False)]).tier, "strong")

    def test_history_window_excludes_old_errors(self):
        policy = RulePolicy(replace(self.config, history_batches=1))
        self.assertEqual(policy.choose([result(True), result(True), result(False)]).tier, "cheap")

    def test_fixed_baselines_ignore_errors(self):
        for mode in ("cheap", "strong"):
            policy = RulePolicy(replace(self.config, policy=mode))
            self.assertEqual(policy.choose([result(True)] * 4).tier, mode)

    def test_invalid_configuration_is_rejected(self):
        for changes in ({"error_threshold": 0}, {"policy": "typo"}, {"history_batches": True},
                        {"episode_max_cost_usd": float("nan")}, {"max_tokens": -1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.config, **changes)

    def test_full_history_and_execution_guards_reach_selected_client(self):
        cheap, strong = Client("cheap"), Client("strong")
        router = RoutedClient(cheap, strong, self.config)
        router.deadline, router.should_abort = 123.0, lambda: None
        system, messages, tools = [], [result(True), result(True)], []
        router.create(system=system, messages=messages, tools=tools)
        self.assertIs(strong.calls[0]["messages"], messages)
        self.assertEqual(strong.deadline, 123.0)
        self.assertIs(strong.should_abort, router.should_abort)
        router.should_abort = lambda: "budget exhausted"
        with self.assertRaises(Aborted):
            router.create(system=system, messages=messages, tools=tools)

    def test_factory_reuses_original_clients_without_network_calls(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "routing.json"
            path.write_text(json.dumps(self.config.to_dict()))
            router = build_llm(profile("haiku-5.5"), environ={
                "AMP_ROUTING_CONFIG": str(path), "ANTHROPIC_API_KEY": "offline-test-key"})
        from amp.agents.llm.anthropic import AnthropicClient
        self.assertIsInstance(router.clients["cheap"], AnthropicClient)
        self.assertIsInstance(router.clients["strong"], AnthropicClient)
        self.assertEqual(router.clients["cheap"].max_tokens, self.config.max_tokens)

    def test_model_call_limit_stops_before_another_request(self):
        cheap, strong = Client("cheap"), Client("strong")
        router = RoutedClient(cheap, strong, replace(self.config, episode_max_model_calls=1))
        router.create(system=[], messages=[], tools=[])
        with self.assertRaises(Aborted):
            router.create(system=[], messages=[], tools=[])
        self.assertEqual(len(cheap.calls), 1)

    def test_original_agent_loop_records_routing_and_accounts_for_cost(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "episode.json").write_text(json.dumps({"episode_id": "offline-test"}))
            trace = MemoryTracer("agent")
            router = RoutedClient(Client("cheap"), Client("strong"), self.config)
            episode = SimpleNamespace(copy=lambda: SimpleNamespace())
            agent = Agent(root, llm=router, kernel_factory=lambda: None, episode=episode,
                          system_text="test", tracer=trace, max_cost_usd=1.0)
            agent.messages = [result(False)]
            agent.call_model()
            agent.messages.extend([result(True), result(True)])
            agent.call_model()
            routes = [e.data["tier"] for e in trace.events if e.kind == "agent.routing.decision"]
            self.assertEqual(routes, ["cheap", "strong"])
            self.assertAlmostEqual(agent.totals["cost_usd"], 0.02)

    def test_eval_command_keeps_original_runner_and_one_slot(self):
        command = evaluation_command(self.config, tasks=["cube_lifting"], episodes=2, output="runs/test")
        self.assertEqual(command[1:6], ["-m", "amp", "eval", "capgym", "--corpus"])
        self.assertEqual(command[command.index("--slots-per-gpu") + 1], "1")

    def test_changed_manifest_cannot_resume_into_existing_run(self):
        with tempfile.TemporaryDirectory() as temp:
            write_manifest(temp, {"policy": "cheap"})
            write_manifest(temp, {"policy": "cheap"})
            with self.assertRaises(ValueError):
                write_manifest(temp, {"policy": "adaptive"})

    def test_report_includes_failed_episode_cost_and_incomplete_costs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            units = root / "arm/agentic/units"
            units.mkdir(parents=True)
            (units / "task__0001.json").write_text(json.dumps({"success": True}))
            (units / "task__0002.json").write_text(json.dumps({"success": False}))
            traces = root / "arm/agentic/episodes/task__episode/trace"
            traces.mkdir(parents=True)
            events = [{"kind": "agent.llm.usage", "data": {"cost_usd": 0.1}},
                      {"kind": "agent.llm.usage", "data": {"cost_usd": 0.2}},
                      {"kind": "agent.run.end", "data": {}},
                      {"kind": "agent.run.end", "data": {}}]
            path = traces / "agent.jsonl"
            path.write_text("\n".join(json.dumps(event) for event in events))
            report = summarize(root)
            self.assertAlmostEqual(report["cost_per_success_usd"], 0.3)
            self.assertEqual(report["success_rate"], 0.5)
            path.write_text(path.read_text() + '\n{"incomplete":')
            self.assertIsNone(summarize(root)["cost_per_success_usd"])
            events.append({"kind": "agent.llm.usage", "data": {"cost_usd": None}})
            path.write_text("\n".join(json.dumps(event) for event in events))
            self.assertIsNone(summarize(root)["cost_per_success_usd"])


if __name__ == "__main__":
    unittest.main()
