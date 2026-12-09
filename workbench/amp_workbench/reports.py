"""Read AMP's records; keep physical outcomes separate from process completion."""
import json
import os
import re
from collections import Counter
from pathlib import Path


def contained_path(root, relative):
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError("path must stay inside its artifact directory")
    return target


def artifact_root(settings, run):
    if not run.output_path:
        raise ValueError("this experiment has no artifacts yet")
    path = (settings.root / run.output_path).resolve()
    allowed = (settings.root / "runs").resolve() if run.origin == "imported" else settings.data.resolve()
    if not path.is_relative_to(allowed):
        raise ValueError("artifact directory is outside the experiment storage")
    return path


def complete_coverage(report, manifest):
    tasks = manifest.get("tasks", [])
    count = manifest.get("episodes", 0)
    start = manifest.get("episode_start", 0)
    expected = {(task, index) for task in tasks for index in range(start, start + count)}
    rows = report["episodes"]
    actual = [(row["task"], row["episode"]) for row in rows]
    return bool(expected) and len(actual) == len(expected) and set(actual) == expected and report["summary"]["unscored"] == 0


def build_report(root):
    # Reuse the original project report instead of inventing another token/outcome counter.
    from amp.routing.report import summarize
    from amp.contracts.eval import outcome
    summary = summarize(root)
    episodes = []
    for path in sorted(root.glob("*/agentic/units/*.json")):
        unit = json.loads(path.read_text())
        episode = root / unit["arm_id"] / "agentic/episodes" / f'{unit["task"]}__{unit["episode_id"]}'
        robot_path = episode / "robot_result.json"
        robot = json.loads(robot_path.read_text()) if robot_path.is_file() else {}
        trace = episode / "trace/agent.jsonl"
        calls = Counter()
        trace_events = 0
        if trace.is_file():
            for line in trace.read_text().splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                trace_events += 1
                if event.get("kind") == "agent.routing.decision":
                    calls[(event.get("data") or {}).get("model", "unknown")] += 1
        images = sorted(episode.glob("images/*.png"))
        episodes.append({"task": unit["task"], "episode": unit["episode"], "success": outcome(unit),
                         "status": unit.get("status"), "end_reason": unit.get("end_reason"),
                         "agent_wall_s": unit.get("wall_s"), "model_calls": dict(calls),
                         "initial_fingerprint": (robot.get("capx") or {}).get("fingerprint"),
                         "trace_events": trace_events,
                         "trace_path": trace.relative_to(root).as_posix() if trace.is_file() else None,
                         "images": [p.relative_to(root).as_posix() for p in images[:16]]})
    tasks = {}
    for task in sorted({r["task"] for r in episodes}):
        rows = [r for r in episodes if r["task"] == task]
        walls = [r["agent_wall_s"] for r in rows if isinstance(r["agent_wall_s"], (int, float))]
        tasks[task] = {"episodes": len(rows), "succeeded": sum(r["success"] is True for r in rows),
                       "mean_agent_s": sum(walls) / len(walls) if walls else None}
    summary["model_requests"] = sum(sum(r["model_calls"].values()) for r in episodes)
    summary["total_tokens"] = summary["input_tokens"] + summary["output_tokens"]
    summary["trace_complete"] = all(row["trace_path"] and row["trace_events"] for row in episodes)
    return {"summary": summary, "tasks": tasks, "episodes": episodes,
            "scope": "Observed task outcomes; descriptive results, not a reliability guarantee."}


def compare_reports(baseline, candidate, rules):
    reasons = []
    if baseline.mode != "evaluation" or candidate.mode != "evaluation":
        reasons.append("Preflight runs do not contain robot evaluations.")
    if baseline.status != "completed" or candidate.status != "completed" or not baseline.report or not candidate.report:
        reasons.append("Both runs must be completed evaluations with reports.")
    if reasons:
        return {"decision": "blocked", "reasons": reasons, "checks": []}
    left, right = baseline.report, candidate.report
    a = {(r["task"], r["episode"]): r for r in left["episodes"]}
    b = {(r["task"], r["episode"]): r for r in right["episodes"]}
    if not a or a.keys() != b.keys() or len(a) != len(left["episodes"]) or len(b) != len(right["episodes"]):
        reasons.append("Task and episode coverage must match exactly, without duplicate records.")
    elif any(not a[k].get("initial_fingerprint") or a[k]["initial_fingerprint"] != b[k].get("initial_fingerprint") for k in a):
        reasons.append("Recorded initial simulator states must match for every episode.")
    if left["summary"]["unscored"] or right["summary"]["unscored"]:
        reasons.append("Unscored episodes must be resolved before comparison.")
    if (left["summary"]["incomplete_trace"] or right["summary"]["incomplete_trace"]
            or not left["summary"].get("trace_complete", True) or not right["summary"].get("trace_complete", True)):
        reasons.append("Incomplete traces prevent a complete usage comparison.")
    if reasons:
        return {"decision": "blocked", "reasons": reasons, "checks": []}
    ls, rs = left["summary"], right["summary"]
    checks = [
        {"name": "Physical success rate", "baseline": ls["success_rate"], "candidate": rs["success_rate"],
         "passed": rs["success_rate"] >= ls["success_rate"] - rules.max_success_drop,
         "rule": f"Maximum allowed success-rate drop: {rules.max_success_drop:.0%}"},
        {"name": "Reported tokens", "baseline": ls["total_tokens"], "candidate": rs["total_tokens"],
         "passed": rs["total_tokens"] <= ls["total_tokens"] * (1 + rules.max_token_increase),
         "rule": f"Maximum allowed token increase: {rules.max_token_increase:.0%}"},
        {"name": "API errors", "baseline": ls["api_error_events"], "candidate": rs["api_error_events"],
         "passed": rs["api_error_events"] == 0, "rule": "Candidate must have zero recorded API errors"},
    ]
    paired = [{"task": key[0], "episode": key[1], "baseline_success": a[key]["success"],
               "candidate_success": b[key]["success"]} for key in sorted(a)]
    metrics = []
    definitions = [
        ("completed_agent_wall_seconds", "Agent execution time", "seconds", "Total agent time across episodes, including robot tool execution; excludes simulator startup."),
        ("model_seconds", "Model response time", "seconds", "Sum of recorded model-response latencies."),
        ("model_requests", "Model requests", "count", "Requests recorded by AMP; provider transport retries may add HTTP attempts."),
        ("input_tokens", "Input tokens", "count", "Context sent to the model, including repeated conversation history."),
        ("output_tokens", "Output tokens", "count", "Tokens returned by the model."),
        ("tool_error_events", "Tool errors", "count", "Recorded tool failures; the agent may recover and still finish the task."),
        ("budget_exhaustion_events", "Budget stops", "count", "Recorded events where the agent reached an execution budget."),
        ("unscored", "Unscored episodes", "count", "Episodes without a usable physical task score."),
    ]
    for key, label, unit, description in definitions:
        lv, rv = ls.get(key), rs.get(key)
        delta = rv - lv if isinstance(lv, (int, float)) and isinstance(rv, (int, float)) else None
        metrics.append({"key": key, "name": label, "unit": unit, "description": description,
                        "baseline": lv, "candidate": rv, "delta": round(delta, 6) if delta is not None else None,
                        "change_percent": round(100 * delta / lv, 3) if delta is not None and lv else None})
    return {"decision": "pass" if all(c["passed"] for c in checks) else "fail", "reasons": [],
            "checks": checks, "metrics": metrics, "paired_episodes": paired,
            "scope": "Checks against explicit thresholds on these episodes; not statistical proof of improvement."}


IGNORED_ARTIFACT_DIRS = {"sdk", "kernel", "kernel_cwd", "private", "__pycache__", "node_modules", "_node"}


def artifact_kind(relative):
    """Authorize a single relative path without enumerating an experiment tree."""
    if any(part in IGNORED_ARTIFACT_DIRS or part == ".." for part in relative.parts):
        return None
    if relative.suffix in {".png", ".jpg", ".jpeg"} and "images" in relative.parts:
        return "image"
    if relative.suffix in {".mp4", ".webm"}:
        return "video"
    if re.fullmatch(r"agent\.jsonl(?:\.\d+)?", relative.name):
        return "trace"
    if relative.name in {"routing_manifest.json", "worker.log", "report.json", "preflight.json", "robot_result.json", "episode.json"}:
        return "record"
    return None


def resolve_artifact(root, relative, required_kind=None):
    target = contained_path(root, relative)
    path = Path(relative)
    if path.is_absolute() or any((root / Path(*path.parts[:index])).is_symlink() for index in range(1, len(path.parts) + 1)):
        raise LookupError("artifact not found")
    kind = artifact_kind(path)
    if not kind or (required_kind and kind != required_kind) or not target.is_file():
        raise LookupError("artifact not found")
    return target


def list_artifacts(root):
    result = []
    # Exclude sandbox copies, credentials, SDK source, and the model registry snapshot.
    ignored = IGNORED_ARTIFACT_DIRS
    paths = []
    for directory, children, files in os.walk(root, followlinks=False):
        children[:] = [name for name in children if name not in ignored and not (Path(directory) / name).is_symlink()]
        paths.extend(Path(directory) / name for name in files)
    for path in sorted(paths):
        relative = path.relative_to(root)
        kind = artifact_kind(relative)
        if not kind or not path.is_file() or path.is_symlink():
            continue
        if any(p in {"sdk", "kernel", "kernel_cwd", "private"} for p in relative.parts):
            continue
        # os.walk never follows links and every directory/file link is excluded
        # above. Resolving every ancestor for every image is very slow on WSL's
        # Windows filesystem; direct downloads still resolve and check the path.
        result.append({"path": relative.as_posix(), "size": path.stat().st_size, "kind": kind})
    return result


def discover_imports(roots):
    """Prune episode trees instead of scanning every copied SDK on a WSL mount."""
    result = []
    for directory, children, files in os.walk(roots, followlinks=False):
        children[:] = [name for name in children if name not in {"sdk", "kernel", "kernel_cwd", "private", "__pycache__"}
                       and not (Path(directory) / name).is_symlink()]
        if "routing_manifest.json" in files:
            path = Path(directory)
            count = len(list(path.glob("*/agentic/units/*.json")))
            if count:
                result.append({"relative_path": path.relative_to(roots).as_posix(), "episodes": count})
                children.clear()
    return sorted(result, key=lambda row: row["relative_path"])
