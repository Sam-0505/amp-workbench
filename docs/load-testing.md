# Workbench infrastructure load testing

This benchmark measures the real Workbench API and job orchestration on one laptop. It uses
synthetic archived records and replaces only the worker's external execution command. It does
not run AMP inference, a robot simulator, or a GPU workload, and makes no model requests.

## Recorded baseline: December 10, 2026

The [machine-readable results](results/load-test-2026-12-10.json) include unrounded values,
endpoint statistics, environment/package versions, workload settings and executed-source hashes.

| Concurrent users | Requests | Requests/s | p50 | p95 | p99 | Failures |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1,751 | 86.14 | 10 ms | 18 ms | 21 ms | 0 |
| 5 | 1,710 | 83.87 | 58 ms | 92 ms | 130 ms | 0 |
| 10 | 1,490 | 72.96 | 140 ms | 210 ms | 280 ms | 0 |

All three levels met the predeclared **project targets** of p95 HTTP latency at most 500 ms and
failure rate below 1%. These targets are engineering acceptance rules, not an industry SLO.
The run recorded 4,951 measured requests in total. Each level used five seconds of warmup,
followed by roughly 20 seconds of measurement; exact observed statistics windows are in the JSON.
Locust histograms round percentile values, so the displayed percentiles are not exact raw samples.

Higher concurrency did not improve throughput in this run. These measurements establish behavior
at the tested loads, not maximum capacity, horizontal scalability, or a sustained open-loop arrival
rate. Further profiling and repeated, longer tests are needed before claiming a bottleneck or SLO.

### Synthetic job burst

| Measurement | Observed result |
| --- | ---: |
| Unique submissions / idempotent replays | 10 / 10 |
| Persisted unique jobs / completed jobs | 10 / 10 |
| Duplicate executions / jobs without execution | 0 / 0 |
| Submission acceptance p95 | 267.14 ms |
| Queue wait p50 / p95 | 22.26 s / 47.00 s |
| Execution duration p50 / p95 | 4.87 s / 5.56 s |
| Drain time from first submission | 52.25 s |
| Completed synthetic jobs/minute | 11.48 |

The synthetic child process sleeps for 0.1 seconds, but the **measured execution duration includes
real source-fingerprint verification, database operations, process guardian startup, polling and
cleanup**. Do not quote 0.1 seconds as job execution time or 11.48 jobs/minute as robot throughput.
One serialized worker processes this burst, so queue wait grows while submissions remain fast.

The baseline ran in WSL2 with Python 3.11.17, Locust 2.48.0, 24 visible logical CPUs and 15.18 GiB
of visible RAM. Full CPU, database, Redis and package versions are recorded in the result. The
API, generator and worker shared the machine; code/artifacts were on the Windows-mounted workspace.
Local JSON tracing was enabled and OTLP export was disabled for this isolated run.

## Workload and isolation

Locust generates closed-loop HTTP clients with zero think time. Read weights are:

| Endpoint | Relative weight |
| --- | ---: |
| Experiment history, 100 records | 3 |
| Whole-database experiment statistics | 2 |
| One experiment's details | 2 |
| One experiment's events | 1 |
| Configurations | 1 |
| Catalog | 1 |

The database starts with 200 synthetic completed preflight records and one real configuration
snapshot. These fixtures are clearly labeled and contain no physical scores or model usage.
The read profile never submits jobs. The separate job burst uses ten concurrent submissions,
then repeats the same idempotency keys and verifies that only ten jobs execute.

Every run creates its own:

- API on `127.0.0.1:8766` and foreground Redis on `127.0.0.1:56380`.
- PostgreSQL schema named `wb_loadtest_<32 hexadecimal characters>` on the existing development server.
- Data directory under `.local/loadtests/<run-id>/service`, including its own execution lock.

The application API, database schema, Redis and saved results are not modified. The benchmark
refuses occupied ports. Its synthetic worker validates the exact schema, local server, Redis
address and data root before starting. Evaluation-mode jobs are rejected. Model credential
environment variables and OTLP exporter settings are omitted from benchmark child processes.

The real RQ worker still performs dispatch, atomic claiming, source verification, heartbeat,
execution locking, guardian ownership and lifecycle updates. Only `run_command` is replaced by
the synthetic subprocess. Linux fork inheritance applies that replacement to each RQ work horse.

## Reproduce

Prerequisites are the existing Workbench Python environment, local PostgreSQL on port 54329,
`redis-server`, and `uv` in WSL. The load generator uses a separate virtual environment and
[hash-locked requirements](../workbench/benchmarks/requirements.lock).

From PowerShell:

```powershell
.\scripts\benchmark-workbench.ps1
# Optional bounded parameters:
.\scripts\benchmark-workbench.ps1 -Users 1,5,10 -Seconds 20 -Jobs 10
```

Or in WSL:

```bash
bash scripts/benchmark-workbench.sh --users 1 5 10 --seconds 20 --jobs 10
```

The runner waits for isolated services to become ready and saves Locust CSV/HTML reports plus
`summary.json`, process logs, and source copies in ignored `.local/loadtests/<run-id>/`.
Statistics reset after all users spawn and a five-second warmup. The source manifest records
the Git commit, working-tree state and hashes before traffic starts. A dirty working tree is
explicitly recorded because a commit SHA alone does not identify uncommitted execution changes.

The recorded baseline captured its source files during execution, before later guard hardening;
the JSON documents those safety/reporting-only changes. No measured profile was rerun for them.

On success or failure, cleanup stops only subprocesses created by that runner and drops only its
validated schema. Artifacts remain for inspection. The recorded baseline also verified that its
schema was gone and both benchmark ports were free afterwards. Ordinary termination and bounded
timeouts are handled; an uncatchable host/process kill can require manual inspection of the run.

Run the harness safety/aggregation checks without generating traffic:

```bash
PYTHONPATH=workbench:src ~/.local/share/amp-workbench/venv/bin/python \
  -m pytest workbench/benchmarks/test_benchmark.py -q
```

Locust documents [headless execution](https://docs.locust.io/en/stable/running-without-web-ui.html)
and [CSV/HTML reports](https://docs.locust.io/en/stable/configuration.html). The reported throughput
is achieved by this workload on this machine; it is not a claim about model inference performance.
