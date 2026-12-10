# Adaptive Model Routing for Robotic Agents

This project extends Apple's original AMP checkout. It asks whether selecting models between
agent turns improves the tradeoff among task success, elapsed time and model usage. TAMU prices
are unknown, so spending reductions are a hypothesis rather than a measured result. No training
is required for the initial policies.

The [simpler project tasks](primitive-tasks.md) establish basic model and simulator capability.
The initial [stage-routing experiment](stage-routing.md) uses native cube stacking to test
switching models during perception, manipulation and verification. The completed follow-up
[task-diverse benchmark](cube-variants.md) evaluates four task families in 36 episodes with
fixed-model baselines, independent grading and matching initial states. Both studies preserve
AMP's original harness; the follow-up adds two explicitly labeled project scenarios/constraints.

## Upstream and project contributions

Upstream: https://github.com/apple-aiml-research/ml-amp

Starting commit: `d887c5f2accb258a633cd6d3db308adc677a7a27`.
The original Git history, LICENSE, ACKNOWLEDGEMENTS, prompts, benchmark pins, and lockfile are retained.
The Apple remote is named `upstream`; the Workbench repository is [Sam-0505/amp-workbench](https://github.com/Sam-0505/amp-workbench), configured as `origin`.

Reuse the original agent loop, model registry and HTTP clients, persistent sandboxed Python
interpreter, perception and motion harness, CaP-Gym adapter, official evaluator, and trace writer.
Small integration points enable the extension:

- `agents/factory.py`: wrap the existing clients only when `AMP_ROUTING_CONFIG` is set.
- `agents/loop.py`: record the chosen model in the existing trace via an observer hook.
- `agents/loop.py`: for stage routing, expose only public SDK events through the observer.
- `agents/run.py`: apply the configured episode cost limit through AMP's existing budget guard.
- `robots/capgym/client.py`: register opt-in project adapters for primitive tasks and paired resets.

New project code lives in `src/amp/routing`, `configs`, `scripts`, `tests`, and `ros_ws`.
Unset `AMP_ROUTING_CONFIG` to use the original client factory behavior.

## Architecture

```mermaid
flowchart TD
    R[ROS 2 RunEvaluation action] --> E[Original AMP evaluation launcher]
    E --> A[Original AMP agent loop]
    A --> P[Rule policy: select a model]
    P --> C[Original AMP model clients]
    C --> A
    A --> K[Original persistent Python interpreter]
    K --> H[Original sensing and motion harness]
    H --> S[CaP-Gym robosuite simulation]
    A --> T[Original traces plus routing decisions]
    T --> M[ROS routing telemetry and experiment reports]
```

ROS manages evaluation jobs, progress, cancellation, and routing telemetry. Model calls remain
inside AMP. This process boundary preserves AMP's Python 3.11 environment while ROS Lyrical
uses Ubuntu 26.04's system Python 3.14. A physical robot and model training are unnecessary.
This initial integration does not send robot joint commands through ROS or move inference into ROS.

## Installed environment

- Windows workspace: `C:\Users\samir\OneDrive\Documents\Code_Projects\Agentic-robotics`.
- WSL distribution: `Ubuntu`, Ubuntu 26.04, with NVIDIA GPU visibility.
- AMP environment: `~/.local/share/amp-routing/venv` (Python 3.11).
- ROS: `/opt/ros/lyrical`; workspace build/install: `~/.local/share/amp-routing/ros`.
- Simulator environment: `~/.local/share/amp-routing/robosuite-venv` (Python 3.10).
- WSL currently has about 15 GiB of RAM; run one simulator slot at a time.

Linux environments and ROS build outputs live outside OneDrive to avoid virtualenv symlinks and
compiled artifacts on the Windows mount. Source files remain in the shared workspace.

## Try it from PowerShell

Verified on this laptop on 2026-12-01: 10 routing/integration tests passed, upstream sandbox
self-test passed all 36 checks, ROS action discovery/feedback/completion passed, and the original
cube-lifting adapter loaded, reset, rendered 512x512 RGB/depth, and advanced one physics step.
The simulator test used the pinned CaP-X and robosuite commits and made zero model calls.
After TAMU credentials were configured, 15 tests passed and two small live requests verified
image input, function calling, and conversation handoff from GPT-4.1 mini to GPT-4.1.
The live test used a synthetic tool failure to trigger escalation; task-solving performance
and adaptive-routing benefits have not been compared across baselines.

A subsequent end-to-end cube-lifting smoke run used the original evaluator and an isolated
eight-request cap (`.local/tamu-eval-smoke.yaml`). It delivered one scored episode, escalated
after two real tool errors on turn 6, and stopped at the request cap without completing the task.
It made five mini-model and three strong-model requests, reporting 98,129 input tokens and
1,221 output tokens. Native AMP labels the final capped report attempt `api_error`; the trace
identifies the cause as `model-call limit (8 calls)`, rather than a gateway authentication error.
Results are in `runs/tamu-cube-smoke`; inspect them with:

```powershell
.\scripts\run.ps1 report runs/tamu-cube-smoke
```

This is functional integration evidence, not evidence that adaptive routing improves success
or efficiency. The normal configuration retains its 20-request cap for later experiments.

Run from the project directory:

```powershell
.\scripts\run.ps1 demo
.\scripts\run.ps1 check
.\scripts\run.ps1 eval --policy adaptive --task cube_lifting --episodes 1 --output runs/first --dry-run
```

`demo` uses synthetic tool results and makes no network calls. It is not a robot evaluation.
`check` delegates to upstream `amp doctor`, skipping the absent RoboLab backend and model calls.
The dry run prints the exact upstream evaluation command and resolved routing settings.

## Ubuntu/WSL setup and verification

```bash
cd /mnt/c/Users/samir/OneDrive/Documents/Code_Projects/Agentic-robotics
bash scripts/bootstrap-wsl.sh
sudo bash scripts/install-ros.sh
bash scripts/build-ros.sh
bash scripts/smoke-ros.sh
bash scripts/setup-robosuite.sh
source scripts/project-env.sh
python3 scripts/configure-wsl-rendering.py
source scripts/project-env.sh
"$UV_PROJECT_ENVIRONMENT/bin/python" scripts/check-renderer.py
bash scripts/smoke-simulator.sh
```

The simulator bootstrap uses upstream `make capx-sim`, its pinned CaP-X checkout, and
`uv sync --frozen --active --extra robosuite` from `docs/capgym.md`. It does not install the
LIBERO dataset or the larger BEHAVIOR-1K environment. Dependencies include several GB of CUDA
and PyTorch wheels even though model inference uses APIs.

On this WSL installation, CUDA visibility alone did not ensure accelerated graphics. The
renderer helper verified the actual `D3D12 (NVIDIA GeForce RTX 5070 Ti Laptop GPU)` renderer on
EGL device 1, then saved project-local settings in ignored `.local/renderer.env`.
Those settings select Mesa's D3D12 driver and AMP's supported `AMP_EGL_DEVICE_MAP` override.
Do not copy a device index to another machine without verifying its renderer.
The simulator smoke test loads AMP's original cube-lifting adapter, resets the first trial,
advances the physics, and validates RGB/depth images. It writes an image and provenance to
ignored `.local/simulator-smoke.*` and makes no model calls.

## Configure model access

Enter `TAMU_API_KEY` and `TAMU_BASE_URL` in the ignored root `.env` file. Never paste the key
into chat or commit it. The configured endpoint is `https://chat-api.tamu.ai/openai`.
`scripts/project-env.sh` selects `configs/tamu-models.yaml` as AMP's `AMP_MODELS_FILE`.
The original AMP loader resolves these aliases:

| Alias | TAMU model ID | Role |
|---|---|---|
| `tamu-mini` | `protected.gpt-4.1-mini` | Initial model |
| `tamu-strong` | `protected.gpt-4.1` | Escalation model |

Both model IDs were returned by the authenticated model catalog and passed live image/tool
checks on 2026-12-01. This is a starting pair; the relative cost and success advantage still
require measurement. A shared key authenticates both models.

The gateway subclass reuses AMP's HTTP transport, authentication, retries, streaming parser,
message conversion and model configuration. It preserves native function-call IDs, places tool
images in user messages after all corresponding tool replies, and omits self-hosted thinking
parameters. No new SDK dependency is installed. Direct Anthropic routing remains available
through `transport: native` with suitable registry models and credentials.

To repeat the live connectivity check (two model requests, using some TAMU quota):

```powershell
.\scripts\run.ps1 api-smoke
```

This uses the saved simulator image, temporarily changes the escalation threshold only for
the test, and saves a credential-free report to `.local/tamu-api-smoke.json`. It does not move
a robot or measure task success. Repeating it is unnecessary unless connectivity changes.

`configs/routing.yaml` controls models, reasoning, token limits, escalation, and the episode budget.
The default cost limit is $2 per episode, enforced through AMP's existing budget checks. It is
a stopping threshold, not a prepaid cap: an in-flight request, retries, or reporting may add cost.
TAMU did not return dollar pricing for the tested calls, so the gateway records cost as unknown.
The dollar guard cannot enforce an unknown TAMU quota rate. An independent default limit of
20 routed model requests per episode bounds execution even without pricing; underlying HTTP
retries can add requests (the gateway limits those to three attempts per call). This cap also
includes reporting requests. Input/output tokens, latency and model selection remain measurable.
If an agreed pricing table or cost header becomes available, configure it in the AMP models file.

## Policy and evaluation

The initial adaptive policy starts cheap and escalates permanently within the episode after
two explicit `is_error` tool results in the last three tool-result batches. It does not infer
grasp success, motion rejection, or progress from free-form text. Those are later feature work.

Run matched tasks/initial states across three policies in separate output directories:

```powershell
.\scripts\run.ps1 eval --policy cheap --task cube_lifting --episodes 2 --output runs/dev-cheap
.\scripts\run.ps1 eval --policy strong --task cube_lifting --episodes 2 --output runs/dev-strong
.\scripts\run.ps1 eval --policy adaptive --task cube_lifting --episodes 2 --output runs/dev-adaptive
.\scripts\run.ps1 report runs/dev-adaptive
```

Every command uses original `amp eval capgym`, `amp1_basic`, and one GPU slot. A manifest records
the routing configuration and command; changed settings cannot resume into the same run directory.
The upstream run label retains the cheap model's key; the manifest and per-call routing events
identify the policy and the models actually selected, including the always-strong baseline.
The original benchmark owns success scoring and initial-state/episode semantics. Begin with
cube lifting, then add stacking and nut assembly on the development split. Reserve other tasks
for evaluation before tuning thresholds. Two episodes are a smoke test, not statistical evidence.

Measure task success, input/output tokens, wall-clock latency, model latency, and strong-model usage.
When valid cost data exists, divide total spending across successes and failures by successful episodes.
The report reads native AMP unit records
and trace events, and leaves cost-per-success unavailable if cost records are incomplete.
Upstream trace rotation retains a bounded history, so preserve full traces for long experiments.
Use paired task/episode comparisons and confidence intervals for the final study; these are not
implemented by the initial report command. No performance improvement is claimed yet.

## ROS 2 usage

Start the action server in a WSL terminal:

```bash
bash scripts/ros.sh run amp_routing_ros evaluation_server
```

From a second terminal in the project directory, submit an API-free dry run:

```bash
bash scripts/ros.sh action send_goal /amp/run_evaluation amp_routing_ros/action/RunEvaluation \
  '{policy: adaptive, tasks: [cube_lifting], episodes: 1, output_name: ros-demo, dry_run: true}' --feedback
```

Set `dry_run: false` only when model access and the simulator are configured. The server accepts
one job at a time and validates output names. The action supplies progress, completion, and
cancellation; original evaluator shutdown cleans up its child processes. Routing events are
published on `/amp/routing/decisions` as JSON in `std_msgs/String`, suitable for inspection or
rosbag recording. A typed telemetry message can replace that initial format later.

`bash scripts/smoke-ros.sh` starts a temporary server and verifies discovery, goal acceptance,
feedback, and successful completion of an actual ROS action dry run. It makes no model calls.
Cancellation during a live simulation is a separate integration check once live runs are enabled.
