"""Independent executable acceptance for the real GPU-headroom defect.

Run against a staged checkout. This checker is outside the model's edit boundary.
"""
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

root = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location("candidate_local_profile", root / "src/hive/local_profile.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
observed = []

def ram(arg):
    arg._obj.available = 8 * 1024**3
    return 1

for total, used, free in [(16384, 12000, 4000), (16384, 15000, 900), (16384, 2000, 14000)]:
    commands = []
    def run(argv, **kwargs):
        commands.append(argv)
        if argv[0] == "nvidia-smi":
            # Honor the columns actually requested, as the real CLI does.
            fields = next(x.split("=", 1)[1] for x in argv if x.startswith("--query-gpu=")).split(",")
            values = {"memory.total": total, "memory.used": used, "memory.free": free}
            return SimpleNamespace(stdout=", ".join(str(values[x]) for x in fields))
        return SimpleNamespace(stdout="INFO: No tasks are running which match the specified criteria.")
    with patch.object(module.subprocess, "run", run), patch.object(module.ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=ram)), create=True):
        measured = module.measure(root)
    assert measured["gpu_free_mib"] == free, measured
    assert measured["gpu_total_mib"] == total and measured["gpu_used_mib"] == used
    assert measured["ram_available_mib"] == 8192
    assert measured["obs_running"] is False
    observed.append({"sample": [total, used, free], "measured_free": measured["gpu_free_mib"], "query": commands[0]})
print(json.dumps({"passed": True, "checks": observed}))
