import base64
import io
import json
import unittest
from pathlib import Path

from PIL import Image

from amp.agents.factory import build_llm
from amp.agents.llm.base import Retry
from amp.agents.models import get_model, profile
from amp.routing.gateway import GatewayChatClient


class GatewayTests(unittest.TestCase):
    def client(self, **kwargs):
        return GatewayChatClient("test-model", base_url="https://example.com/openai",
                                 thinking="on", max_tokens=128, **kwargs)

    def reply(self):
        payload = {"id": "reply-1", "choices": [{"index": 0, "delta": {
            "tool_calls": [{"index": 0, "id": "call-1", "function": {
                "name": "observe", "arguments": "{}"}}]}, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 4}}
        return io.BytesIO(("data: " + json.dumps(payload) + "\n\ndata: [DONE]\n\n").encode())

    def test_unpriced_gateway_is_not_reported_as_free(self):
        client = self.client()
        turn = client.parse(self.reply(), {}, "test", {"max_tokens": 128})
        self.assertIsNone(turn.cost_usd)
        self.assertEqual(turn.cost_source, "unpriced_gateway")
        self.assertIsNone(client.failed_cost(Retry("interrupted")))

    def test_actual_cost_header_remains_available(self):
        client = self.client(cost_header="x-test-cost")
        turn = client.parse(self.reply(), {"x-test-cost": "0.003"}, "test", {"max_tokens": 128})
        self.assertEqual(turn.cost_usd, 0.003)
        self.assertEqual(turn.cost_source, "header")

    def test_function_ids_survive_replay_and_images_follow_all_tool_results(self):
        client = self.client()
        turn = client.parse(self.reply(), {}, "test", {"max_tokens": 128})
        image = io.BytesIO()
        Image.new("RGB", (64, 64), "red").save(image, format="PNG")
        image_block = {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                    "data": base64.b64encode(image.getvalue()).decode()}}
        # Include two tool results to ensure images never interrupt a group of tool replies.
        turn.content.append({"type": "tool_use", "id": "call-2", "name": "observe", "input": {}})
        messages = [{"role": "assistant", "content": turn.content}, {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "call-1", "content": [image_block]},
            {"type": "tool_result", "tool_use_id": "call-2", "content": "done"}]}]
        body = client.build(system=[], messages=messages, tools=[])
        self.assertEqual([m["role"] for m in body["messages"]], ["assistant", "tool", "tool", "user"])
        self.assertEqual(body["messages"][0]["tool_calls"][0]["id"], "call-1")
        self.assertEqual(body["messages"][1]["tool_call_id"], "call-1")
        self.assertIsInstance(body["messages"][1]["content"], str)
        self.assertEqual(body["messages"][-1]["content"][0]["type"], "image_url")
        self.assertNotIn("chat_template_kwargs", body)
        self.assertNotIn("reasoning_effort", body)
        self.assertEqual(body["max_tokens"], 128)

    def test_tamu_configuration_uses_amp_resolver_and_gateway_subclass(self):
        root = Path(__file__).resolve().parents[1]
        env = {"AMP_ROUTING_CONFIG": str(root / "configs/routing.yaml"),
               "AMP_MODELS_FILE": str(root / "configs/tamu-models.yaml"),
               "TAMU_BASE_URL": "https://example.com/openai", "TAMU_API_KEY": "offline-test-key"}
        spec = get_model("tamu-mini", environ=env)
        router = build_llm(profile(spec, reasoning="on"), environ=env)
        self.assertIsInstance(router.clients["cheap"], GatewayChatClient)
        self.assertEqual(router.clients["strong"].model, "protected.gpt-4.1")
        self.assertEqual(router.clients["cheap"].url.path, "/openai/chat/completions")


if __name__ == "__main__":
    unittest.main()
