"""An observable baseline: escalate after repeated tool errors, then stay escalated."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from amp.routing.config import RoutingConfig


@dataclass(frozen=True)
class Decision:
    tier: str
    reason: str
    recent_tool_errors: int
    recent_tool_results: int

    def to_dict(self) -> dict:
        return asdict(self)


class RulePolicy:
    def __init__(self, config: RoutingConfig):
        self.config = config
        self.escalated = False

    def choose(self, messages: list[dict]) -> Decision:
        # Read only explicit execution results; quoted errors in instructions do not count.
        batches = []
        for message in messages:
            if message.get("role") != "user" or not isinstance(message.get("content"), list):
                continue
            results = [b for b in message["content"]
                       if isinstance(b, dict) and b.get("type") == "tool_result"]
            if results:
                batches.append(results)
        recent = [b for batch in batches[-self.config.history_batches:] for b in batch]
        errors = sum(b.get("is_error") is True for b in recent)
        if self.config.policy in ("cheap", "strong"):
            tier, reason = self.config.policy, "fixed_baseline"
        elif self.escalated:
            tier, reason = "strong", "remain_escalated"
        elif errors >= self.config.error_threshold:
            self.escalated = True
            tier, reason = "strong", "repeated_tool_errors"
        else:
            tier, reason = "cheap", "below_error_threshold"
        return Decision(tier, reason, errors, len(recent))
