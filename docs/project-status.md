# Project status and handoff

Last updated: December 10, 2026.

## Purpose and current direction

AMP Workbench is a local application for running, inspecting, and comparing LLM-controlled
robot evaluations. The user is targeting ML engineering roles. Most new code currently serves
backend operations and evaluation infrastructure; the robot intelligence comes from Apple AMP.

The user wants a stronger model-facing contribution. Context/input-budget optimization was
discussed as a possible next experiment, but implementation has not been selected. Do not describe
that proposal as an existing feature or a measured improvement.

## Decisions to preserve

- Reuse AMP's original agent, persistent Python environment, tools, skills, planner, and graders.
- Keep one fixed model per Workbench configuration. The user excluded the earlier model router
  from this project's description and results. Routing experiments remain historical code and
  documentation; their benchmark numbers were removed from the README.
- The three architecture presets reuse original AMP harnesses. Their launch integration is
  verified; a controlled physical comparison of those presets has not yet been completed.
- Separate job completion from robot success. A completed evaluation can contain failed tasks.
- Compare runs only when coverage, initial simulator states, and grading provenance are compatible.
- Keep model usage as reported tokens and requests. Gateway prices are unknown, so do not infer
  dollar savings. Failed requests can have usage the provider did not return.
- Existing model access uses the TAMU gateway and the ignored `.env`; provider-named models do
  not require separate first-party keys in this setup. Verify gateway support before proposing
  provider-specific caching, reasoning controls, or inference-server optimizations.
- Semantic agent metrics and automatic reference-dataset generation were deferred. Tool precision
  and recall need acceptable-action definitions; they are not current Workbench metrics.
- The preferred trace interface is the Workbench Execution tab. Jaeger is an advanced option.
- The README uses the [Writing Clearly and Concisely skill](https://github.com/obra/the-elements-of-style/blob/main/skills/writing-clearly-and-concisely/SKILL.md).
  Preserve its direct style, concrete claims, and clear AMP attribution.

## Implemented

- FastAPI experiment API; PostgreSQL configuration, lifecycle, event, and report storage.
- A database-backed dispatch outbox, Redis/RQ worker, atomic claims, and a host execution lock.
- Idempotent submissions, queued/running cancellation, worker heartbeats, and interrupted status.
- A process guardian that cleans up owned AMP and simulator descendants when the worker disappears.
  Interrupted robot work is not automatically replayed.
- Immutable configuration snapshots with model/registry settings, budgets, original prompt and
  execution fingerprints, and grading provenance.
- React/TypeScript interface for configurations, launch, history, details, artifacts, and comparisons.
  History supports pagination and deep links beyond the first page.
- Outcome and usage comparisons with explicit thresholds, detailed diagnostics, and configuration
  differences. These are checks on observed episodes, not statistical proof of superiority.
- ROS 2 control through the same Workbench API, with progress and cancellation.
- OpenTelemetry across HTTP submission, queue wait, worker execution, and AMP. AMP hooks cover
  simulator preparation, episodes, logical model requests, and tools.
- Readable Execution view with stage selection, mobile layouts, and bounded local trace fallback.
  New runs have trace IDs; historical imports do not acquire operational traces retrospectively.
- Prometheus-compatible service metrics and a native local Jaeger viewer.
- An isolated Locust benchmark with synthetic archived records and a synthetic execution subprocess.

### Architecture presets

| Preset | Original harness | Meaning |
| --- | --- | --- |
| `basic_full` | `amp1_basic` | Direct trajectories and gripper commands with full perception tools. |
| `assistive_full` | `amp1_assistive` | Adds AMP's grasp/place proposals and verified helpers. |
| `basic_no_perception` | `amp1_basic_noperc` | Removes scene-model/object-editing tools and object metadata. RGB, depth, and calibration remain. |

The last preset also removes perceived-object obstacles from collision checks. It is not RGB-only.
Generated overlay caches are excluded from execution fingerprints. Changing actual AMP execution
source invalidates old executable configurations; create a fresh configuration for the new source.

## Verified evidence

- December 10: **102 backend and load-harness checks passed**, with isolated PostgreSQL schemas.
- December 6: **21 Playwright/Edge checks passed**, including desktop/mobile layouts, comparison
  races, pagination, trace retry, historical empty states, and queued preflight.
- All three presets completed queued original-AMP preflight without simulator or model execution.
- A real queued preflight produced **seven correlated spans across API, worker, and AMP**.
  Local-file trace fallback was checked against the same real trace.
- A ROS action completed through HTTP, PostgreSQL, Redis/RQ, and original AMP preflight.
- One bounded live cube-lifting integration succeeded: seven reported model requests,
  117,573 reported tokens, and 45.6 seconds of agent execution. This is one integration episode.
- [GitHub CI for the last functional change](https://github.com/Sam-0505/amp-workbench/actions/runs/48482215269)
  passed. CI runs backend/harness checks and the frontend build; environment-dependent cases can skip.

### Infrastructure load baseline

See [the protocol](load-testing.md) and [machine-readable results](results/load-test-2026-12-10.json).
The December 10 test used 200 synthetic archived jobs, one API process, zero-think-time clients,
five seconds of warmup, and about 20 seconds of measurement per profile.

| Concurrent clients | Measured requests | Requests/second | p95 latency | HTTP failures |
| --- | ---: | ---: | ---: | ---: |
| 1 | 1,751 | 86.14 | 18 ms | 0 |
| 5 | 1,710 | 83.87 | 92 ms | 0 |
| 10 | 1,490 | 72.96 | 210 ms | 0 |

Ten unique submissions plus ten idempotent replays yielded ten completed synthetic jobs and no
duplicate executions. Acceptance p95 was 267 ms; queue-wait p95 was 47.00 seconds. The burst drained
in 52.25 seconds, or 11.48 synthetic jobs/minute, including fingerprint and guardian overhead.

These are short, co-located metadata and orchestration measurements. Higher concurrency reduced
achieved throughput. They establish neither maximum capacity nor model/GPU/robot throughput.
The benchmark made no model calls, used no GPU, and cleaned up its own processes and schema.

## Local environment and commands

The validated setup uses Windows Node.js 24 and Ubuntu/WSL for services and robotics execution.
Python environments live in the WSL Linux home directory; source lives in the Windows workspace.

| Component | WSL location or address |
| --- | --- |
| Workbench Python 3.11 | `~/.local/share/amp-workbench/venv/bin/python` |
| AMP Python 3.11 | `~/.local/share/amp-routing/venv/bin/python` |
| Simulator Python 3.10 | `~/.local/share/amp-routing/robosuite-venv/bin/python` |
| API / docs / metrics | `http://localhost:8765`, `/docs`, `/metrics` |
| Local PostgreSQL / Redis | `127.0.0.1:54329` / `127.0.0.1:56379` |
| Optional Jaeger | `http://localhost:16686` |

```powershell
.\scripts\workbench.ps1 setup
.\scripts\observability.ps1 start
.\scripts\workbench.ps1 start
```

Startup reuses running owned services. Stop the Workbench with `.\scripts\workbench.ps1 stop`;
stop Jaeger separately with `.\scripts\observability.ps1 stop`. Check active jobs before restarting
workers. Setup installs application dependencies; AMP and simulator setup remain separate.

Full backend and harness verification, in WSL from the repository root:

```bash
PYTHONPATH=workbench:src \
WORKBENCH_TEST_DATABASE_URL=postgresql+psycopg://workbench@127.0.0.1:54329/amp_workbench \
~/.local/share/amp-workbench/venv/bin/python -m pytest \
  workbench/tests workbench/benchmarks/test_benchmark.py -q
```

```powershell
npm --prefix workbench/web run build
npm --prefix workbench/web run test:e2e
.\scripts\benchmark-workbench.ps1
```

Browser checks need the running app and, for some cases, recorded evaluations. They create
preflight records without model calls. The infrastructure benchmark uses its own API on 8766,
Redis on 56380, `wb_loadtest_<uuid>` PostgreSQL schema, and `.local/loadtests/<run>/service` data.
`WORKBENCH_DATA_DIR` keeps its lock and artifacts separate from the normal application.

## Repository and evidence locations

- Private repository: [Sam-0505/amp-workbench](https://github.com/Sam-0505/amp-workbench), remote `origin`, branch `main`.
- Original Apple repository: [apple-aiml-research/ml-amp](https://github.com/apple-aiml-research/ml-amp), remote `upstream`.
- Functional reference: `a6e962a` added the load benchmark; `c2853a5` rewrote the README.
- Walkthrough video (December 10, 2026): `docs/media/amp-workbench-walkthrough.mp4` with its poster and an
  880-pixel silent GIF beside it. The README shows the GIF inline and links it to the MP4. It is 32.5 seconds, made with the `/brag` plugin and Hyperframes; the working
  files are in the ignored `brag-output/`. Its passing-comparison scene shows two imported fixed-model
  runs on the Development split (GPT-4.1 baseline, GPT-5.4 candidate, two paired episodes, 100% success
  on both, 336,644 vs 308,960 reported tokens), read from the comparison API. They come from the earlier
  routing benchmark work and demonstrate how the comparison view reads. They are not a Workbench
  performance result. The video does not name Apple AMP; the README, `LICENSE`, `ACKNOWLEDGEMENTS`, and
  `CITATION.cff` still do. The music is CC BY 4.0 (Sascha Ende, ende.app) and is credited in the README.
- `README.md` is the entry point; `docs/workbench.md`, `docs/observability.md`, and
  `docs/load-testing.md` hold operational details.
- `.local/workbench/` contains local services' logs and verification files. Raw load-test
  CSV/HTML/logs and executed-source copies remain under `.local/loadtests/20261210T041536Z-841fdf9b/`.
- Raw robot runs, reports, local credentials, caches, environments, and browser outputs are excluded
  from Git. A fresh clone has no user experiment history or model credentials.
- Git uses the existing Git Credential Manager account. Keep credential values out of tool output.

## Limits and next phase

The app is single-user, uses one execution slot, and binds services to loopback. PostgreSQL uses
development trust authentication. Hosted authentication, multi-tenant isolation, cloud scheduling,
and production retention policies are unfinished. Docker Compose is prepared but unverified locally.
Jaeger's in-memory storage clears on restart; local trace files provide a bounded fallback.

The unresolved product question is a model-facing ML engineering contribution. A controlled
context/input-budget experiment is one discussed option: reuse AMP's context machinery, keep the
same model, harness, tasks, and initial states, then measure task success, requests, tokens, and
latency. No implementation or improvement has been established. A future request should settle
that experiment's scope before treating it as planned work.
