"""Load, reset, render and step the original AMP robosuite adapter without an LLM."""
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

from amp.benchmarks import capgym
from amp.robots.capgym.official_robosuite import RobosuiteAdapter

started = time.monotonic()
adapter = RobosuiteAdapter(task_set=capgym.task_set_of("cube_lifting"))
output = Path(__file__).resolve().parents[1] / ".local"
output.mkdir(parents=True, exist_ok=True)
try:
    adapter.load("cube_lifting")
    adapter.reset(0)
    first = adapter.observe()
    adapter.apply([*first.q, 0.0])
    frame = adapter.observe()
    camera = next(iter(frame.cameras.values()))
    if (camera.rgb.ndim != 3 or camera.rgb.shape[-1] != 3 or camera.depth is None
            or not np.isfinite(camera.depth).all() or adapter.sim_steps() < 1):
        raise RuntimeError("invalid camera output or simulator did not advance")
    Image.fromarray(camera.rgb).save(output / "simulator-smoke.png")
    report = {"simulator_smoke": "passed", "model_calls": 0,
              "task": "cube_lifting", "simulation_steps": adapter.sim_steps(),
              "rgb_shape": list(camera.rgb.shape), "depth_shape": list(camera.depth.shape),
              "duration_s": round(time.monotonic() - started, 2),
              "provenance": adapter.provenance()}
    (output / "simulator-smoke.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
finally:
    adapter.close()
