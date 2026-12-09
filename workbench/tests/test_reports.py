from copy import deepcopy
from types import SimpleNamespace

import pytest

from amp_workbench.reports import build_report, compare_reports
from amp_workbench.schemas import ComparisonInput


def rules(**kwargs):
    return ComparisonInput(baseline_id="a", candidate_id="b", **kwargs)


def run(report, **kwargs):
    return SimpleNamespace(mode="evaluation", status="completed", report=report, **kwargs)


def test_report_reuses_original_scores_and_usage_without_inventing_cost(native_run):
    report = build_report(native_run(tasks=("cube_stack", "cube_restack"), rows=[
        {"task": "cube_stack", "episode": 0, "success": True},
        {"task": "cube_restack", "episode": 0, "success": False},
    ]))
    summary = report["summary"]
    assert summary["episodes"] == summary["scored"] == 2
    assert summary["succeeded"] == 1
    assert summary["success_rate"] == 0.5
    assert summary["total_tokens"] == 240
    assert summary["model_requests"] == 2
    assert summary["cost_complete"] is False
    assert summary["cost_per_success_usd"] is None
    assert report["tasks"]["cube_restack"]["succeeded"] == 0


@pytest.mark.parametrize("status", ["lost", "attempt_error"])
def test_original_final_failure_status_is_consistent_in_episode_and_summary(native_run, status):
    report = build_report(native_run(rows=[{"task": "cube_stack", "episode": 0, "success": None, "status": status}]))
    assert report["summary"]["scored"] == 1
    assert report["summary"]["unscored"] == 0
    assert report["summary"]["success_rate"] == 0
    assert report["episodes"][0]["success"] is False
    assert report["episodes"][0]["status"] == status
    assert report["tasks"]["cube_stack"]["succeeded"] == 0


def test_matching_runs_pass_explicit_checks(native_run):
    report = build_report(native_run())
    comparison = compare_reports(run(report), run(deepcopy(report)), rules())
    assert comparison["decision"] == "pass"
    assert len(comparison["checks"]) == 3
    assert comparison["paired_episodes"] == [{"task": "cube_stack", "episode": 0, "baseline_success": True, "candidate_success": True}]


def test_detailed_metrics_show_recorded_changes_without_changing_acceptance(native_run):
    baseline = build_report(native_run())
    candidate = deepcopy(baseline)
    candidate["summary"].update(completed_agent_wall_seconds=7.5, model_requests=2,
                                input_tokens=110, output_tokens=25, model_seconds=2, tool_error_events=2)
    result = compare_reports(run(baseline), run(candidate), rules())
    metrics = {row["key"]: row for row in result["metrics"]}
    assert result["decision"] == "pass"
    assert len(result["checks"]) == 3
    assert metrics["completed_agent_wall_seconds"]["baseline"] == 5
    assert metrics["completed_agent_wall_seconds"]["candidate"] == 7.5
    assert metrics["completed_agent_wall_seconds"]["delta"] == 2.5
    assert metrics["completed_agent_wall_seconds"]["change_percent"] == 50
    assert metrics["tool_error_events"]["baseline"] == 0
    assert metrics["tool_error_events"]["candidate"] == 2
    assert metrics["tool_error_events"]["change_percent"] is None
    assert metrics["model_requests"]["delta"] == 1


def test_unrecorded_detailed_metrics_are_not_invented_as_zero(native_run):
    baseline = build_report(native_run())
    baseline["summary"].pop("model_seconds")
    result = compare_reports(run(baseline), run(deepcopy(baseline)), rules())
    metric = next(row for row in result["metrics"] if row["key"] == "model_seconds")
    assert metric["baseline"] is None and metric["candidate"] is None
    assert metric["delta"] is None and metric["change_percent"] is None


@pytest.mark.parametrize("change,reason", [
    (lambda r: r["episodes"].append(deepcopy(r["episodes"][0])), "coverage"),
    (lambda r: r["episodes"][0].update(task="cube_restack"), "coverage"),
    (lambda r: r["episodes"][0].update(episode=1), "coverage"),
    (lambda r: r["episodes"][0].update(initial_fingerprint="different-state"), "states"),
    (lambda r: r["episodes"][0].update(initial_fingerprint=None), "states"),
    (lambda r: r["summary"].update(unscored=1), "Unscored"),
    (lambda r: r["summary"].update(incomplete_trace=True), "Incomplete"),
    (lambda r: r["summary"].update(trace_complete=False), "Incomplete"),
])
def test_unfair_or_incomplete_comparisons_are_blocked(native_run, change, reason):
    original = build_report(native_run())
    changed = deepcopy(original)
    change(changed)
    result = compare_reports(run(original), run(changed), rules())
    assert result["decision"] == "blocked"
    assert any(reason in message for message in result["reasons"])


def test_preflight_cannot_be_presented_as_robot_evaluation(native_run):
    report = build_report(native_run())
    candidate = run(report)
    candidate.mode = "preflight"
    result = compare_reports(run(report), candidate, rules())
    assert result["decision"] == "blocked"
    assert result["checks"] == []


def test_success_regression_and_token_increase_fail_independent_checks(native_run):
    baseline = build_report(native_run())
    candidate = deepcopy(baseline)
    candidate["summary"].update(success_rate=0, total_tokens=1000, api_error_events=1)
    candidate["episodes"][0]["success"] = False
    result = compare_reports(run(baseline), run(candidate), rules())
    assert result["decision"] == "fail"
    assert all(check["passed"] is False for check in result["checks"])
