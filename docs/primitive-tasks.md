# Simpler robot tasks

These are capability checks. See [stage routing](stage-routing.md) for the current experiment
on native cube stacking, which tests model handoffs during a complete manipulation task.

These project-specific tasks reuse AMP's original Panda scene, simulator adapter, assistive
harness, agent loop, sandbox, model clients, launcher, and result formats. Their instructions
and automatic success checks are separate from the official CaP-Gym benchmarks.

| Task | Start | Success check |
|---|---|---|
| `open_gripper` | Empty gripper closed | Measured closure at most 0.2; TCP remains within 1.5 cm of its initial position and near its initial orientation |
| `close_gripper` | Empty gripper open | Measured closure at least 0.8; TCP remains within 1.5 cm of its initial position |
| `reach_up` | Gripper open | TCP within 1.5 cm of a target 5 cm above its initial position; gripper remains open and orientation near its initial value |

At least one agent-controlled physics step is required. Doing nothing cannot pass. Grading reads
the simulator's actual state rather than the model's report. The arm is held during setup, and
the gripper is initialized opposite to the requested state before the episode starts. Setup
steps do not count as agent actions. Each task has a 120-step physics horizon.

The assistive harness supplies AMP's existing collision-checked motion planner. This reduces the
amount of pose construction the model must do. The original seven-joint robot, cameras, motion
checks and physics remain intact. Only the project adapter changes the task catalog and grader.

## Commands

Preview the configuration without making model calls:

```powershell
.\scripts\run.ps1 primitives --policy cheap --output runs/primitive-preview --dry-run
```

Run one trial of all three tasks using GPT-4.1 mini:

```powershell
.\scripts\run.ps1 primitives --policy cheap --episodes 1 --output runs/primitives-mini-pilot
```

Run an always-strong baseline on the upward reach:

```powershell
.\scripts\run.ps1 primitives --policy strong --task reach_up --episodes 1 --output runs/primitives-strong-reach
.\scripts\run.ps1 report runs/primitives-strong-reach
```

The ROS action supports these tasks with `suite: primitives`:

```bash
bash scripts/ros.sh action send_goal /amp/run_evaluation amp_routing_ros/action/RunEvaluation \
  '{suite: primitives, policy: cheap, tasks: [reach_up], episodes: 1, output_name: ros-reach, dry_run: true}' --feedback
```

Use `dry_run: false` to execute the task. An empty suite or `suite: capgym` retains the original
benchmark launcher. Rebuild the ROS workspace after updating the action definition.

`--policy adaptive` uses the same initial rule: escalate permanently after two explicit tool
errors in the latest three tool-result batches. The default request cap is 20, including
reporting calls. Every policy uses the same task definitions and physical limits. Automatic
episode retries are disabled so infrastructure failures cannot silently multiply the quota
budget. HTTP transport retries remain bounded by the gateway client.

These easy tasks establish that the models can control the simulator. If mini solves them
reliably, always-mini is the useful baseline; routing gains require later tasks with mixed
difficulty. A single pilot trial per task cannot establish comparative reliability.

## Reproducibility and reporting

The run manifest records `benchmark: routing_primitives`, `official_benchmark: false`, the
assistive harness, task list, policy, budgets and grader version. Results are never represented
as official CaP-Gym scores. The underlying simulator trial seeds remain the original trial
indices. Budget exhaustion now ends the agent with `model_call_limit` and an
`agent.budget.exhausted` trace event. Actual API failures keep `api_error`; task success remains
the independently graded simulator result. Archived traces are unchanged, but the report
recognizes the earlier exact `model-call limit (...)` diagnostic when summarizing them.
Termination counts are per agent attempt, so a resumed run may include earlier infrastructure
attempts as well as final scored episodes. The primitive adapter supplies final physical
measurements through AMP's existing `state_record()` hook, written to the native state sidecar;
static simulator provenance is cached by AMP and is not used to carry per-episode measurements.
Reset version 2 explicitly seeds robosuite's own random generator as well as the CaP-X
wrapper. Repeating a task and trial must reproduce its initial-state fingerprint; a different
trial must change it. The manifest records this reset version, preventing resumption into
the earlier pilot configuration. No third-party simulator code is modified.

For API-free validation of the real gripper resets and success checks in WSL:

```bash
bash scripts/smoke-primitives.sh
```

## Initial pilot, 2026-12-01

One trial per task and model, with the same nominal trial seed, grader version, assistive
harness, and 20-request limit:

| Task | GPT-4.1 mini | GPT-4.1 |
|---|---|---|
| Open gripper | Failed | Passed |
| Close gripper | Failed | Passed |
| Reach upward 5 cm | Passed | Passed |

GPT-4.1 mini used 18 requests, 273,129 input tokens and 4,531 output tokens across its three
scored trials. GPT-4.1 used 14 requests, 210,803 input tokens and 3,988 output tokens. No dollar
costs were supplied by TAMU. Tokens across models are not interchangeable monetary costs.

The initial mini launch exposed Windows Git directory-link stubs in the original assistive SDK.
No inference calls were made in those three startup failures. The SDK installer now materializes
the original modules in the episode copy, leaving the checkout intact; the corrected mini trials
were resumed in the same run directory. The raw traces retain those earlier startup attempts.
The pilot's cached provenance fields for task-specific measurements were empty at capture;
the success flags came directly from live grading, and future runs store measurements through
the state sidecar instead.
The completed pilot runs have different initial-state fingerprints despite their shared nominal
seed, because robosuite used its own unseeded generator. They demonstrate task capability but
are not paired comparisons. Reset version 2 corrects this for future trials; no additional
model calls were made to validate that correction.

Results: `runs/primitives-mini-pilot` and `runs/primitives-strong-pilot`.
These six trials demonstrate working task execution, not comparative reliability or an adaptive
routing improvement. A key observed failure was premature completion despite successful tool
execution. The error-count routing rule can miss this. The current model comparison keeps AMP's
harness and feedback fixed. Any future observable-state completion feedback should be a separate
experiment, applied identically to every baseline, so its effect is not attributed to routing.

Validation after these changes: 22 unit/integration tests passed, the ROS primitive-action dry
run passed, and API-free simulator checks passed for both gripper graders and reset version 2.
The reset check requires identical full-state fingerprints for repeated same-seed resets and
different fingerprints for different seeds. Reseeding preserves the generator object retained
by robosuite's placement samplers.

## Screening other TAMU models

GPT-4.1 mini's published context window is 1,047,576 tokens:
https://developers.openai.com/api/docs/models/gpt-4.1-mini . Our model file deliberately uses
a common 65,536-token client budget, not the provider's maximum. TAMU's authenticated model
catalog lists model IDs but does not expose deployed context limits. The initial mini pilot's
largest request contained 16,708 input tokens; GPT-4.1's largest contained 16,724. Neither trace
contained context-overflow events. Aggregate input tokens across requests are not context size.

The additional aliases `tamu-gpt54` and `tamu-sonnet46` resolve through AMP's original model
loader to TAMU's `protected.gpt-5.4` and `protected.Claude Sonnet 4.6`. Separate experiment
configs keep the original default routing pair intact. The AMP harness and goal feedback are
unchanged. Each candidate has the same client context budget, 4,096 output-token allowance,
20 routed-request cap, and 180-second episode timeout. Provider defaults for internal reasoning
can differ, so equal output allowances do not establish equal reasoning compute.

Both candidates passed image input, native tool calling, and a handoff from mini after a
synthetic tool error. These connectivity checks are not robot evaluations. Sonnet's TAMU
deployment rejected the original 256-token smoke allowance because its configured thinking
budget must fit within `max_tokens`; the same check passed with 4,096. No thinking settings or
robot harness changes were needed. The smoke command now accepts `--max-tokens` explicitly.

From PowerShell, run each fixed-model pilot with reset version 2:

```powershell
.\scripts\run.ps1 --config configs/routing.yaml primitives --policy strong --episodes 1 --output runs/models-gpt41-pilot-v2
.\scripts\run.ps1 --config configs/routing-gpt54.yaml primitives --policy strong --episodes 1 --output runs/models-gpt54-pilot-v2
.\scripts\run.ps1 --config configs/routing-sonnet46.yaml primitives --policy strong --episodes 1 --output runs/models-sonnet46-pilot-v2
```

For connectivity only, use `--config configs/routing-sonnet46.yaml api-smoke --max-tokens 4096`
with the same wrapper. Keep each run in a separate directory and inspect its native traces and
manifest for the actual selected model; AMP's arm label still names the initial mini alias.

### Ranking protocol

The primary measure is simulator-graded success on a balanced task set, using matched initial
fingerprints and identical task, harness, feedback, wall-time and request limits. Report each
task separately as well as the overall rate. One trial per task establishes capability only;
an equal 3/3 is a tie on observed success, not evidence of equivalent reliability. Expand the
paired seed set before claiming a stable reliability ranking or assigning routing tiers.

For models with comparable success, compare end-to-end episode time, both across all attempts
and conditional on success. Include timeouts and failures rather than rewarding fast give-up.
Larger samples can support median and tail-latency estimates; three episodes cannot support a
meaningful p95 claim. Report model requests and input/output tokens by model, including failed
calls; raw token counts across providers are not equivalent monetary costs. TAMU cost is unknown
unless a documented price or measured charge is available. Keep the success/speed tradeoff
visible instead of inventing a weighted score. A routing partner must additionally demonstrate
recovery on the first model's failures; standalone scores alone do not prove that benefit.

### Matched model pilot, 2026-12-01

All nine episodes completed with reset version 2. Initial-state fingerprints matched exactly
across all three models for each task; every request selected the intended fixed model.

| Measure | GPT-4.1 | GPT-5.4 | Claude Sonnet 4.6 |
|---|---|---|---|
| Open gripper | Failed | Passed | Passed |
| Close gripper | Passed | Passed | Passed |
| Reach upward 5 cm | Passed | Passed | Passed |
| Model requests, all three episodes | 15 | 11 | 18 |
| Agent wall seconds, all three episodes | 84.155 | 68.259 | 91.422 |
| Input tokens, all three episodes | 225,869 | 175,225 | 308,366 |
| Output tokens, all three episodes | 3,233 | 4,701 | 6,858 |

Agent wall time includes model and tool execution but excludes simulator startup and launcher
setup. Timing includes the failed GPT-4.1 episode as well as successful ones. No episode hit
the model-call cap or reported an API error. Tool errors were 0, 1, and 2 respectively; task
success remains independently scored, so an execution error that is recovered need not fail
the episode. The largest per-request input was below 19,000 tokens for every candidate.

The machine-readable aggregate is `reports/model-screening.json`; native records, request
telemetry, simulator measurements, and fingerprints remain under the three run directories
above. This report excludes the separate API connectivity checks. All prices remain unknown.
The earlier unpaired mini pilot is not included in this comparison.

GPT-5.4 is a candidate for further recovery experiments: it matched Sonnet's observed 3/3
success with fewer requests and less agent time here. This is one trial per task, not a stable
reliability ranking, proof of routing benefit, or a reason to replace the default model pair
automatically. GPT-4.1's 2/3 here versus 3/3 in the earlier capability check illustrates why
repeated trials are needed. The default routing configuration and AMP harness are unchanged.

Validation: 22 unit/integration tests passed; live candidate API checks and all nine simulator
episodes completed. The new `api-smoke --max-tokens` CLI option was also checked through help.
