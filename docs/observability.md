# OpenTelemetry and local tracing

The workbench uses OpenTelemetry to connect an experiment's API submission, queue handoff,
worker execution and AMP stages. Physical success and agent behavior still come from AMP's
original evaluation records. Infrastructure traces explain where time went or execution failed.

## Start the trace viewer

On this laptop, run from PowerShell:

```powershell
.\scripts\workbench.ps1 setup
.\scripts\observability.ps1 start
```

Or from WSL:

```bash
bash scripts/observability.sh start
```

The first start downloads the official Jaeger **2.23.0** Linux binary into
`~/.local/share/amp-workbench/observability` and verifies the archive against its pinned SHA256
from the official release. Linux x86_64 and aarch64 are supported. No Docker or system service
installation is required. The process runs in the background; startup is idempotent and stop
checks its executable, command, working directory and process start time before signalling it.

Start writes a fixed local OTLP endpoint into ignored `.local/workbench/observability.env`.
Restart the workbench API and worker after enabling the viewer so they pick up the endpoint.
Finish or cancel active evaluations before restarting the worker.

Open an experiment in [AMP Workbench](http://localhost:8765) and choose **View execution** or the
**Execution** tab. This shows readable stage names, timing bars, summary durations and selectable
stage details. Model and simulator stages appear when they were recorded; preflight does not
invent those calls. Nested spans can overlap, so their durations are not an additive breakdown.

The view reads Jaeger and can fall back to bounded local span files when the viewer is offline
or its in-memory trace has expired. An unavailable trace is distinct from a run with no trace.
The advanced **Open in Jaeger** link remains available for raw trace inspection. Submit a
preflight to create a trace without model requests or simulator startup. Its raw viewer URL is:

```text
http://localhost:16686/trace/<trace-id>
```

Tracing does not upload prompts, images, tool arguments or API credentials. Span attributes
describe execution stages, identifiers, statuses and numeric usage. Existing AMP artifacts
remain the source for detailed agent inspection.

## Inspect the service

The native viewer exposes only loopback listeners:

| Address | Purpose |
| --- | --- |
| `127.0.0.1:16686` | Jaeger UI and query API |
| `127.0.0.1:4318/v1/traces` | OTLP HTTP trace ingestion |
| `127.0.0.1:4317` | OTLP gRPC ingestion, also used by Jaeger's internal traces |
| `127.0.0.1:16685` | Jaeger query gRPC |
| `127.0.0.1:8888/metrics` | Jaeger's own operational metrics |

The workbench's metrics endpoint is [localhost:8765/metrics](http://localhost:8765/metrics).
It is separate from Jaeger's own metrics. Prometheus can scrape it; installing Prometheus or
Grafana is not required for local trace inspection and is not part of this native setup.

| Workbench metric | Meaning |
| --- | --- |
| `workbench_http_server_duration_seconds` | API duration histogram, grouped by route template, method and status. |
| `workbench_http_server_requests_total` | Requests handled since this API process started. Scrapes are excluded. |
| `workbench_experiments` | Current durable job counts by status, mode and origin, including zero states. |
| `workbench_queue_oldest_age_seconds` | Age of the oldest queued job; zero for an empty queue. |
| `workbench_recorded_usage` | Persisted input/output tokens, model requests and API errors, separated by imported versus workbench origin. |
| `workbench_database_up` | Whether the database is reachable at scrape time. |

Usage metrics are gauges derived from stored reports, not live provider billing counters. Reports
may omit usage from failed requests; preflight has no model usage. Database-derived metrics survive
API restarts. Request counters and duration histograms reset with the API process. Experiment IDs,
run names, raw URLs, queries and prompts are never metric labels. A failed database collection
omits workload samples rather than reporting invented zero values; `workbench_database_up` is zero.

## What a trace contains

The API accepts W3C trace context and returns `X-Trace-ID`. A new experiment persists its submission
context in PostgreSQL before Redis dispatch; an idempotent replay retains the original context.
The worker restores it independently of RQ delivery metadata. Queue wait measures submission to
worker delivery; `workbench.gpu.wait` separately measures waiting for the local execution slot.

AMP emits spans for manipulation execution, simulator preparation, agent episodes, logical model
requests and tools. Model spans include provider-reported token usage and attempt counts, without
prompts or responses. One logical request may include provider transport retries. Infrastructure
errors record exception class only, not exception messages or stacks. Failure to create telemetry
files or export spans does not reject a submission or change an execution result.

New experiment Overview panels include **View execution**. Historical imports have no
operational trace; older saved configurations need recreation after AMP instrumentation changes.
The structured operational logs and local SDK JSON spans are in `.local/workbench/telemetry/`.
API/worker files rotate per process; these local debug files need an explicit retention policy
before long-running hosted use. Original AMP agent logs and artifacts keep their existing formats.

Repeat the real queue/export check with no model calls:

```bash
~/.local/share/amp-workbench/venv/bin/python workbench/telemetry_smoke.py
```

It creates a fresh configuration and a preflight, waits for completion, then checks Jaeger for
API, worker and AMP spans under the same trace ID. Evidence is saved to ignored
`.local/workbench/telemetry-verification.json`. This does not validate a live model or robot.

```powershell
.\scripts\observability.ps1 status
.\scripts\observability.ps1 stop
```

Equivalent WSL commands use `bash scripts/observability.sh status` and `stop`. Stop removes the
viewer environment file; restart the API and worker afterwards to stop exporting to that
endpoint. Viewer logs are in ignored `.local/workbench/jaeger.log`.

Jaeger uses an **in-memory store capped at 5,000 traces**. Restarting it clears its stored
traces. Local JSON span files retained by the workbench are independent of that memory store.
The native viewer is a development setup; durable shared storage, authentication and retention
policies would be needed for a hosted service.

For readiness checks use `GET http://127.0.0.1:16686/api/v3/services`. Jaeger 2.23 uses its v3
query API: retrieve one trace with `GET /api/v3/traces/<32-character-hex-trace-id>`.

## Upstream references

- [OpenTelemetry Python instrumentation](https://opentelemetry.io/docs/languages/python/instrumentation/)
- [Jaeger v2.23.0 release and checksum manifest](https://github.com/jaegertracing/jaeger/releases/tag/v2.23.0)
- [Jaeger configuration](https://www.jaegertracing.io/docs/2.23/deployment/configuration/)

The native installer pins the exact release and archive checksum. Upgrading it requires
reviewing both values and validating `workbench/observability/jaeger.yaml` with that release.
