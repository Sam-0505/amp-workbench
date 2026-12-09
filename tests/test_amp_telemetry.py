"""Operational spans preserve AMP behavior and exclude agent payloads."""
import builtins
from contextlib import nullcontext
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from amp.agents.loop import Agent
from amp.routing import telemetry
from amp.routing.manipulation import run


ROOT = Path(__file__).resolve().parents[1]
PARENT = "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"
SDK = importlib.util.find_spec("opentelemetry") is not None


class TelemetryTests(unittest.TestCase):
    def tearDown(self):
        telemetry.shutdown()

    def test_normal_amp_execution_needs_no_otel_import(self):
        telemetry.shutdown()
        original = builtins.__import__

        def without_otel(name, *args, **kwargs):
            if name.startswith("opentelemetry"):
                raise AssertionError("Normal AMP runs must not import OpenTelemetry")
            return original(name, *args, **kwargs)

        with patch.dict(os.environ, {}, clear=True), patch("builtins.__import__", side_effect=without_otel):
            with telemetry.span("disabled") as current:
                current.set_attribute("safe", 1)
            self.assertEqual(telemetry.propagated_environment(), {})

    @unittest.skipUnless(SDK, "optional OpenTelemetry SDK not installed")
    def test_preflight_is_child_of_worker_and_restores_environment(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                "WORKBENCH_TRACEPARENT": PARENT, "WORKBENCH_TELEMETRY_DIR": directory,
                "WORKBENCH_EXPERIMENT_ID": "preflight-test",
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "",
        }):
            result = run(ROOT / "configs/routing-stages.yaml", policy="cheap", tasks=["cube_lifting"],
                         episodes=1, episode_start=0, timeout_s=180, output="unused", dry_run=True)
            self.assertEqual(result["harness"], "amp1_assistive")
            self.assertEqual(os.environ["WORKBENCH_TRACEPARENT"], PARENT)
            spans = [json.loads(line) for path in Path(directory).glob("amp-*.jsonl") for line in path.read_text().splitlines()]
            self.assertEqual(len(spans), 1)
            span = spans[0]
            self.assertEqual(span["name"], "amp.manipulation")
            self.assertEqual(span["context"]["trace_id"], "0x" + PARENT.split("-")[1])
            self.assertEqual(span["parent_id"], "0x" + PARENT.split("-")[2])
            self.assertEqual(span["attributes"]["amp.experiment.id"], "preflight-test")

    @unittest.skipUnless(SDK, "optional OpenTelemetry SDK not installed")
    def test_model_spans_include_usage_not_prompts_responses_or_exception_messages(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                "WORKBENCH_TRACEPARENT": PARENT, "WORKBENCH_TELEMETRY_DIR": directory,
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "",
        }):
            episode = Path(directory) / "episode"
            episode.mkdir()
            (episode / "episode.json").write_text('{}')
            turn = SimpleNamespace(usage={"input_tokens": 12, "output_tokens": 4}, cost_usd=None,
                                   latency_s=0.01, raw=b"", content=[{"text": "secret-response"}],
                                   request_id="test", message_id="", stop_reason="end_turn",
                                   cost_source="none", attempts=1, ratelimit={})
            llm = SimpleNamespace(provider="test", model="initial-cheap-model")

            def routed_call(**_):
                llm.model = "selected-strong-model"
                return turn

            llm.create = routed_call
            agent = Agent(episode, llm=llm, kernel_factory=lambda: None, episode=None,
                          system_text="secret-prompt")
            agent.keepalive = nullcontext
            with telemetry.span("test.episode") as parent:
                self.assertIs(agent.call_model(), turn)
                carrier = telemetry.propagated_environment()["WORKBENCH_TRACEPARENT"]
                self.assertEqual(carrier.split("-")[2], f"{parent.get_span_context().span_id:016x}")
                with self.assertRaisesRegex(RuntimeError, "secret-error"):
                    with telemetry.span("test.error"):
                        raise RuntimeError("secret-error")
            telemetry.shutdown()
            payload = "\n".join(path.read_text() for path in Path(directory).glob("amp-*.jsonl"))
            self.assertNotIn("secret-prompt", payload)
            self.assertNotIn("secret-response", payload)
            self.assertNotIn("secret-error", payload)
            spans = [json.loads(line) for line in payload.splitlines()]
            model = next(span for span in spans if span["name"] == "amp.model.request")
            parent_span = next(span for span in spans if span["name"] == "test.episode")
            self.assertEqual(model["parent_id"], parent_span["context"]["span_id"])
            self.assertEqual(model["attributes"]["gen_ai.usage.input_tokens"], 12)
            self.assertEqual(model["attributes"]["gen_ai.usage.output_tokens"], 4)
            self.assertEqual(model["attributes"]["gen_ai.request.model"], "selected-strong-model")
            error = next(span for span in spans if span["name"] == "test.error")
            self.assertEqual(error["status"]["status_code"], "ERROR")
            self.assertEqual(error["attributes"]["error.type"], "RuntimeError")
