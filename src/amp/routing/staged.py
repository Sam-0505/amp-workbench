"""Turn-boundary routing from AMP's existing public SDK events, without grader access.

Compound SDK skills remain atomic; no model switching happens inside them.
"""
import json
import os

from amp.contracts.trace import KERNEL_STREAM
from amp.fs.safe_files import safe_fd
from amp.routing.policy import Decision


def read_public_events(episode_dir):
    """Read a bounded tail using AMP's original link-refusing sandbox reader."""
    events = []
    try:
        with os.fdopen(safe_fd(episode_dir / KERNEL_STREAM, episode_dir), "rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 2 * 1024 * 1024))
            lines = stream.read(2 * 1024 * 1024).splitlines()
        for line in lines:
            try:
                event = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(event, dict):
                continue
            kind, data = event.get("kind", ""), event.get("data") or {}
            if not isinstance(kind, str) or not isinstance(data, dict):
                continue
            if (not kind.startswith("harness.amp1_assistive.")
                    or kind.rsplit(".", 1)[-1] not in ("plan", "execute", "verify", "finish")
                    or data.get("depth") != 0):
                continue
            events.append({"kind": kind.rsplit(".", 1)[-1], "seq": event.get("seq"),
                           "proc": event.get("proc"),
                           "data": {key: data[key] for key in ("call", "ok", "plan_id", "error", "code")
                                    if key in data}})
    except OSError:
        pass
    return events[-64:]


class StagedPolicy:
    """One routine turn after a fresh valid plan, completed motion or verified skill.

Return to the planning model afterwards or on an error. Stage labels describe
the router's next-turn hypothesis, not ground-truth task phases. Both models
retain access to every original AMP tool.
"""
    def __init__(self, config):
        self.config = config
        self.consumed = set()
        self.last_evidence = None

    def choose(self, messages, *, events=()):
        batches = [[b for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
                   for m in messages if m.get("role") == "user" and isinstance(m.get("content"), list)]
        batches = [b for b in batches if b]
        recent = [b for batch in batches[-self.config.history_batches:] for b in batch]
        errors = sum(b.get("is_error") is True for b in recent)
        self.last_evidence = None

        def decision(tier, reason):
            return Decision(tier, reason, errors, len(recent))

        if batches and any(b.get("is_error") is True for b in batches[-1]):
            self.consumed.update((e.get("proc"), e.get("seq")) for e in events)
            return decision("strong", "stage_recovery_after_tool_error")
        if not events:
            return decision("strong", "stage_scene_understanding_and_planning")
        event = events[-1]
        key = (event.get("proc"), event.get("seq"))
        data = event.get("data") or {}
        self.last_evidence = {"kind": event.get("kind"), "call": data.get("call"),
                              "seq": event.get("seq"), "proc": event.get("proc"),
                              "ok": data.get("ok")}
        if key in self.consumed or event.get("seq") is None:
            return decision("strong", "stage_planning_after_delegation")
        self.consumed.add(key)
        if data.get("error") or data.get("ok") is False:
            return decision("strong", "stage_replanning_after_failed_skill")
        if event.get("kind") == "plan" and data.get("ok") is True and data.get("plan_id") is not None:
            return decision("cheap", "stage_execute_validated_plan")
        if event.get("kind") == "execute" and data.get("ok") is True:
            return decision("cheap", "stage_monitor_completed_motion")
        if event.get("kind") == "verify" and data.get("ok") is True:
            return decision("cheap", "stage_continue_after_verified_skill")
        return decision("strong", "stage_uncertain_observation")
