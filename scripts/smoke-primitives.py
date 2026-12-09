"""Verify real gripper-task resets and graders without using an LLM."""
import json

from amp.routing.primitive_adapter import PrimitiveAdapter

adapter = PrimitiveAdapter()
results = []
try:
    for task, command in (("open_gripper", 0.0), ("close_gripper", 1.0)):
        adapter.load(task)
        adapter.reset(0)
        assert adapter.success()[0] is False
        frame = adapter.observe()
        for _ in range(30):
            adapter.apply([*frame.q, command])
            if adapter.success()[0]:
                break
        if not adapter.success()[0]:
            raise RuntimeError(f"real simulator did not satisfy {task}")
        state = adapter.state_record()
        if state["task"] != task or state["grading_metrics"]["agent_steps"] < 1:
            raise RuntimeError("invalid dynamic grading diagnostic")
        results.append({"task": task, "passed": True, "physics_steps": adapter.sim_steps(),
                        "grading_metrics": state["grading_metrics"]})
    adapter.load("reach_up")
    adapter.reset(0)
    first = adapter.fingerprint()
    adapter.reset(0)
    if first is None or adapter.fingerprint() != first:
        raise RuntimeError("same-seed simulator reset is not reproducible")
    adapter.reset(1)
    if adapter.fingerprint() == first:
        raise RuntimeError("different trial seeds must produce different initial states")
    results.append({"task": "reset_reproducibility", "passed": True})
    print(json.dumps({"model_calls": 0, "results": results}, indent=2))
finally:
    adapter.close()
