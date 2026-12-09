"""Find the WSL EGL device that actually renders on this NVIDIA GPU; save project-local settings."""
import os
import re
import subprocess
from pathlib import Path

if "microsoft" not in Path("/proc/sys/kernel/osrelease").read_text().lower():
    raise SystemExit("This helper is only for WSL.")
env = dict(os.environ, GALLIUM_DRIVER="d3d12", MESA_D3D12_DEFAULT_ADAPTER_NAME="NVIDIA",
           LD_LIBRARY_PATH="/usr/lib/wsl/lib" + (":" + os.environ["LD_LIBRARY_PATH"]
                                                if os.environ.get("LD_LIBRARY_PATH") else ""))
names = subprocess.check_output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                                text=True).strip().splitlines()
if len(names) != 1:
    raise SystemExit("Automatic configuration supports exactly one NVIDIA GPU.")
probe = subprocess.run(["eglinfo", "-B"], env=env, capture_output=True, text=True, timeout=30)
sections = re.split(r"Device #(\d+):", probe.stdout)
chosen = None
for number, text in zip(sections[1::2], sections[2::2]):
    if f"OpenGL core profile renderer: D3D12 ({names[0]})" in text:
        chosen = int(number)
        break
if chosen is None:
    raise SystemExit("No EGL device rendered on the detected NVIDIA GPU; no settings changed.")
target = Path(__file__).resolve().parents[1] / ".local/renderer.env"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(
    '# Generated after verifying the NVIDIA renderer with eglinfo. WSL only.\n'
    'export GALLIUM_DRIVER=d3d12\n'
    'export MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA\n'
    'export LD_LIBRARY_PATH="/usr/lib/wsl/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
    f'export AMP_EGL_DEVICE_MAP={chosen}\n', encoding="utf-8")
print(f"Verified D3D12 ({names[0]}) on EGL device {chosen}. Settings: {target}")
