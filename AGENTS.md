# Project guide

Read [README.md](README.md) for the product and [docs/project-status.md](docs/project-status.md)
for decisions, measured results, environment details, and unfinished work.

## Scope and ownership

- AMP Workbench manages fixed-model robotics evaluations, configuration versions, comparisons,
  job execution, and observability. Apple AMP supplies the agent loop, model clients, Python
  execution environment, robot skills, planning, and physical graders. Preserve that attribution.
- The user wants an ML engineering portfolio project and has challenged its current emphasis
  on backend engineering. A model-facing improvement remains to be chosen and demonstrated.
- Model routing is outside the Workbench project narrative. Historical experiments remain in
  the checkout. `src/amp/routing/` also contains required launchers, reports, adapters, and reset
  logic; removing that directory would break the Workbench.
- Reuse AMP code where practical. Distinguish implemented features, measured outcomes, and
  proposed extensions. Preset preflight does not establish physical task performance.

## Working paths

- `workbench/amp_workbench/`: API, persistence, dispatch, worker, reports, and telemetry.
- `workbench/web/`: React interface and Playwright checks.
- `workbench/benchmarks/`: isolated infrastructure load test and synthetic executor.
- `ros_ws/src/amp_routing_ros/`: ROS 2 interfaces and bridges.
- `docs/workbench.md`, `docs/observability.md`, `docs/load-testing.md`: operating guides.

## Execution and validation

- Windows runs the frontend toolchain; Ubuntu/WSL runs Python, PostgreSQL, Redis/RQ, and AMP.
  The local simulator uses one execution slot. Setup commands and test commands are in the handoff.
- Keep normal experiment records separate from test fixtures. Load tests use dedicated API and
  Redis ports, a PostgreSQL schema, and a data directory. Preserve the synthetic worker's guards.
- Preflight and synthetic execution make no model requests. Live evaluations call the configured
  gateway. Label results by the workload actually executed.
- Keep `.env`, credentials, raw runs, `.local/`, and generated browser artifacts outside Git.
  Keep `LICENSE`, `ACKNOWLEDGEMENTS`, and `CITATION.cff` intact.
- Preserve comparison checks for complete task coverage, initial-state fingerprints, and grader
  provenance. Treat trace durations as nested spans that can overlap.
- Update the project-status document after material changes. Record validation dates and scope;
  mark proposals as proposals and retain links to their evidence.
