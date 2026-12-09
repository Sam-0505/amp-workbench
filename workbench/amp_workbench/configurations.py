import hashlib
import json
import os
from pathlib import Path

import yaml

from .db import Configuration
from .presets import PRESETS


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def execution_digest(root):
    digest = hashlib.sha256()
    for directory in ("src/amp/agents", "src/amp/routing", "src/amp/harnesses", "src/amp/eval", "src/amp/robots", "src/amp/contracts"):
        paths = []
        for folder, children, files in os.walk(root / directory):
            # Overlay outputs are a cache generated from the base + overlay sources.
            # Their first materialization must not invalidate every saved config.
            children[:] = [name for name in children if name != "__pycache__"
                           and not name.startswith(".") and not (Path(folder) / name / ".generated").is_file()]
            paths.extend(Path(folder) / name for name in files)
        for path in sorted(paths):
            if path.is_file() and path.suffix in (".py", ".md", ".json") and "__pycache__" not in path.parts:
                digest.update(path.relative_to(root).as_posix().encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def grader_digest(root):
    digest = hashlib.sha256()
    found = 0
    for relative in ("src/amp/routing/cube_variants.py", "src/amp/routing/manipulation_adapter.py",
                     "src/amp/robots/capgym/official_robosuite.py", "src/amp/robots/capgym/adapter.py"):
        path = root / relative
        if path.is_file():
            found += 1
            digest.update(relative.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest() if found == 4 else None


def read_registry(root):
    registry = yaml.safe_load((root / "configs/tamu-models.yaml").read_text())
    # Registry snapshots reference environment variables, never literal credentials.
    for server in registry.get("servers", {}).values():
        if set(server) - {"wire", "base_url", "api_key_env", "api_key_header"}:
            raise ValueError("registry servers must use environment-based credentials")
        if server.get("base_url") != "${TAMU_BASE_URL}":
            raise ValueError("use ${TAMU_BASE_URL} in the registry")
    return registry


def make_configuration(settings, body):
    preset = PRESETS[body.preset_id]
    registry = read_registry(settings.root)
    routing = yaml.safe_load((settings.root / "configs/routing-stages.yaml").read_text())
    routing.update(cheap_model="tamu-strong", strong_model="tamu-gpt54", policy="cheap" if body.model == "tamu-strong" else "strong",
                   episode_max_model_calls=body.max_model_calls, max_tokens=body.max_output_tokens)
    if body.model != "tamu-strong":
        routing["strong_model"] = body.model
    prompt = settings.root / "src/amp/agents/prompts/amp1.md"
    snapshot = {"model": body.model, "served_model": registry["models"][body.model]["served_model"],
                "routing": routing, "registry": registry, "episode_timeout_s": body.episode_timeout_s,
                "prompt_sha256": hashlib.sha256(prompt.read_bytes()).hexdigest(),
                "execution_sha256": execution_digest(settings.root), "harness": preset["harness"],
                "preset_id": body.preset_id, "architecture": dict(preset), "grader_sha256": grader_digest(settings.root),
                "task_protocol": "robosuite_rng_in_place_v1", "variant_version": 1}
    return Configuration(name=body.name, fingerprint=fingerprint(snapshot), snapshot=snapshot)


def serialize_configuration(config):
    return {"id": config.id, "name": config.name, "fingerprint": config.fingerprint,
            "created_at": config.created_at, "snapshot": config.snapshot}
