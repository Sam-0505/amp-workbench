# AMP Workbench

A local ML engineering application for versioning agent configurations, running reproducible
robot evaluations, inspecting failures, and comparing model or architecture changes. Original AMP executes
episodes and grades robot outcomes. The workbench manages experiments around that engine.

## Run on this laptop

The project uses Windows Node.js for the React build, and Ubuntu/WSL for the Python API,
PostgreSQL, Redis/RQ, and the existing AMP/GPU environments. No model key is needed to import
existing results or run preflight. Evaluation mode uses the TAMU credentials already in the
ignored project `.env`; credentials are loaded only in AMP's execution subprocess.

```powershell
# Install locked workbench dependencies and build the interface.
.\scripts\workbench.ps1 setup
# Start isolated local PostgreSQL, Redis, API and one worker.
.\scripts\workbench.ps1 start
```

Open <http://localhost:8765>. API documentation is at <http://localhost:8765/docs>.

```powershell
.\scripts\workbench.ps1 test
.\scripts\workbench.ps1 stop
```

Start is idempotent. Stop checks process identity before signalling owned application processes.
The PostgreSQL data and Redis append-only log live under
`~/.local/share/amp-workbench` in WSL. Workbench run artifacts and application logs live in
the ignored project `.local/workbench` directory. Existing `runs/` records remain in place.
Fresh machines need PostgreSQL and Redis installed in Ubuntu, plus `uv`, Node.js 24, and the
existing AMP simulator setup described in [adaptive-routing.md](adaptive-routing.md):

```bash
sudo apt-get update
sudo apt-get install --no-install-recommends postgresql redis-server
```

Development service ports are API `8765`, PostgreSQL `54329`, and Redis `56379`, bound to
loopback. The isolated development PostgreSQL cluster uses role `workbench` and local trust
authentication. This is a single-user local application; hosted authentication and deployment
are outside this version.

## First workflow

1. Create a configuration: select an architecture preset and GPT-4.1, GPT-5.4, or Claude Sonnet 4.6, then set request,
   output-token, and episode-time limits. A configuration is immutable. Original AMP's prompt,
   harness, execution-source digest, registry snapshot and limits are recorded with it.
2. Submit a **preflight** experiment. This invokes AMP's manipulation command with `--dry-run`:
   it validates the launch manifest but does not start a simulator, call a model, or check robot
   performance. It is not a GPU/credential/connectivity test.
3. Submit an **evaluation** with selected tasks and reset indices. This starts the original
   AMP harness, simulator and native task graders. It makes live model requests.
4. Inspect job events, per-episode physical outcomes, tool/API errors, reported tokens,
   model requests, original traces, and saved scene images. Video playback is supported when
   a run has a video; the historical cube runs contain images, not recorded videos.
5. Compare two completed evaluations with matching task/episode coverage and recorded initial
   states. Choose success-rate-drop and token-increase thresholds. Results are explicit
   engineering checks on those episodes, not a statistical claim of model superiority.
   The detailed metrics table also compares agent/model time, model requests, input/output
   tokens, tool errors and budget stops, with candidate-minus-baseline changes. Recorded model
   identities are shown alongside user-entered names; renaming a run does not change its model.

`completed` means the job delivered all expected scored records. It does **not** mean every
robot task passed. A cleanly completed evaluation may report zero physical successes.
Preflight jobs have no physical scores and cannot pass a model comparison.

## Architecture presets

The configuration form offers three combinations built from AMP's original harnesses:

| Preset | Original AMP harness | What changes |
| --- | --- | --- |
| Basic control | `amp1_basic` | Direct trajectories and gripper commands; full perception tools. |
| Assistive control | `amp1_assistive` | Adds AMP's grasp/place proposals, planning and verified manipulation helpers. This was the previous default. |
| Basic control without perception tools | `amp1_basic_noperc` | Uses AMP's original `noperc` overlay to block scene-model/object-editing routes and remove object metadata. |

The last preset retains RGB, depth and calibration; it is not RGB-only mode. Collision checks
also stop considering perceived-object obstacles. We do not offer assistive control with that
overlay because its manipulation helpers depend on perception.

Each immutable snapshot records the selected architecture, original harness, source fingerprint
and grader fingerprint. AMP materializes the overlay through its own registry. Generated harness
caches do not count as source edits. Configurations created before this launcher update must be
recreated to run the current source; their historical results remain available.

For a controlled experiment, save two configurations with the same model and budgets but different
presets, then evaluate the same tasks and episode indices. The comparison shows which settings
changed. Cross-harness comparisons require supported presets and matching recorded grader
fingerprints, as well as the existing checks on tasks and initial states. Historical results
without grader provenance cannot be used for cross-harness comparisons.

These presets provide a search space for architecture experiments, not an automatic optimizer.
The workbench does not yet search configurations, tune prompts, or select a Pareto frontier.
Persistent memory, extra camera views and semantic reference-dataset metrics remain future work.

## Import existing evaluations

The Import dialog discovers original AMP run directories beneath `runs/`. Import reads
the original report, units, manifests and traces without creating model requests or copying
the simulator artifacts. Reimporting the same recorded run returns the same experiment.
Imported configurations are historical, read-only records; create a new configuration to
launch work against the current execution code.

For the existing 36-episode experiment, import each split/arm directory, for example:

```bash
bash scripts/workbench.sh import \
  --path cube-variants-v1/heldout_tasks/cheap --name 'Held-out tasks · GPT-4.1'
```

The historical `cheap` arm here is GPT-4.1, `strong` is GPT-5.4, and `staged` is the previous
router. The application does not infer dollar cost from token counts; TAMU pricing is unknown.
Reported usage can omit usage not returned by a failed provider request.

## Architecture and ownership

```text
React interface / ROS 2 action
             |
          FastAPI
             |
 PostgreSQL experiment record (durable pending work)
             |
       dispatcher -> Redis/RQ
                         |
                    one GPU worker
                         |
                 process guardian
                         |
            original AMP -> simulator + model API
                         |
              records, traces, images
```

The outer queue schedules user-submitted experiments. AMP continues to schedule and execute
the episodes inside each experiment. We retain its harness, robot SDK, sandbox, planner and
physical graders. The workbench adds API contracts, immutable configuration snapshots,
persistent lifecycle state, worker integration, reporting, comparison, and a user interface.

Important execution behavior:

- A submission is committed before dispatch. Redis downtime leaves work pending in PostgreSQL.
  Dispatch resumes when the broker recovers; there is no transaction spanning Redis and SQL.
- `Idempotency-Key` makes retrying the same submission return one experiment; reuse with a
  different payload returns HTTP 409. RQ delivery may repeat; an atomic database claim and
  a host file lock prevent concurrent execution of the same job and serialize local AMP runs.
- Cancellation covers queued and running jobs. The worker stops only its owned process tree.
  A guardian watches a pipe owned by the worker and cleans up AMP if the worker disappears;
  Linux subreaping captures orphan simulator descendants.
- Worker heartbeat loss becomes `interrupted`; jobs are never automatically replayed.
  A retry is a new experiment with a fresh simulator reset, not continuation of a live session.
- Source changes invalidate a saved executable configuration. The digest identifies working-tree
  execution contents, even when changes are not committed. Create another configuration after
  changing AMP code; a fingerprint is provenance, not a claim that arbitrary execution is deterministic.
- Comparisons require scored, complete records, matching tasks/indices/initial fingerprints,
  compatible reset/grader versions, and available traces. Supported harness differences require
  matching recorded grader fingerprints. This prevents comparisons
  between unrelated task sets from quietly passing.
- The browser can retrieve only allowlisted artifacts within the selected experiment; credential
  files, SDK/kernel copies, and path traversal are excluded.

The first version selects fixed models and versions the original AMP prompt. It does not
provide prompt editing, model training, automatic production deployment, cloud GPU scheduling,
or multi-user accounts.

## Frontend review fixes

- Creating a configuration requires explicitly selecting its model and architecture preset. Launching an experiment
  requires selecting its saved configuration and tasks; no task is prechecked. Model identities,
  saved budgets, selected tasks and total attempts are summarized before submission.
- Changing comparison selections or rules invalidates any pending response and clears the old
  decision. An out-of-date response cannot appear under new settings.
- Action errors remain visible across successful background refreshes. They clear on dismissal
  or a successful retry of the corresponding action. Connection errors have separate state.
- Run history and comparison selectors can load older pages. Direct links retrieve the selected
  experiment individually, including records outside the initial 100. Dashboard totals aggregate
  the full database through `/api/experiments/stats`; history uses `limit` and `offset`.
- Selecting a run on a narrow screen focuses and scrolls to its details. Critical text stays
  at least 14px, secondary colors are darker, and primary controls have 44px touch targets.
- Artifact views distinguish loading, empty, failed and loaded states, with an explicit retry.

## Operational tracing

OpenTelemetry connects API submission, durable queue wait, GPU-slot wait, worker execution,
AMP simulator preparation, episodes, logical model requests and tool calls. New submissions
record a `trace_id`; their Overview includes **View execution**, opening a readable trace inside
the workbench with stage timings and details. Jaeger remains available for advanced inspection,
and local span files provide a fallback. Historical imports do not acquire traces retrospectively. See
[observability.md](observability.md) for setup, metrics, trace retention and verification.

Prometheus-compatible service metrics are exposed at `/metrics`. Metrics separate historical
imports from newly executed work; usage is derived from recorded reports, not billing estimates.
Telemetry excludes prompts, responses, tool arguments and exception messages. Local exporter
failure does not prevent submission or change a job's result.

## ROS 2 bridge

The optional ROS bridge uses the same API and job queue. It does not start a second AMP
execution path or control low-level robot joints. Build and start it with a saved configuration ID:

```bash
bash scripts/build-ros.sh
bash scripts/workbench-ros.sh --ros-args -p config_id:=<configuration-id>
```

Then, in another WSL terminal:

```bash
bash scripts/ros.sh action send_goal /amp/workbench/run_evaluation \
  amp_routing_ros/action/RunEvaluation \
  "{policy: '', tasks: [cube_stack], episodes: 1, output_name: 'ROS preflight', dry_run: true, suite: manipulation}" \
  --feedback
```

The bridge publishes `/amp/workbench/events` and `/amp/routing/decisions`; cancelling a ROS
goal requests cancellation through the API. Its result links to the experiment. `policy` is
an optional consistency check against the saved model configuration. The existing direct
`/amp/run_evaluation` action remains available for the earlier project setup.

## Docker alternative

Docker Compose packages the API/interface, PostgreSQL and Redis. Keep the GPU worker in the
existing WSL simulator environment. Do not run native services and Compose on the same ports.

```bash
bash scripts/workbench.sh stop
docker compose -f workbench/compose.yaml up --build -d
bash scripts/workbench.sh worker
```

The Compose API mounts this checkout read-only. Artifact paths in PostgreSQL are project-relative,
so the native worker and container API can share results despite different mount locations.
The API's container listens on all container interfaces, exposed only on host loopback by Compose.
Docker is not installed on this laptop; validate Compose on a Docker-enabled machine before
claiming container deployment is verified. The actual local stack uses PostgreSQL and Redis.

## Development and checks

### Deferred next phase

Automatic reference-dataset generation and semantic agent evaluators are reserved for the next
phase. Candidate checks are task-stage coverage, constraint compliance, argument validity, and
completion-report correctness, using simulator state and versioned rules. Broad tool-selection
precision/recall needs explicit acceptable-action definitions; ambiguous cases should remain
unscored. This work is not part of the current frontend review.

### Current checks

```bash
# In WSL; source path lets the workbench reuse AMP's report module.
export PYTHONPATH="$PWD/workbench:$PWD/src"
~/.local/share/amp-workbench/venv/bin/python -m pytest workbench/tests -q

# Exercise the same tests with isolated schemas in real PostgreSQL.
WORKBENCH_TEST_DATABASE_URL=postgresql+psycopg://workbench@127.0.0.1:54329/amp_workbench \
  ~/.local/share/amp-workbench/venv/bin/python -m pytest workbench/tests -q
```

Build the interface with `npm ci` and `npm run build` in `workbench/web`. Restart the API after
the first build so it mounts the output. The Vite development server proxies `/api` to `8765`.
CI runs platform tests with PostgreSQL and builds the TypeScript/React interface. Simulator
tests are skipped on CI machines without the existing AMP environments; ROS bridge unit tests
use a stub interface, while the real ROS roundtrip is checked locally.

Configuration environment overrides: `WORKBENCH_ROOT`, `WORKBENCH_DATABASE_URL`,
`WORKBENCH_REDIS_URL`, `WORKBENCH_AMP_PYTHON`, and `WORKBENCH_WEB_DIST`. The web API does not
accept API keys. Never put `.env` or model credentials into configuration payloads or CI fixtures.

The isolated [load-test runner](load-testing.md) also sets `WORKBENCH_DATA_DIR` to a dedicated
directory under the project. It uses a separate PostgreSQL schema, Redis process and API port;
normal experiment records and the default execution slot are left in place.

## Local validation, December 6, 2026

- 96 backend tests passed against isolated PostgreSQL schemas, including friendly trace projection,
  bounded local fallback, trace propagation,
  telemetry failure isolation, metrics cardinality, architecture snapshots,
  preset forwarding, grader compatibility, generated-cache fingerprints, duplicate
  submissions, cancellation races, revoked leases, process cleanup, artifact boundaries, trace
  pagination, history beyond 200 records, and whole-database dashboard totals.
- 21 Playwright/Edge browser checks passed, covering the in-app execution view on desktop/mobile,
  trace retry and historical empty states, architecture selection and summaries,
  comparison races, persistent errors, old deep links and pagination,
  explicit launch choices, artifact loading/retry, mobile focus, font/contrast checks, imported
  episode images/traces, configuration creation plus queued AMP preflight, and the comparison form.
- Original project tests: 39 passed, including optional AMP tracing, the three original SDKs and perception route restrictions.
  The React/TypeScript production build passed.
- All three architecture presets completed API/queue preflight through original AMP without
  model calls or simulator startup. This validates integration, not their physical success rates.
- A real queued preflight exported a seven-span trace across API, worker and AMP into native
  Jaeger, without simulator startup or model calls. `workbench/telemetry_smoke.py` repeats it.
- ROS package built, 15 bridge tests passed as part of the backend suite, and a real ROS action
  completed through HTTP, PostgreSQL, Redis/RQ and original AMP preflight without model calls.
- Imported all nine split/arm groups from the existing 36-episode cube benchmark without rerunning them.
- One new live GPT-4.1 cube-lifting episode completed and physically succeeded through the queue:
  seven reported model requests, 115,872 input plus 1,701 output tokens (117,573 total), 45.6 seconds
  agent execution, and no recorded API or tool errors. Total job time included simulator startup
  and cleanup. This checks integration, not general robot reliability.
- Docker Compose files and GitHub Actions were prepared; Docker execution and remote CI were not
  run from this laptop.

Repeat the API/queue smoke without paid calls:

```bash
PYTHONPATH=workbench:src ~/.local/share/amp-workbench/venv/bin/python workbench/smoke.py
# Validate all three architecture presets through the same API and queue.
PYTHONPATH=workbench:src ~/.local/share/amp-workbench/venv/bin/python workbench/preset_smoke.py
```

Adding `--live` runs or retrieves the bounded live episode using a deterministic idempotency key.
Its result is recorded in ignored `.local/workbench/verification.json`. The browser checks are
`npm run test:e2e` in `workbench/web` with the local stack running; they create preflight records
but make no model requests. Windows uses installed Edge; Linux needs a Playwright Chromium install.
