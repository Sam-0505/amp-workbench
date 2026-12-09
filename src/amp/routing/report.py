"""Read AMP's native outcomes and telemetry, including failed-episode spending."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from amp.contracts.eval import outcome


def summarize(root: Path) -> dict:
    root = Path(root)
    records = list(root.glob("*/agentic/units/*.json"))
    if not records:
        raise ValueError(f"no AMP episode records under {root}")
    results = Counter()
    for record in records:
        result = outcome(json.loads(record.read_text()))
        results["unscored" if result is None else "success" if result else "failure"] += 1
    tiers = Counter()
    costs, unknown_costs, model_seconds, routing_seconds, ended_runs = 0.0, 0, 0.0, 0.0, 0
    wall_seconds = 0.0
    incomplete_trace = False
    input_tokens, output_tokens = 0, 0
    terminations = Counter()
    budget_events, api_error_events, tool_error_events = 0, 0, 0
    # Sum per-request usage, not just final totals: this includes unfinished agent processes.
    for path in root.glob("*/agentic/episodes/*/trace/agent.jsonl*"):
        if not path.name.removesuffix(".jsonl").split(".")[-1].isdigit() and path.name != "agent.jsonl":
            continue
        events = []
        for line in path.read_text().splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                incomplete_trace = True
                continue  # a still-running stream may have one incomplete final line
        # Legacy traces called a typed call-budget stop an API error. Preserve the original
        # data, but recognize that specific diagnostic when reporting old experiments.
        legacy_budget_stop = {}
        for event in events:
            data = event.get("data") or {}
            kind = event.get("kind")
            process = event.get("proc", "")
            if kind == "agent.run.begin":
                legacy_budget_stop[process] = False
            if kind in ("trace.overflow", "trace.dropped", "trace.rotated"):
                incomplete_trace = True
            if kind == "agent.budget.exhausted":
                budget_events += 1
            elif kind == "agent.llm.error":
                is_budget = str(data.get("error", "")).startswith("model-call limit (")
                legacy_budget_stop[process] = is_budget
                if not is_budget:
                    api_error_events += 1
            elif kind == "agent.tool.result" and data.get("is_error"):
                tool_error_events += 1
            if kind == "agent.routing.decision":
                tiers[data.get("tier", "unknown")] += 1
                routing_seconds += data.get("routing_s") or 0.0
            elif kind in ("agent.llm.usage", "agent.llm.retry"):
                usage = data if kind == "agent.llm.usage" else (data.get("usage") or {})
                input_tokens += usage.get("input_tokens") or 0
                output_tokens += usage.get("output_tokens") or 0
                cost = data.get("cost_usd")
                if cost is None:
                    unknown_costs += 1
                else:
                    costs += cost
                if kind == "agent.llm.usage":
                    model_seconds += data.get("latency_s") or 0.0
            elif kind == "agent.run.end":
                ended_runs += 1
                reason = data.get("end_reason") or "unknown"
                if reason == "api_error" and legacy_budget_stop.get(process):
                    reason = "model_call_limit"
                terminations[reason] += 1
                legacy_budget_stop[process] = False
                wall_seconds += (data.get("totals") or {}).get("wall_s") or 0.0
    scored = results["success"] + results["failure"]
    cost_complete = unknown_costs == 0 and ended_runs >= len(records) and not incomplete_trace
    return {"episodes": len(records), "scored": scored, "succeeded": results["success"],
            "unscored": results["unscored"],
            "success_rate": results["success"] / scored if scored else None,
            "known_cost_usd": round(costs, 6), "cost_complete": cost_complete,
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "termination_reasons": dict(terminations), "budget_exhaustion_events": budget_events,
            "api_error_events": api_error_events, "tool_error_events": tool_error_events,
            "unknown_cost_records": unknown_costs,
            "incomplete_trace": incomplete_trace,
            "cost_per_success_usd": costs / results["success"]
            if cost_complete and results["success"] else None,
            "model_seconds": round(model_seconds, 3), "routing_seconds": round(routing_seconds, 6),
            "completed_agent_wall_seconds": round(wall_seconds, 3),
            "routing_calls": dict(tiers),
            "strong_fraction": tiers["strong"] / sum(tiers.values()) if tiers else None}
