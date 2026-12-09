# Task-diverse routing benchmark

The first stacking pilot only varied starting states. This benchmark varies the required
work, then repeats each type on three states. The existing router is frozen; no policy or
model settings are tuned using these outcomes. Both model roles remain candidates rather
than claims about which model is cheaper or best.

| Task | Work required | Independent completion check |
|---|---|---|
| `cube_stack` | Grasp red and stack on green | Original CaP-X stacking grader |
| `cube_restack` | Green starts on red; unstack and invert the order | Original CaP-X restacking grader |
| `cube_relocate_stack` | Move red +10 cm along robot-frame Y, release it on the table, then stack it on green | Native stack plus measured intermediate release and green displacement limit |
| `cube_select_stack` | Select red among three colored cubes and stack it on green while preserving blue | Native stack plus maximum blue displacement of 3 cm throughout the episode |

The last two are project scenarios, not official AMP/CaP-Gym benchmark tasks. Native
stacking, perception, motion planning, robot descriptions, tool APIs, agent loop and
evaluation records are reused. The blue cube is added through robosuite's scene model API;
no third-party files or original harness prompts are edited. This suite does not yet test
an injected grasp failure, mid-action perturbation, arbitrary towers or obstacle avoidance.

Relocation is checked after every real control step. The red centre must be within 3 cm in
XY and 1.5 cm in height of its measured starting centre plus [0, 0.10, 0], with measured
gripper closure at most 0.2 for two consecutive control steps. The green centre must stay
within 3 cm of its initial position throughout. A final stack that skips relocation fails.
The distractor check also tracks maximum displacement; moving blue and putting it back fails.
All grading state is private to evaluation and is not a routing input.

## Frozen 36-episode design

Always GPT-5.4, always GPT-4.1, and the existing bidirectional router each receive 12 episodes:
four task families times three states. All use the original assistive harness, 1,500-step
physics horizon, 300-second agent limit, 32 routed-model-request cap and 4,096 output allowance.
Native initial-state fingerprints must match across policies for each task/state pair.

| Split | Tasks | Simulator seeds | Episodes per policy |
|---|---|---|---:|
| Development/capability | Standard stack, relocate then stack | 4 | 2 |
| Held-out starting states | Same two task types | 5, 6 | 4 |
| Held-out task families (primary) | Restack, distractor selection | 4, 5, 6 | 6 |

Thus entire task families, not only seeds, are reserved for final testing. Model weights and
the routing rule remain unchanged. Development results are retained, and task families are
not dropped because a model performs poorly. Report full-task success by task family first,
then time including failed attempts, per-model requests/tokens and actual handoff behavior.
Missing tasks cannot be disguised as complete data by sharing the same seed indices.

The episode indices in manifests are zero-based (3, 4, 5); simulator seeds are index + 1.
The protocol snapshots routing/model configs and hashes the agent/routing/harness source.
Trials are sequential on one GPU. Model outputs, prefix caching, scene planning work and
provider load still affect time; three states per task do not establish robust reliability.
Unknown TAMU prices remain unknown. Stage labels remain hypotheses about the next model turn,
not enforced semantic-subtask contracts. Compound AMP skills are still atomic.
Agent time is AMP's complete agent-run time, including post-episode report generation; it is
not physical-motion time alone. Request/token totals likewise include reporting. Transport
retries and their elapsed time are retained rather than removed from unfavorable episodes.

```powershell
wsl -d Ubuntu -- bash scripts/smoke-cube-variants.sh
.\scripts\run.ps1 --config configs/routing-stages.yaml variant-benchmark --output runs/cube-variants-v1 --dry-run
.\scripts\run.ps1 --config configs/routing-stages.yaml variant-benchmark --output runs/cube-variants-v1
.\scripts\run.ps1 stage-report runs/cube-variants-v1
```

The report is written to `runs/cube-variants-v1/comparison.json`. Raw native outcomes, traces,
scene fingerprints and private sequence diagnostics are retained. Generate post-experiment
SDK call attribution with `python scripts/analyze-stage-work.py runs/cube-variants-v1
--output reports/cube-variant-work.json` (one line).
`python scripts/summarize-cube-variants.py runs/cube-variants-v1` additionally writes
`reports/cube-variants-summary.json` with per-task outcomes, requests/tokens by model, paired
router-versus-fixed time differences and the private grading diagnostics. It marks pairs
where both policies succeeded, so fast failures are not presented as speed improvements.

## Preflight validation

All four scenes passed API-free physical tests: initially failing state, same-seed matching
fingerprints, different-seed variation and a physically constructed positive final stack.
The relocation test additionally rejected skipping the intermediate stage, then accepted a
released waypoint followed by stacking. Moving blue invalidated an otherwise valid stack.
These tests use privileged simulator placement only to validate graders, not as model
performance evidence. Initial renders of the restack and three-cube scenes were inspected.
The unit suite passed 33 tests, including sequence and nonfinite-state checks, whole-task-family
splits, and rejection of incomplete multi-task comparisons.

## Completed results, 2026-12-01

All 36 planned episodes produced scored records. Initial-state fingerprints matched across
all three policies for every task/state pair. Final configuration, model-registry and selected
execution-source hashes matched the frozen protocol. There were no unscored episodes, fatal
model API errors or routed-request-budget stops. Bounded transport retries were retained.

Each task has three starting states per policy. The following table includes development and
test data descriptively; the predeclared primary test remains the two reserved task families.

| Task family | Always GPT-5.4 | Always GPT-4.1 | Stage router |
|---|---:|---:|---:|
| Standard stacking | 3/3 | 3/3 | 3/3 |
| Relocate, release, then stack | 3/3 | 3/3 | 3/3 |
| Unstack and restack in the requested order | 1/3 | 1/3 | 1/3 |
| Select red and stack while preserving blue | 3/3 | 3/3 | 3/3 |
| Overall | 10/12 | 10/12 | 10/12 |

Primary held-out task families: every policy scored 4/6. This is a tie on observed completion,
not evidence that their true reliability is equal. On the separate held-out-state split,
every policy scored 4/4. All six development episodes also passed.

### Timing and reported model usage

All-attempt means below include failures, reporting and retries. Fast unsuccessful episodes
must not be interpreted as faster task completion. Models and programs are stochastic; each
model/state combination was sampled once, and this is not a powered general-model ranking.

| Mean agent seconds by task | Always GPT-5.4 | Always GPT-4.1 | Stage router |
|---|---:|---:|---:|
| Standard stacking | 98.2 | 59.8 | 153.2 |
| Relocate, release, then stack | 89.2 | 120.6 | 100.4 |
| Restacking, including two failures per policy | 154.2 | 160.5 | 102.4 |
| Distractor selection | 144.9 | 69.8 | 133.4 |
| All 12 attempts per policy | 121.6 | 102.7 | 122.3 |

The apparent restacking timing advantage for the router is not a completion-speed result:
its sole successful restack took 161.579 seconds versus GPT-4.1's 117.712 on the same state.
GPT-5.4's sole success took 93.047 seconds on a different state, where both other policies
failed. The router's first failed restack ended after 67.153 seconds while always GPT-5.4
completed that state. A different failed fixed-model attempt took 298.450 seconds. Comparing
only the all-attempt averages would obscure those outcome differences.

| Reported usage, all 12 attempts | Always GPT-5.4 | Always GPT-4.1 | Stage router |
|---|---:|---:|---:|
| GPT-5.4 routed requests | 113 | 0 | 89 |
| GPT-4.1 routed requests | 0 | 104 | 21 |
| Total routed requests | 113 | 104 | 110 |
| Reported input tokens | 2,450,138 | 1,801,158 | 2,401,931 |
| Reported output tokens | 40,096 | 26,213 | 37,361 |
| Transport retry events | 2 | 1 | 3 |

The router made 21.2% fewer GPT-5.4 requests than always GPT-5.4, with the same observed
completion count and similar total elapsed time. That is a measured reduction in requests
to the designated planning endpoint, not a measured dollar saving. GPT-4.1 alone used fewer
requests/tokens overall and had the lowest observed average time. Prices are unknown, and
timed-out requests may have provider-side usage not returned to the client. One routed
development stacking attempt included a roughly 90-second read timeout and retry, which
remains in its 261.404-second total.

### What task diversity exposed

The two fixed models solved different restacking states despite identical initial fingerprints:

| Restacking simulator seed | GPT-5.4 | GPT-4.1 | Router |
|---|---|---|---|
| 4 | Passed | Failed | Failed |
| 5 | Failed | Passed | Passed |
| 6 | Failed | Failed | Failed |

This is observed complementarity in these sampled trajectories. It does not prove stable
model specialization; model sampling noise may also explain differences. An oracle choosing
successful whole-episode runs after seeing the outcomes would cover an extra state, but that
is not an available runtime signal and is not a deployable routing result.

One GPT-5.4 failure ended with the opposite cube order: the finish reason explicitly verified
green on red although the instruction required red on green. Another involved an acknowledged
insecure manual side grasp and dropped cube. The independent grader rejected both. Valid tool
execution and positive self-assessment therefore did not establish task completion.

The router selected both models during work in 10/12 episodes. SDK attribution shows GPT-4.1
invoking a motion or verified manipulation skill in 8/12; a model choice can otherwise lead to
inspection or completion-only work. These invocation counts are not a claim that every invoked
skill moved the robot successfully. In the first failed routed restack, all work turns stayed
on GPT-5.4: no delegation happened, so that failure is not evidence of a bad handoff. In the
successful routed restack, both models performed substantive work, but the result did not
improve on GPT-4.1's successful fixed-model run of that state.

### Interpretation and next step

The task-diverse benchmark demonstrates working multi-model execution and useful evaluation
infrastructure. It does not demonstrate an accuracy improvement or an overall latency advantage
for this routing rule. The rule does not consistently exploit the observed tradeoffs and can
miss semantic goal failures because successful SDK calls are not semantic-task boundaries.

Keep the fixed-model baselines. Before another large evaluation, make goals and stage
responsibilities explicit in the supervisor layer above AMP's existing tools. Apply any new
stage/verification contract to fixed-model baselines as well, so improvements from structure
are separated from improvements from changing models. Reserve new states/tasks for that next
version. More repetitions of an unchanged weak rule are not the immediate priority.

Complete native comparison: `runs/cube-variants-v1/comparison.json`.
Per-task, paired and model-usage aggregate: `reports/cube-variants-summary.json`.
Frozen-protocol and fingerprint verification: `reports/cube-variants-validation.json`.
Actual SDK work attribution: `reports/cube-variant-work.json`.
