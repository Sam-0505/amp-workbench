import csv
import pytest
from types import SimpleNamespace

from benchmarks.run import parse_stats, percentile
from benchmarks import worker


def test_csv_summary_preserves_failures_and_tail_percentiles(tmp_path):
    path = tmp_path / "stats.csv"
    columns = ["Name", "Request Count", "Failure Count", "Requests/s", "50%", "95%", "99%", "Average Response Time"]
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for name in ("GET /api/experiments", "Aggregated"):
            writer.writerow(dict(zip(columns, (name, "200", "2", "10", "20", "90", "200", "30.5"))))
    result = parse_stats(path)
    assert result["requests"] == 200
    assert result["failure_rate"] == 0.01
    assert result["p95_ms"] == 90
    assert result["p99_ms"] == 200
    assert len(result["endpoints"]) == 1


def test_queue_tail_uses_nearest_rank_and_does_not_invent_empty_measurements():
    assert percentile([1, 9, 3, 4], 0.95) == 9
    assert percentile([], 0.95) is None


def test_synthetic_executor_refuses_evaluations_before_starting_any_command():
    with pytest.raises(ValueError, match="preflight"):
        worker.synthetic_command(None, {}, {"mode": "evaluation"}, None)


def test_synthetic_worker_cannot_start_against_normal_application(monkeypatch):
    monkeypatch.delenv("WORKBENCH_BENCHMARK", raising=False)
    monkeypatch.setattr(worker.worker, "worker_main", lambda: pytest.fail("Production worker must not start"))
    with pytest.raises(RuntimeError, match="isolated"):
        worker.main()


def test_synthetic_worker_rejects_schema_name_hidden_in_unrelated_option(monkeypatch, tmp_path):
    monkeypatch.setenv("WORKBENCH_BENCHMARK", "1")
    settings = SimpleNamespace(root=tmp_path, data=tmp_path / ".local/loadtests/fixture/service",
        database_url="postgresql+psycopg://workbench@127.0.0.1:54329/amp_workbench?application_name=wb_loadtest_fake",
        redis_url="redis://127.0.0.1:56380/0")
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    monkeypatch.setattr(worker.worker, "worker_main", lambda: pytest.fail("Unsafe schema must not start a worker"))
    with pytest.raises(RuntimeError, match="isolated"):
        worker.main()


def test_synthetic_worker_accepts_only_the_full_isolated_schema_contract(monkeypatch, tmp_path):
    monkeypatch.setenv("WORKBENCH_BENCHMARK", "1")
    settings = SimpleNamespace(root=tmp_path, data=tmp_path / ".local/loadtests/fixture/service",
        database_url="postgresql+psycopg://workbench@127.0.0.1:54329/amp_workbench?options=-csearch_path%3Dwb_loadtest_" + "1" * 32,
        redis_url="redis://127.0.0.1:56380/0")
    calls = []
    monkeypatch.setattr(worker, "Settings", lambda: settings)
    monkeypatch.setattr(worker.worker, "worker_main", lambda: calls.append(True))
    monkeypatch.setattr(worker.worker, "run_command", worker.worker.run_command)
    worker.main()
    assert calls == [True]
    assert worker.worker.run_command is worker.synthetic_command
