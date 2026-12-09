"""Attribute native public SDK calls to the active model after an experiment.

This analysis is never a routing input and does not assign causal credit for success.
"""
import argparse
import json
from collections import Counter
from pathlib import Path


def events(path):
    for line in path.read_text().splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def analyze(root):
    protocol = json.loads((root / "routing_manifest.json").read_text())
    rows = []
    for split in protocol["splits"]:
        base = root / split / "staged"
        for episode in base.glob('*/agentic/episodes/*__*'):
            task = episode.name.rsplit("__", 1)[0]
            if task not in protocol.get("tasks", [protocol.get("task")]):
                continue
            agent_path, sdk_path = episode / "trace/agent.jsonl", episode / "kernel_cwd/trace.jsonl"
            if not agent_path.exists() or not sdk_path.exists():
                continue
            routes = [e for e in events(agent_path) if e.get("kind") == "agent.routing.decision"
                      and (e.get("data") or {}).get("phase") == "work"]
            by_model, timeline = {}, []
            for event in events(sdk_path):
                data = event.get("data") or {}
                if (not event.get("kind", "").startswith("harness.amp1_assistive.")
                        or data.get("depth") != 0):
                    continue
                applicable = [r for r in routes if r["t"] <= event["t"]]
                if not applicable:
                    continue
                route = applicable[-1]["data"]
                model = route["model"]
                by_model.setdefault(model, Counter())[data.get("call")] += 1
                if event["kind"].rsplit(".", 1)[-1] in ("plan", "execute", "verify"):
                    timeline.append({"turn": route["turn"], "model": model, "call": data.get("call"),
                                     "public_skill_ok": data.get("ok"), "route_reason": route["reason"]})
            rows.append({"split": split, "task": task, "episode_directory": episode.name,
                         "sdk_calls_by_model": {m: dict(c) for m, c in by_model.items()},
                         "manipulation_timeline": timeline})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, default=Path("reports/stage-work-attribution.json"))
    args = parser.parse_args()
    report = analyze(args.run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
