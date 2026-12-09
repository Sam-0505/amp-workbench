"""Wrap AMP's existing clients without replacing its conversation, tools, or interpreter."""
from __future__ import annotations

import time
from dataclasses import replace

from amp.agents.llm.base import Observer
from amp.agents.models import get_model
from amp.routing.config import RoutingConfig
from amp.routing.errors import ModelCallLimit
from amp.routing.policy import RulePolicy


class RoutedClient:
    def __init__(self, cheap, strong, config: RoutingConfig):
        expected = "openai-chat" if config.transport == "openai-gateway" else "anthropic"
        if cheap.provider != strong.provider or cheap.provider != expected:
            raise ValueError(f"{config.transport} routing requires two {expected} clients")
        self.clients = {"cheap": cheap, "strong": strong}
        self.active = cheap
        self.config = config
        if config.policy == "staged":
            from amp.routing.staged import StagedPolicy
            self.policy = StagedPolicy(config)
        else:
            self.policy = RulePolicy(config)
        self.provider = cheap.provider
        bounds = [getattr(c, "context_tokens", None) or getattr(c, "context_window", None)
                  for c in self.clients.values()]
        self.context_tokens = min(bounds) if all(bounds) else None
        self.context_window = self.context_tokens
        self.max_tokens = config.max_tokens
        self.episode_max_cost_usd = config.episode_max_cost_usd
        self.observer = Observer()
        self.deadline = None
        self.should_abort = None
        self.last_route = None
        self.model_calls = 0
        self.model_config = {
            "routing": config.to_dict(), "routing_sha256": config.sha256,
            "clients": {k: getattr(v, "model_config", {}) for k, v in self.clients.items()},
        }

    def __getattr__(self, name):
        return getattr(self.active, name)

    def create(self, *, system, messages, tools):
        if self.model_calls >= self.config.episode_max_model_calls:
            raise ModelCallLimit(f"model-call limit ({self.config.episode_max_model_calls} calls)")
        self.model_calls += 1
        started = time.monotonic()
        if self.config.policy == "staged":
            source = getattr(self.observer, "routing_events", None)
            decision = self.policy.choose(messages, events=source() if callable(source) else [])
        else:
            decision = self.policy.choose(messages)
        self.active = self.clients[decision.tier]
        self.last_route = {**decision.to_dict(), "model": self.active.model,
                           "config_sha256": self.config.sha256,
                           "routing_s": time.monotonic() - started}
        if self.config.policy == "staged":
            self.last_route["stage_evidence"] = self.policy.last_evidence
        route_observer = getattr(self.observer, "route", None)
        if callable(route_observer):
            route_observer(self.last_route)
        self.active.observer = self.observer
        self.active.deadline = self.deadline
        self.active.should_abort = self.should_abort
        # Both clients receive the complete existing history. The Python kernel is untouched.
        return self.active.create(system=system, messages=messages, tools=tools)


def build_routed(profile, runtime, *, environ, build_single):
    config = RoutingConfig.read(environ["AMP_ROUTING_CONFIG"])
    if environ.get("AMP_ROUTING_POLICY"):
        config = replace(config, policy=environ["AMP_ROUTING_POLICY"])
    if profile.model.key != config.cheap_model:
        raise ValueError(f"routed runs must use --model {config.cheap_model}; "
                         "select the baseline with AMP_ROUTING_POLICY")
    specs = {"cheap": get_model(config.cheap_model, environ=environ),
             "strong": get_model(config.strong_model, environ=environ)}
    expected = "openai-chat" if config.transport == "openai-gateway" else "anthropic"
    if any(spec.provider != expected for spec in specs.values()):
        raise ValueError(f"{config.transport} routing requires two {expected} models")
    clients = {}
    for tier, spec in specs.items():
        prof = replace(profile, model=spec, reasoning=getattr(config, tier + "_reasoning"),
                       max_tokens=config.max_tokens,
                       extra={**profile.extra, **({"chat_api": "gateway"}
                                                if config.transport == "openai-gateway" else {})})
        clients[tier] = build_single(prof, runtime, environ=environ)
    return RoutedClient(clients["cheap"], clients["strong"], config)
