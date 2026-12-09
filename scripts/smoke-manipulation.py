"""Validate the native stacking scene and paired resets without model calls."""
import json
from amp.routing.manipulation_adapter import PairedRobosuiteAdapter
from amp.routing.manipulation_tasks import TASK_SET

adapter = PairedRobosuiteAdapter(task_set=TASK_SET)
try:
    adapter.load("cube_stack")
    adapter.reset(0)
    first = adapter.fingerprint()
    assert first and not adapter.success()[0]
    adapter.reset(0)
    assert adapter.fingerprint() == first, "same-seed native resets must match"
    adapter.reset(1)
    assert adapter.fingerprint() != first, "different seeds must change the scene"
    assert not adapter.success()[0]
    print(json.dumps({"task": "cube_stack", "model_calls": 0,
                      "same_seed_fingerprint": "passed", "different_seed_fingerprint": "passed",
                      "grader": "original_capx_task_completed", "horizon": adapter.horizon()}))
finally:
    adapter.close()
