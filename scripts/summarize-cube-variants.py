"""Summarize paired outcomes, model usage and private grading diagnostics after a run."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def summarize(root):
    report = json.loads((root / "comparison.json").read_text())
    plan = json.loads((root / "routing_manifest.json").read_text())
    summary = {"planned_episodes": plan["planned_episodes"], "primary_split": plan["primary_split"],
               "complete": all(s["complete"] for s in report["splits"].values()),
               "initial_states_match": all(s["initial_states_match"] for s in report["splits"].values()),
               "per_task": {}, "model_usage": {}, "grading_diagnostics": [], "paired_router_vs_strong": []}
    for arm in plan["arms"]:
        task_rows = defaultdict(list)
        usage = defaultdict(Counter)
        for split, data in report["splits"].items():
            arm_data = data["arms"].get(arm)
            if not arm_data:
                continue
            for row in arm_data["episodes"]:
                task, index = row["task"], row["episode"]
                task_rows[task].append(row)
                paths = list((root / split / arm).glob(f'*/robolab_*_r{index}/{task}/run_{index}_state.json'))
                if paths:
                    diagnostic = json.loads(paths[0].read_text())
                    summary["grading_diagnostics"].append({"split": split, "arm": arm, "task": task,
                                                           "episode": index, "success": row["success"],
                                                           **diagnostic})
            for trace in (root / split / arm).glob('*/agentic/episodes/*/trace/agent.jsonl'):
                active = "unknown"
                for line in trace.read_text().splitlines():
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    kind, data = event.get("kind"), event.get("data") or {}
                    if kind == "agent.routing.decision":
                        active = data.get("model", "unknown")
                        usage[active]["routed_requests"] += 1
                    elif kind in ("agent.llm.usage", "agent.llm.retry"):
                        tokens = data if kind == "agent.llm.usage" else data.get("usage") or {}
                        usage[active]["input_tokens"] += tokens.get("input_tokens") or 0
                        usage[active]["output_tokens"] += tokens.get("output_tokens") or 0
                        usage[active]["retry_events"] += kind == "agent.llm.retry"
        summary["per_task"][arm] = {}
        for task, rows in task_rows.items():
            walls = [r["agent_wall_s"] for r in rows if isinstance(r["agent_wall_s"], (int, float))]
            successful = [r["agent_wall_s"] for r in rows if r["success"] is True
                          and isinstance(r["agent_wall_s"], (int, float))]
            summary["per_task"][arm][task] = {
                "episodes": len(rows), "succeeded": sum(r["success"] is True for r in rows),
                "mean_agent_s_all_attempts": sum(walls)/len(walls) if walls else None,
                "mean_agent_s_successful": sum(successful)/len(successful) if successful else None,
                "end_reasons": dict(Counter(r["end_reason"] for r in rows))}
        summary["model_usage"][arm] = {model: dict(counts) for model, counts in usage.items()}
    for split, data in report["splits"].items():
        arms = data["arms"]
        if "strong" not in arms or "staged" not in arms:
            continue
        fixed = {(r["task"], r["episode"]): r for r in arms["strong"]["episodes"]}
        for row in arms["staged"]["episodes"]:
            peer = fixed.get((row["task"], row["episode"]))
            if not peer:
                continue
            summary["paired_router_vs_strong"].append({"split": split, "task": row["task"],
                "episode": row["episode"], "router_success": row["success"], "fixed_success": peer["success"],
                "both_succeeded": row["success"] is True and peer["success"] is True,
                "router_minus_fixed_agent_s": row["agent_wall_s"]-peer["agent_wall_s"]
                if isinstance(row["agent_wall_s"], (int, float)) and isinstance(peer["agent_wall_s"], (int, float))
                else None})
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, default=Path("reports/cube-variants-summary.json"))
    args = parser.parse_args()
    result = summarize(args.run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps({key: result[key] for key in ("complete", "initial_states_match", "per_task")}, indent=2))
