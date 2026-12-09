"""Validated, reproducible routing configuration."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import yaml

POLICIES = ("cheap", "strong", "adaptive", "staged")


@dataclass(frozen=True)
class RoutingConfig:
    version: int = 1
    cheap_model: str = "haiku-5.5"
    strong_model: str = "sonnet-5.5"
    cheap_reasoning: str = "low"
    strong_reasoning: str = "high"
    policy: str = "adaptive"
    error_threshold: int = 2
    history_batches: int = 3
    max_tokens: int = 4096
    episode_max_cost_usd: float = 2.0
    transport: str = "native"
    episode_max_model_calls: int = 20

    def __post_init__(self):
        if type(self.version) is not int or self.version != 1:
            raise ValueError("routing version must be 1")
        if self.policy not in POLICIES:
            raise ValueError(f"policy must be one of {POLICIES}")
        if self.transport not in ("native", "openai-gateway"):
            raise ValueError("transport must be native or openai-gateway")
        for name in ("error_threshold", "history_batches", "max_tokens", "episode_max_model_calls"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if (isinstance(self.episode_max_cost_usd, bool)
                or not isinstance(self.episode_max_cost_usd, (int, float))
                or not math.isfinite(self.episode_max_cost_usd)
                or self.episode_max_cost_usd <= 0):
            raise ValueError("episode_max_cost_usd must be positive and finite")
        for name in ("cheap_model", "strong_model", "cheap_reasoning", "strong_reasoning"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"{name} must be a nonempty string")
        if self.cheap_model == self.strong_model:
            raise ValueError("choose distinct cheap and strong model keys")

    @classmethod
    def read(cls, path: str | Path) -> RoutingConfig:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("routing configuration must be a mapping")
        unknown = set(data) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown routing keys: {sorted(unknown)}")
        return cls(**data)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()
