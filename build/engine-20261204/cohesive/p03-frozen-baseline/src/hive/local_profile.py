"""Measure desktop headroom before an existing live resource lease.

Resident usage includes weights/KV/desktop; add only request headroom and reserve.
This never loads or unloads a model.
"""
import ctypes
import json
from pathlib import Path
import shutil
import subprocess
import time

CONFIG = Path(__file__).resolve().parents[2] / "configs/local_profile.json"


def measure(root):
    raw = subprocess.run(["nvidia-smi", "--query-gpu=memory.total,memory.used,memory.free", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True, timeout=5).stdout.strip().splitlines()
    if len(raw) != 1:
        raise ValueError("profile requires one measured GPU")
    total, used, free = [int(x.strip()) for x in raw[0].split(",")]
    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in
                    ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]
    mem = Memory(); mem.length = ctypes.sizeof(mem)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        raise OSError("RAM measurement failed")
    processes = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV", "/NH"],
                               capture_output=True, text=True, check=True, timeout=5).stdout.lower()
    return {"at": time.time(), "gpu_total_mib": total, "gpu_used_mib": used,
            "gpu_free_mib": free, "ram_available_mib": mem.available // (1024 * 1024),
            "disk_free_mib": shutil.disk_usage(root).free // (1024 * 1024), "obs_running": '"obs64.exe"' in processes}


def check(root, category, sample=None):
    cfg = json.loads(CONFIG.read_text())
    sample = measure(root) if sample is None else sample
    if category == "local_training" and sample["obs_running"]:
        raise ValueError("interactive OBS profile excludes concurrent training")
    for dimension, required in (("gpu_free_mib", cfg["gpu_reserve_mib"] + cfg["incremental_request_mib"]),
                                ("ram_available_mib", cfg["ram_reserve_mib"]), ("disk_free_mib", cfg["disk_reserve_mib"])):
        if sample[dimension] < required:
            raise ValueError(f"desktop profile: {dimension} {sample[dimension]} below required {required}")
    return {"profile": "interactive_obs" if sample["obs_running"] else "interactive", "measured": sample,
            "limits": cfg, "resident_policy": "keep current base; one heavy lease; no automatic model swaps"}
