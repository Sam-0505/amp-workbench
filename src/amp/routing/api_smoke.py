"""Two small, live gateway calls: image + function calling and cross-model tool-history replay."""
import base64
import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path

from amp.agents.factory import build_llm
from amp.agents.models import get_model, profile
from amp.routing.config import RoutingConfig


def run(config: RoutingConfig, image_path: Path, *, max_tokens: int = 256) -> dict:
    # Escalate after a single injected tool error only in this isolated connectivity test.
    smoke_config = replace(config, policy="adaptive", error_threshold=1, max_tokens=max_tokens,
                           episode_max_model_calls=2)
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                          "data": base64.b64encode(image_path.read_bytes()).decode()}}
    tool = {"name": "record_observation", "description": "Record the observed cube color.",
            "input_schema": {"type": "object", "properties": {"color": {"type": "string"}},
                             "required": ["color"], "additionalProperties": False}}
    system = [{"type": "text", "text": "Use record_observation exactly once to report the color "
               "of the cube in the attached image. This is an API connectivity check. Do not "
               "write code or move a robot. If a tool result reports a synthetic error, retry "
               "record_observation using the image."}]
    messages = [{"role": "user", "content": [{"type": "text", "text": "What color is the cube?"}, image]}]
    results = []
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "routing.json"
        path.write_text(json.dumps(smoke_config.to_dict()))
        env = dict(os.environ, AMP_ROUTING_CONFIG=str(path))
        env.pop("AMP_ROUTING_POLICY", None)
        router = build_llm(profile(get_model(config.cheap_model, environ=env),
                                   reasoning=config.cheap_reasoning), environ=env)
        for expected in ("cheap", "strong"):
            turn = router.create(system=system, messages=messages, tools=[tool])
            calls = [b for b in turn.content if b.get("type") == "tool_use"]
            if (router.last_route["tier"] != expected or len(calls) != 1
                    or calls[0].get("name") != "record_observation"
                    or "red" not in str(calls[0].get("input", {}).get("color", "")).lower()):
                raise ValueError(f"{expected} model did not return the expected visual tool call")
            results.append({"tier": expected, "model": router.active.model,
                            "vision_and_tool_call": "passed", "input_tokens": turn.usage.get("input_tokens"),
                            "output_tokens": turn.usage.get("output_tokens"), "latency_s": turn.latency_s,
                            "cost_usd": turn.cost_usd, "cost_source": turn.cost_source})
            messages.extend([{"role": "assistant", "content": turn.content},
                             {"role": "user", "content": [{"type": "tool_result",
                              "tool_use_id": calls[0]["id"], "is_error": True,
                              "content": [{"type": "text", "text": "Synthetic validation error; "
                                           "retry record_observation using the attached image."}, image]}]}])
    return {"api_smoke": "passed", "model_calls": 2, "synthetic_error_injection": True,
            "robot_evaluation": False, "results": results}
