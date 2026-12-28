"""Measure desktop headroom before an existing live resource lease.

Resident usage includes weights/KV/desktop; add only request headroom and reserve.
This never loads or unloads a model.
"""
import ctypes
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import time

CONFIG = Path(__file__).resolve().parents[2] / "configs/local_profile.json"


def cpu_sample(interval=0.2):
    """Measured idle logical cores, not the installed CPU count alone."""
    def times():
        values = [ctypes.c_ulonglong() for _ in range(3)]
        if not ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(v) for v in values)):
            raise OSError("CPU measurement failed")
        return [v.value for v in values]
    before = times()
    time.sleep(interval)
    after = times()
    idle, kernel, user = [b - a for a, b in zip(before, after)]
    total = kernel + user
    if total <= 0 or idle < 0 or idle > total:
        raise ValueError("CPU measurement is not a finite interval")
    logical = os.cpu_count()
    if not logical:
        raise ValueError("logical CPU count unavailable")
    return {"cpu_logical": logical, "cpu_idle_cores": logical * idle / total,
            "cpu_sample_s": interval}


def physical_demand(value):
    """Validate explicit incremental demand; absent means the legacy GPU profile."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"device", "ram_mib", "cpu_threads", "gpu_mib"}:
        raise ValueError("physical demand must name device, RAM, CPU threads and optional GPU memory")
    if value.get("device") not in ("cpu", "gpu"):
        raise ValueError("physical demand device must be cpu or gpu")
    for key in ("ram_mib", "cpu_threads"):
        if type(value.get(key)) is not int or value[key] < 0:
            raise ValueError(f"physical demand {key} must be a non-negative integer")
    if "gpu_mib" in value and (type(value["gpu_mib"]) is not int or value["gpu_mib"] < 0):
        raise ValueError("physical demand gpu_mib must be a non-negative integer")
    if value["device"] == "cpu" and value.get("gpu_mib", 0):
        raise ValueError("CPU demand cannot reserve GPU memory")
    return dict(value)


def obs_running():
    """OBS is open. Raises when that cannot be told; a background caller treats that as open."""
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, check=True, timeout=5).stdout.lower()
        return '"obs64.exe"' in out
    found = 0
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            if comm.read_text().strip() == "obs": return True
            found += 1
        except OSError:
            continue   # the process ended while we looked
    if not found: raise OSError("no readable process list")
    return False


def measure(root, *, cpu=False):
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
    return {"at": time.time(), "gpu_total_mib": total, "gpu_used_mib": used,
            "gpu_free_mib": free, "ram_available_mib": mem.available // (1024 * 1024),
            "disk_free_mib": shutil.disk_usage(root).free // (1024 * 1024), "obs_running": obs_running(),
            **(cpu_sample() if cpu else {})}


def check(root, category, sample=None, demand=None):
    demand = physical_demand(demand)
    cfg = json.loads(CONFIG.read_text())
    sample = (measure(root, cpu=True) if demand and demand["device"] == "cpu" else measure(root)) if sample is None else sample
    if category == "local_training" and sample["obs_running"]:
        raise ValueError("interactive OBS profile excludes concurrent training")
    if demand and demand["device"] == "cpu":
        idle = sample.get("cpu_idle_cores")
        if not isinstance(idle, (int, float)) or not math.isfinite(idle) or idle < demand["cpu_threads"]:
            raise ValueError(f"desktop profile: measured idle CPU cores {idle} below required {demand['cpu_threads']}")
        if demand["cpu_threads"] and sample["obs_running"]:
            raise ValueError("interactive OBS profile excludes concurrent CPU-heavy work")
    dimensions = [("ram_available_mib", cfg["ram_reserve_mib"] + (demand or {}).get("ram_mib", 0)),
                  ("disk_free_mib", cfg["disk_reserve_mib"])]
    if not demand or demand["device"] == "gpu":
        dimensions.insert(0, ("gpu_free_mib", cfg["gpu_reserve_mib"] + max(cfg["incremental_request_mib"], (demand or {}).get("gpu_mib", 0))))
    for dimension, required in dimensions:
        if sample[dimension] < required:
            raise ValueError(f"desktop profile: {dimension} {sample[dimension]} below required {required}")
    return {"profile": "interactive_obs" if sample["obs_running"] else "interactive", "measured": sample,
            "limits": cfg, "resident_policy": "keep current base; one heavy lease per device; no automatic model swaps" if demand else "keep current base; one heavy lease; no automatic model swaps",
            **({"physical_demand": demand} if demand else {})}
