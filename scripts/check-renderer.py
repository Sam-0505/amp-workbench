"""Inspect AMP's actual EGL selection rather than assuming CUDA visibility implies rendering."""
import json

from amp.eval import egl

devices = egl.enumerate_devices()
gpus = egl.query_smi()
print(json.dumps({"egl_devices": devices}, indent=2))
try:
    mapping, how, _ = egl.resolve([gpu.uuid for gpu in gpus], devices=lambda: devices)
except egl.EglError as error:
    print(json.dumps({"amp_egl_selection": "unavailable", "reason": str(error)}))
    raise SystemExit(1)
print(json.dumps({"amp_egl_selection": "passed", "mapping": mapping, "method": how}))
