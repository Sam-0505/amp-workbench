# AMP Workbench

[![Workbench CI](https://github.com/Sam-0505/amp-workbench/actions/workflows/workbench.yml/badge.svg)](https://github.com/Sam-0505/amp-workbench/actions/workflows/workbench.yml)

**Reproducible evaluations and experiment infrastructure for LLM-controlled robots.**

AMP Workbench turns robot-agent experiments into versioned, queued jobs that can be inspected and compared from a React interface. It uses [Apple's AMP](https://github.com/apple-aiml-research/ml-amp) for robot execution, planning, agent tools, and physical task grading.

The engineering contribution is the system around that execution engine: durable submissions, worker lifecycle management, configuration provenance, controlled comparisons, and tracing across process boundaries.

[Setup guide](docs/workbench.md) · [Observability](docs/observability.md) · [Load testing](docs/load-testing.md) · [Original AMP setup](docs/quickstart.md)

## What you can do

- **Version an experiment:** save the model, architecture preset, budgets, original prompt fingerprint, execution-source fingerprint, and grader fingerprint in an immutable configuration.
- **Run it reliably:** submit through HTTP or a ROS 2 action, follow job events, cancel execution, and inspect interrupted or failed jobs.
- **Evaluate robot outcomes:** inspect physical success, task-level results, model requests, reported tokens, API/tool errors, native agent traces, and observation images.
- **Compare a change:** check two completed evaluations against explicit success-rate and token-use thresholds using matched tasks and starting states.
- **Understand execution time:** inspect queue wait, GPU-slot wait, AMP execution, model calls, and tools in the in-app Execution view. Jaeger remains available for advanced inspection.

The current task catalog includes lifting, stacking, restacking, relocation followed by stacking, and stacking while preserving a distractor cube. A configuration uses one fixed model for an evaluation.

## Engineering concepts

| Concept | How it is used |
| --- | --- |
| **Durable outbox** | PostgreSQL records the submission before Redis dispatch. Pending work remains discoverable when the broker is unavailable. |
| **Idempotency and concurrency control** | An idempotency key returns the same job for a repeated request. An atomic database claim and host file lock prevent concurrent execution of a job and serialize the local GPU slot. |
| **Leases and process ownership** | Heartbeats expose lost workers as interrupted jobs. A guardian watches its owning worker and cleans up the AMP/simulator process tree when that owner disappears. |
| **Experiment provenance** | Immutable snapshots and content fingerprints identify which model settings, prompt, execution source, and grader were used. Source changes invalidate saved executable configurations. |
| **Controlled evaluation** | Comparisons require complete scored records, matching task/episode coverage, matching initial-state fingerprints, and compatible grading provenance. |
| **Distributed tracing** | W3C trace context is persisted with the submission and restored by the worker, connecting HTTP requests to asynchronous AMP execution. |

A heartbeat expiry requires a fresh submission; it does not automatically replay a robot task. An idempotent submission is not a guarantee that external model requests execute exactly once.

## Robotics AI concepts

**Closed-loop reasoning** is inherited from AMP: the agent acts, observes the resulting state, and revises its next action. **Hierarchical action abstraction** is exposed through the original basic and assistive control interfaces. These provide a concrete experiment: compare direct motion commands with higher-level manipulation skills under the same model, budgets, tasks, and starting states.

The Workbench manages and evaluates these choices. It does not introduce a new learned robot policy or claim an architecture improvement without measured evaluations.

| Architecture preset | Original AMP harness | Available capabilities |
| --- | --- | --- |
| Basic control | `amp1_basic` | Direct trajectories, gripper commands, and full perception tools. |
| Assistive control | `amp1_assistive` | Basic control plus original grasp/place proposals and verified manipulation helpers. |
| Basic without perception tools | `amp1_basic_noperc` | Original overlay removes scene-model/object-editing tools and object metadata. RGB, depth, and calibration remain. |

The last preset also removes perceived-object obstacles from collision checks. It is not an RGB-only mode. All three presets have passed launch preflight; comparative physical-task results for these presets have not yet been established.

## Architecture

```mermaid
flowchart TD
    UI[React and TypeScript interface] --> API[FastAPI]
    ROS[ROS 2 evaluation action] --> API
    API --> DB[PostgreSQL: configurations and durable jobs]
    DB --> D[Dispatcher]
    D --> Q[Redis / RQ]
    Q --> W[Worker: atomic claim, GPU lock, process guardian]
    W --> AMP[Original AMP execution]
    AMP --> S[Robosuite simulator]
    AMP --> M[Model API]
    AMP --> R[Native records, traces and images]
    API -.-> O[OpenTelemetry: Execution view and Jaeger]
    W -.-> O
    AMP -.-> O
```

PostgreSQL is the source of truth for job state and normalized reports. Redis handles dispatch. The worker retains AMP's native artifacts and reads them into the Workbench report rather than replacing the physical graders.

| Layer | Stack |
| --- | --- |
| Interface | React, TypeScript, Vite |
| API and persistence | FastAPI, SQLAlchemy, PostgreSQL |
| Execution | Redis/RQ, Python subprocess guardian, one host execution slot |
| Robot evaluation | Original AMP, CaP-Gym/robosuite, optional ROS 2 bridge |
| Observability | OpenTelemetry SDK, OTLP, in-app trace view, local Jaeger, Prometheus-compatible metrics |
| Verification | pytest, Playwright/Edge, GitHub Actions |

## Start locally

The tested environment uses Windows with Ubuntu/WSL, Node.js 24, `uv`, PostgreSQL, Redis, and NVIDIA GPU support for simulation. AMP and its pinned simulator dependencies must be installed separately; the Workbench setup command installs the application dependencies, not the full robotics environment. Follow the [setup guide](docs/workbench.md) before launching evaluations.

```powershell
git clone https://github.com/Sam-0505/amp-workbench.git
cd amp-workbench

# Install the Workbench dependencies and build the interface.
.\scripts\workbench.ps1 setup

# Optional trace backend; start before the Workbench to enable OTLP export.
.\scripts\observability.ps1 start

# Start local PostgreSQL, Redis, the API and one worker.
.\scripts\workbench.ps1 start
```

Open [AMP Workbench](http://localhost:8765). API documentation is at [localhost:8765/docs](http://localhost:8765/docs), service metrics at [localhost:8765/metrics](http://localhost:8765/metrics), and the optional Jaeger viewer at [localhost:16686](http://localhost:16686).

No model key is needed to import existing records or run AMP preflight. Live evaluations use the configured model gateway and make model requests. Use [.env.example](.env.example) as the local credential template; `.env`, local run artifacts, and generated browser reports are excluded from Git.

A fresh checkout has no experiment history. Existing local runs can be imported through the interface.

## Run, inspect, compare

1. **Create a configuration.** Select a fixed model, architecture preset, request/output-token limits, and episode time budget.
2. **Queue a preflight.** AMP validates the launch manifest. This does not start a simulator, call a model, or measure robot success.
3. **Queue an evaluation.** Select tasks and episode indices. AMP executes and independently grades the robot outcomes.
4. **Inspect the run.** Use Overview for results, Execution for infrastructure timings, Episodes for observations, Timeline for job events, and Artifacts for original records.
5. **Compare two evaluations.** Match the task coverage and recorded starting states, then set acceptance thresholds. The result identifies regressions on those recorded episodes.

`completed` describes job completion, not universal robot-task success. An experiment can complete with failed robot tasks. Nested trace spans overlap; their durations are not an additive breakdown.

## Verified evidence

Local browser validation was recorded on December 6, 2026; backend and load-test harness checks were rerun on December 10:

| Evidence | Result | What it validates |
| --- | --- | --- |
| Backend and benchmark harness checks | **102 passed** with isolated PostgreSQL schemas | Job lifecycle, duplicate submissions, cancellation races, lease loss, process cleanup, artifact boundaries, provenance, comparisons, telemetry, and load-test safety/aggregation. |
| Browser checks | **21 passed** in Playwright/Edge | Desktop/mobile usability, launch choices, history, comparison races, trace loading/retry, and historical empty states. |
| Architecture integration | **3 presets passed queued AMP preflight** | Correct configuration-to-harness forwarding without model calls or simulator startup. |
| End-to-end tracing | **7 spans across API, worker, and AMP** | Real queued preflight correlated under one trace ID; local trace fallback was also checked. |

These **123 automated checks** are correctness and integration evidence, not a throughput or reliability SLA. [GitHub CI](https://github.com/Sam-0505/amp-workbench/actions/workflows/workbench.yml) runs backend and harness checks with PostgreSQL and builds the React/TypeScript interface.

One bounded live integration run physically succeeded at cube lifting: seven reported model requests, 117,573 reported tokens, and 45.6 seconds of agent execution. This confirms the queue-to-simulator integration on one episode; it does not establish general task accuracy or a speed improvement.

Infrastructure traffic and queue capacity are evaluated separately from robot quality. The [load-test protocol and results](docs/load-testing.md) use isolated services and simulated execution, so job-throughput measurements must not be described as GPU or model-inference throughput.

### Measured infrastructure workload

On December 10, 2026, an isolated metadata-API test used 200 synthetic archived jobs, one API process, and zero-think-time virtual clients. Each profile measured about 20 seconds after a five-second warmup.

| Concurrent clients | Measured requests | Requests/second | p95 latency | HTTP failures |
| --- | ---: | ---: | ---: | ---: |
| 1 | 1,751 | 86.14 | 18 ms | 0 |
| 5 | 1,710 | 83.87 | 92 ms | 0 |
| 10 | 1,490 | 72.96 | 210 ms | 0 |

A separate burst of **10 unique jobs plus 10 idempotent replays** produced **10 completed jobs and no duplicate executions**. Submission p95 was **267 ms**; queue-wait p95 was **47.00 seconds** with one worker. The burst drained in **52.25 seconds**, or **11.48 simulated jobs/minute**, including real fingerprint checks and process-guardian overhead around a synthetic subprocess.

These are short, co-located infrastructure measurements. Higher concurrency increased latency and did not improve achieved throughput. They do not establish maximum capacity, a production SLA, or robot/model execution speed. See the [recorded results and protocol](docs/results/load-test-2026-12-10.json).

## Checks and diagnostics

```powershell
# Backend checks; no paid model calls.
.\scripts\workbench.ps1 test

# Type-check and build the interface.
npm --prefix workbench/web run build

# Browser checks against the running local stack.
npm --prefix workbench/web run test:e2e
```

Some integration/browser checks need an installed AMP environment or existing recorded evaluations and skip when those prerequisites are absent. CI runs backend tests and the frontend build; full simulator and ROS runtime checks are local validations.

The [observability guide](docs/observability.md) includes a repeatable no-model-call smoke test through HTTP, PostgreSQL, Redis/RQ, AMP preflight, and Jaeger.

## Current scope

This is a local, single-user application with one simulator execution slot. Services bind to loopback, and the development PostgreSQL instance uses local trust authentication. Hosted authentication, multi-tenant isolation, cloud scheduling, and production load limits are not established.

Jaeger uses an in-memory store; restart clears its traces. The in-app Execution view can fall back to bounded local span files. Docker Compose is provided as an alternative but has not been validated on the development laptop. Reported token usage can omit usage not returned by failed provider requests; no dollar-cost estimates are inferred.

## Code ownership and attribution

| Added in this project | Reused from Apple AMP |
| --- | --- |
| Experiment API, React interface, durable lifecycle, worker integration, configuration snapshots, architecture selection, comparison checks, ROS control, operational tracing, and service metrics. | Agent loop, model clients, persistent Python environment, robot SDKs, manipulation skills, perception/planning components, simulator adapters, physical grading, and native artifact formats. |

AMP is described in [On Agentic Manipulation Policies](https://arxiv.org/abs/2611.09892). The original repository history, [citation](CITATION.cff), [license](LICENSE), [acknowledgements](ACKNOWLEDGEMENTS), and [reproduction documentation](docs/reproducing-the-paper.md) are retained. Refer to those files for upstream attribution and third-party terms.
