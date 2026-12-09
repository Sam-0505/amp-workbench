# Stage routing feasibility experiment

The follow-up [task-diverse cube benchmark](cube-variants.md) extends evaluation across
four kinds of manipulation, including whole task families reserved for testing.

The question is whether switching models during a longer manipulation task can preserve
complete-task success while improving elapsed time or reducing requests to the planning model.
The earlier primitive tasks were capability checks; they cannot answer this question.

This experiment uses AMP's native `cube_stack` task, instructions, 1,500-step horizon, assistive
harness, perception, motion planner, verified skills and original CaP-X `task_completed()` grader.
Only robosuite's separate random generator is explicitly seeded to obtain matching physical
starting states. These are project experiments, not official CaP-Gym benchmark submissions.

## Candidate policy

GPT-5.4 starts the episode for perception/planning. A fresh, outermost public SDK event can
delegate the next model turn to GPT-4.1: a valid preview with a plan ID, a successfully completed
motion, or a positively verified skill. Afterwards, control returns to GPT-5.4 unless another
fresh qualifying event provides a new delegation opportunity. Failed skills and execution errors
return to GPT-5.4. Each stage event can be consumed only once; an error invalidates older plans.

These are hypotheses about the next turn, not ground-truth semantic task stages. Both models
retain the same tools and may plan or execute within one Python call. Compound skills such as
`pick_verified` are atomic; the router cannot interrupt their internal planning and execution.
The useful switching boundary is an LLM turn, not a servo step. No claim is made that GPT-4.1 is
cheaper, faster, or optimal for the routine role; its role is tested against the fixed baselines.
The legacy configuration names `cheap` and `strong` identify routine/planning tiers here.

The router reads only whitelisted fields from existing public SDK plan/execute/verify events
using AMP's safe file reader. It does not read simulator grading, object ground truth, success
flags, future events or evaluation records. SDK events are untrusted observations; they do not
change the independent grader. All models keep the full conversation and existing Python state.

## Frozen comparison

Three policies use the same pair, context budget (65,536), output allowance (4,096), request cap
(32), 300-second agent timeout, native task and harness:

- `strong`: always GPT-5.4.
- `cheap`: always GPT-4.1.
- `staged`: bidirectional stage routing as specified above.

The nine-episode pilot separates development episode index 0 from primary held-out indices 1
and 2. These correspond to simulator seeds 1 versus 2 and 3. The policy is frozen before live
calls and will not be tuned using held-out outcomes. The model registry, configuration and
selected source trees (agent, routing and harness) are hashed. Development order is
strong/cheap/staged; held-out order
is reversed to reduce one simple time-order bias. It is not fully randomized or statistically
powered; provider load and stochastic model outputs remain limitations. There is no assumption
that mini should be part of a router.

```powershell
.\scripts\run.ps1 --config configs/routing-stages.yaml stage-benchmark --output runs/stage-feasibility-v1 --dry-run
.\scripts\run.ps1 --config configs/routing-stages.yaml stage-benchmark --output runs/stage-feasibility-v1
.\scripts\run.ps1 stage-report runs/stage-feasibility-v1
```

`comparison.json` separates both splits, verifies initial fingerprints, records complete-task
outcomes and work-phase model switches, and includes the original accounting for failed calls,
tool errors, budget stops and API errors. Reporting-only handoffs do not count as manipulation
switches. Unknown pricing remains unknown. Agent time includes tool execution but excludes
simulator startup. Infrastructure errors are retained, not silently rerun until they pass.
The work-switch metric includes the decision to call `finish_episode`; it must be read alongside
the native SDK calls to distinguish a completion decision from a change in the model executing
manipulation. The separate work-attribution artifact records those SDK calls by model.
Generate it after a run with `python scripts/analyze-stage-work.py runs/stage-feasibility-v1`.
It uses only standard-library modules and writes `reports/stage-work-attribution.json`.

Evidence of useful routing requires successful full tasks, actual work-phase delegation and
an observed success/time/model-use tradeoff against both fixed baselines. A matched failure
or a successful episode with no work handoff is not a routing success story. Two held-out
episodes can expose a bad design, but cannot establish robust reliability, noninferiority,
general model rankings or a causal benefit of switching. Promising results need more unseen
seeds and tasks; failures should identify whether the issue was perception, planning, execution,
handoff, premature completion, infrastructure or insufficient budget.

API-free validation of the native scene, grader's initial negative result and paired resets:
`wsl -d Ubuntu -- bash scripts/smoke-manipulation.sh`.

## Completed pilot, 2026-12-01

All nine episodes completed and passed the original full-task stacking grader. Both splits
have exactly matching initial-state fingerprints across policies. The frozen protocol, selected
execution-source hash and model-registry hash matched again after all live calls. There were
no API errors, unscored episodes or model-call budget stops. Tool errors were retained.

Primary held-out results (two seeds per policy):

| Measure | Always GPT-5.4 | Always GPT-4.1 | Stage router |
|---|---:|---:|---:|
| Complete-task successes | 2/2 | 2/2 | 2/2 |
| Mean agent time, seconds | 80.152 | 103.853 | 75.217 |
| Total GPT-5.4 requests | 16 | 0 | 15 |
| Total GPT-4.1 requests | 0 | 13 | 2 |
| Total input tokens | 333,912 | 199,655 | 334,362 |
| Total output tokens | 4,765 | 3,050 | 4,808 |
| Model time, seconds across both episodes | 84.084 | 61.257 | 71.904 |
| Tool error events | 0 | 1 | 1 |

Per-state agent seconds expose the variation hidden by the mean:

| Simulator seed | Always GPT-5.4 | Always GPT-4.1 | Stage router |
|---|---:|---:|---:|
| 2 | 71.546 | 153.931 | 67.545 |
| 3 | 88.757 | 53.774 | 82.888 |

The router was 6.16% faster than always GPT-5.4 on this tiny test split. It made one fewer
GPT-5.4 request and two GPT-4.1 requests: one fewer planning-model request, one more total
request, and slightly more total input/output tokens. This is not evidence of token or dollar
savings. Every policy passed both episodes, which cannot establish equal reliability. Timing
is sensitive to generated programs, native planner work, prefix caching and provider load.

The separate development episode showed the opposite timing result: always GPT-5.4 took
70.574 seconds, always GPT-4.1 took 86.923, and the router took 92.091. All passed. Those data
were not used to tune the policy, and are retained rather than hidden or pooled into the
predeclared primary split. Taken together, the results demonstrate functional feasibility and
mixed preliminary performance, not a robust routing advantage.

### What the handoffs actually did

The development trace shows GPT-5.4 executing `pick_verified`, GPT-4.1 attempting
`place_verified`, then GPT-5.4 regrasping and running a new placement plan. That is a real
multi-stage manipulation handoff. The public placement check reported failure, and the
independent full-task grader eventually passed the episode.

Both test episodes contained work-phase GPT-5.4 -> GPT-4.1 -> GPT-5.4 transitions. However,
the attributed SDK calls show that role labels did not enforce a planner/executor contract:

- On seed 2, GPT-4.1 inspected objects and place candidates but did not execute a motion.
- On seed 3, GPT-4.1 replanned and executed a grasp; GPT-5.4 then verified/lifted/placed.

Thus this is an observation-driven turn selector that can switch in both directions. It is not
yet a strict controller that assigns complete semantic subtasks to specialist models. Some
visual verification failures coexist with final physical task success, so escalating on those
signals can also add unnecessary work. AMP already executes validated plans deterministically
inside compound skills; putting another LLM in front of `run` alone does not establish value.

Next experiments should test explicit stage interfaces shared by every baseline and more unseen
states/tasks, then measure whether any model pair has complementary strengths. Keep the original
AMP tools and grader and compare against a single planning model using those same deterministic
skills. Mini is not required. This pilot cannot determine which router, pair or task family is
best, and it does not justify claiming that stage routing is automatically better than fallback.

Native records and frozen protocol: `runs/stage-feasibility-v1/`.
Machine-readable comparison: `runs/stage-feasibility-v1/comparison.json`.
Action attribution: `reports/stage-work-attribution.json`.
Validation: 28 unit/integration tests passed before the live experiment, the API-free native
stacking/reset check passed, all nine scored episodes passed, and final protocol/hash checks passed.
