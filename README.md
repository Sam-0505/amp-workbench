# AMP Workbench

[![Workbench CI](https://github.com/Sam-0505/amp-workbench/actions/workflows/workbench.yml/badge.svg)](https://github.com/Sam-0505/amp-workbench/actions/workflows/workbench.yml)

**Run, inspect, and compare robot agent evaluations.**

AMP Workbench runs LLM-controlled robot evaluations as versioned, queued experiments. Select a model and control interface, inspect the results, and compare runs from matched starting conditions.

[Apple's AMP](https://github.com/apple-aiml-research/ml-amp) supplies the agent loop, model clients, persistent Python environment, robot skills, planning, and physical graders. Workbench adds the experiment API and interface, durable jobs, configuration records, comparison checks, and execution tracing.

[Setup](docs/workbench.md) · [Observability](docs/observability.md) · [Load-test results](docs/load-testing.md)

Development decisions, environment details, and unfinished work are in the [project handoff](docs/project-status.md).

## Walkthrough

[![AMP Workbench walkthrough](docs/media/amp-workbench-walkthrough.gif)](docs/media/amp-workbench-walkthrough.mp4)

Select the animation for the full-resolution video with sound. It is a 33-second walkthrough of configuration snapshots, execution tracing, and run comparison, including a comparison the Workbench blocks because the starting scenes differ. The passing comparison uses two imported evaluation runs with two paired episodes. It shows how the checks and metrics read, not a performance result.

Music: Sascha Ende, ende.app ([CC BY 4.0](https://ende.app/en/standard-license)).

## Run an experiment

1. **Save a configuration.** Select one fixed model, an architecture preset, and request, token, and time limits.
2. **Run a preflight.** AMP validates the launch configuration without starting the simulator or calling a model.
3. **Run an evaluation.** Select tasks and episode indices. AMP executes the task and grades the physical outcome.
4. **Inspect the result.** Review success, model usage, errors, observations, original artifacts, and execution timings.
5. **Compare two versions.** Use the same task coverage and recorded initial states, then apply success-rate and token-use thresholds.

The task catalog covers lifting, stacking, restacking, relocation followed by stacking, and stacking while preserving a distractor cube. A completed job can contain failed robot tasks; its report records those outcomes separately.

## What the Workbench adds

| Problem | Implementation |
| --- | --- |
| Queue downtime can lose a submission | PostgreSQL records jobs before Redis dispatch; the dispatcher picks up pending work when the broker returns. |
| Retried requests can create duplicate work | Idempotency keys return the original job. Atomic database claims and a host file lock control execution. |
| Worker failures can leave simulators running | Heartbeats identify interrupted jobs; a process guardian cleans up AMP and simulator descendants. Interrupted jobs require a fresh submission. |
| Results can become detached from their configuration | Immutable snapshots record model settings, budgets, and prompt, source, and grader fingerprints. Source changes invalidate saved launch configurations. |
| Different starting scenes can distort a comparison | Comparison checks require complete scored records, matching tasks and episode indices, matching initial-state fingerprints, and compatible graders. |
| A slow experiment can be hard to diagnose | OpenTelemetry connects submission, queue wait, worker execution, and AMP under one trace ID. The Execution view shows stage timings and errors. |

React, TypeScript, and Vite provide the interface. FastAPI and SQLAlchemy manage PostgreSQL records; Redis/RQ dispatches jobs. Optional ROS 2 actions control evaluations through the same API.

```mermaid
flowchart TD
    UI[React interface / ROS 2 action] --> API[FastAPI]
    API --> DB[PostgreSQL: configurations and durable jobs]
    DB --> D[Dispatcher]
    D --> Q[Redis / RQ]
    Q --> W[Worker and process guardian]
    W --> AMP[Original AMP]
    AMP --> S[Simulator and model API]
    AMP --> R[Native records, traces and images]
    API -.-> O[OpenTelemetry: Execution view / Jaeger]
    W -.-> O
    AMP -.-> O
```

## Compare control interfaces

Three presets expose AMP's original capabilities:

| Preset | AMP harness | Control interface |
| --- | --- | --- |
| Basic | `amp1_basic` | Direct trajectories, gripper commands, and full perception tools. |
| Assistive | `amp1_assistive` | Basic control plus grasp/place proposals and verified manipulation helpers. |
| Basic without perception tools | `amp1_basic_noperc` | Removes scene-model/object-editing tools and object metadata; retains RGB, depth, and calibration. |

The third preset also removes perceived-object obstacles from collision checks. All three passed queued preflight; physical comparisons remain to be measured. AMP provides the closed-loop agent and action abstractions; Workbench evaluates their use.

## Start locally

Prerequisites are Windows with Node.js 24, and Ubuntu/WSL with `uv`, PostgreSQL, Redis, and AMP. Live evaluations also need NVIDIA GPU support and AMP's pinned simulator dependencies. Follow the [setup guide](docs/workbench.md); the command below installs Workbench dependencies and builds the interface.

```powershell
git clone https://github.com/Sam-0505/amp-workbench.git
cd amp-workbench

.\scripts\workbench.ps1 setup
.\scripts\observability.ps1 start  # Optional Jaeger backend
.\scripts\workbench.ps1 start
```

Open [Workbench](http://localhost:8765), [API docs](http://localhost:8765/docs), or [service metrics](http://localhost:8765/metrics). Jaeger runs at [localhost:16686](http://localhost:16686); the interface also includes an Execution view with a fallback to local trace files.

A fresh checkout starts with empty history. Import AMP records or create a configuration. Preflight needs AMP but no model key. For live evaluations, configure the gateway in a local `.env` using [.env.example](.env.example). Git excludes `.env` and local run artifacts.

## Measured results

### Correctness and integration

- **102 backend and benchmark-harness checks passed** with isolated PostgreSQL schemas on December 10, 2026.
- **21 Playwright/Edge checks passed** on December 6, covering desktop/mobile workflows, comparisons, history, and trace loading and retry.
- **Three presets passed queued AMP preflight**, and a real preflight produced **seven correlated spans** across the API, worker, and AMP.

[GitHub CI](https://github.com/Sam-0505/amp-workbench/actions/workflows/workbench.yml) runs backend and harness checks and builds the interface. The [validation record](docs/workbench.md#local-validation-december-6-2026) covers simulator and ROS checks.

### Infrastructure load

The December 10 benchmark used one API process, 200 synthetic archived jobs, and virtual clients with zero think time. Each profile measured about 20 seconds after a five-second warmup.

| Concurrent clients | Requests | Requests/second | p95 latency | HTTP failures |
| --- | ---: | ---: | ---: | ---: |
| 1 | 1,751 | 86.14 | 18 ms | 0 |
| 5 | 1,710 | 83.87 | 92 ms | 0 |
| 10 | 1,490 | 72.96 | 210 ms | 0 |

A separate burst of **10 unique submissions and 10 idempotent replays** produced **10 completed jobs and zero duplicate executions**. Submission p95 was **267 ms**. With one worker, queue-wait p95 reached **47.00 seconds** and the burst drained in **52.25 seconds**: **11.48 simulated jobs/minute**, including real fingerprint checks and process-guardian overhead.

These short tests measured metadata traffic and simulated execution on one shared machine. Throughput fell as concurrency increased. They establish behavior at the tested loads, not maximum capacity or robot/model performance. See the [protocol](docs/load-testing.md) and [recorded results](docs/results/load-test-2026-12-10.json).

## Checks

```powershell
.\scripts\workbench.ps1 test
npm --prefix workbench/web run build
npm --prefix workbench/web run test:e2e
```

Browser checks require the running stack. Integration checks skip when required AMP environments or records are absent. See the [load-test guide](docs/load-testing.md) for harness checks and traffic tests, and the [observability guide](docs/observability.md) for a preflight trace smoke test.

## Scope and attribution

This is a local, single-user evaluation application with one execution slot. Services bind to loopback, and PostgreSQL uses development trust authentication. Hosted authentication and cloud scheduling remain future work. Jaeger stores traces in memory; restarting it clears them. Docker Compose files are provided but remain unverified on the development laptop.

The project contributes experiment infrastructure and evaluation controls. Robot intelligence comes from AMP. Its [paper](https://arxiv.org/abs/2611.09892), [original setup](docs/quickstart.md), and [reproduction instructions](docs/reproducing-the-paper.md) describe that work. The original Git history, [citation](CITATION.cff), [license](LICENSE), and [acknowledgements](ACKNOWLEDGEMENTS) are retained.
