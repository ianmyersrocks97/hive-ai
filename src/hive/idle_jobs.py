"""Idle jobs: which background job may run right now, and running it. The supervisor calls `run_one` at an idle boundary; there is no second loop or queue.

Tier          needs                                      beside OBS
LIGHT_SLEEP   nothing (idle priority, no GPU)            yes, if the job allows it
DEEP_SLEEP    no input for 30 min                        yes, if the job allows it and GPU and encoder both have headroom
DREAM_COMPUTE no input for 2 h, or the dream window      never

A job is `python -m hive.<module> ... --store ROOT` in a child process. Work that yields is killed, so every job must commit its own steps and resume.
The child and everything it starts are contained (hive.contained): STOP, a timeout, the switch, a normal end or a dead supervisor ends all of it.
Exit 75 means "not now, try later" (a model is not loaded, a budget is used up): that is waiting, not failing.
Anything that cannot be measured counts as busy."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import contained
from . import local_profile as LP
from .operator_runtime import _sha, _txn

CONFIG = Path(__file__).resolve().parents[2] / "configs" / "idle_jobs.json"
STATE, ORDER, PACE = "idle/job/", "sleep/order/", "idle/pace/"
DEFERRED = 75   # EX_TEMPFAIL
TIERS = {"LIGHT_SLEEP": 0, "DEEP_SLEEP": 1800, "DREAM_COMPUTE": 7200}   # seconds without input
GPU_POLL_S, POLL_S, RETRY_S, KEEP_RUNS = 5, .05, 900, 20
_WINDOW = re.compile(r"([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)")


# ---------------------------------------------------------------- manifests
def _need(ok, what):
    if not ok:
        raise ValueError(f"idle job manifest: {what}")


def _num(x, low, high): return type(x) in (int, float) and low <= x <= high
def _is_window(w): return isinstance(w, str) and bool(_WINDOW.fullmatch(w))


def _job(j):
    _need(isinstance(j, dict) and set(j) == {"job_id", "name", "tier", "priority", "allow_during_obs", "resources", "schedule", "execution"}, "wrong or missing fields")
    r, s, e = j["resources"], j["schedule"], j["execution"]
    _need(isinstance(j["job_id"], str) and re.fullmatch(r"hive\.[a-z0-9_.]{1,80}", j["job_id"]), "job_id")
    _need(isinstance(j["name"], str) and j["name"], "name")
    _need(j["tier"] in TIERS and _num(j["priority"], 0, 100) and type(j["allow_during_obs"]) is bool, "tier, priority or allow_during_obs")
    _need(isinstance(r, dict) and set(r) <= {"requires_gpu", "min_vram_gb", "max_gpu_temp_c"} and type(r.get("requires_gpu")) is bool, "resources")
    _need(not r["requires_gpu"] or (_num(r.get("min_vram_gb"), 0, 16) and _num(r.get("max_gpu_temp_c"), 30, 90)), "a GPU job needs min_vram_gb and max_gpu_temp_c")
    _need(not (r["requires_gpu"] and j["tier"] == "LIGHT_SLEEP"), "light sleep never uses the GPU")
    _need(not (j["allow_during_obs"] and j["tier"] == "DREAM_COMPUTE"), "dream compute never runs beside OBS")
    _need(isinstance(s, dict) and set(s) == {"min_interval_hours", "preferred_window", "timeout_seconds"} and _num(s["min_interval_hours"], .25, 24 * 90)
          and _num(s["timeout_seconds"], .1, 8 * 3600) and (s["preferred_window"] == "any_idle" or _is_window(s["preferred_window"])), "schedule")
    c = e.get("command") if isinstance(e, dict) else None
    _need(isinstance(c, list) and c and all(isinstance(x, str) for x in c) and re.fullmatch(r"hive\.[a-z0-9_.]+", c[0])
          and set(e) == {"command", "max_retries"} and type(e["max_retries"]) is int and 1 <= e["max_retries"] <= 10, "execution: only `python -m hive.<module>`")
    return j


def load(path=None):
    if path is None:
        env_cfg = os.environ.get("HIVE_IDLE_JOBS_CONFIG", "").strip()
        target = Path(env_cfg) if env_cfg else CONFIG
    else:
        target = Path(path)
    cfg = json.loads(target.read_text(encoding="utf-8"))
    _need(isinstance(cfg, dict) and set(cfg) == {"schema", "enabled", "dream_window", "obs_headroom_percent", "staging_root", "jobs"} and cfg["schema"] == "hive-idle-jobs-v1", "file")
    _need(type(cfg["enabled"]) is bool, "enabled")   # the owner's switch: false = no idle job starts, whatever the hold says
    _need(cfg["dream_window"] is None or _is_window(cfg["dream_window"]), "dream_window")
    _need(_num(cfg["obs_headroom_percent"], 10, 90) and (cfg["staging_root"] is None or isinstance(cfg["staging_root"], str)), "obs_headroom_percent or staging_root")
    _need(isinstance(cfg["jobs"], list), "jobs")
    jobs = [_job(j) for j in cfg["jobs"]]
    _need(len({j["job_id"] for j in jobs}) == len(jobs), "duplicate job_id")
    return cfg


def in_window(window, now):
    t = time.localtime(now)
    a, b, c, d = map(int, _WINDOW.fullmatch(window).groups())
    at, start, end = t.tm_hour * 60 + t.tm_min, a * 60 + b, c * 60 + d
    return start <= at < end if start <= end else at >= start or at < end


# ---------------------------------------------------------------- measuring this PC
def idle_seconds():
    """Seconds since the last key or mouse input, or None when this PC cannot say."""
    if os.name != "nt":
        global _logind
        at, answer = _logind
        if at is None or time.monotonic() - at > 1:
            at, answer = _logind = time.monotonic(), _logind_idle_seconds()
        return answer

    class Info(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
    info = Info(ctypes.sizeof(Info), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) / 1000


_logind = (None, None)   # (asked at, answer): a running job asks 20 times a second, and each answer costs three processes


def _ask(*argv):
    return subprocess.run(argv, capture_output=True, text=True, check=True, timeout=5).stdout


def _logind_idle_seconds():
    """Linux: how long logind has called this machine AND its desktop idle, or None when it cannot say.
    GNOME sets the hint once its screen-blank delay has passed, so this reads low by that delay, and never idle when blanking is off."""
    try:
        mono = "IdleSinceHintMonotonic"
        hint, since = _ask("busctl", "--system", "get-property", "org.freedesktop.login1", "/org/freedesktop/login1",
                           "org.freedesktop.login1.Manager", "IdleHint", mono).split("\n")[:2]
        if hint != "b true":
            return 0 if hint == "b false" else None
        stamps, desktops = [int(since.removeprefix("t "))], 0
        for line in _ask("loginctl", "list-sessions", "--no-legend").splitlines():
            s = dict(x.split("=", 1) for x in _ask("loginctl", "show-session", line.split()[0], "-p", "Type", "-p", "Class", "-p", "Active",
                                                   "-p", "IdleHint", "-p", mono).splitlines())
            if s["Type"] in ("wayland", "x11") and s["Class"] == "user" and s["Active"] == "yes":
                if s["IdleHint"] != "yes":
                    return 0
                stamps.append(int(s[mono]))
                desktops += 1
        # without a desktop session nothing reports input, and logind calls such a machine idle
        if not desktops or min(stamps) <= 0:
            return None
        return max(0, time.clock_gettime(time.CLOCK_MONOTONIC) - max(stamps) / 1e6)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError):
        return None


def gpu():
    """{gpu, encoder, free_mib, temp}; None when it cannot be read."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,utilization.encoder,memory.free,temperature.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, check=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return dict(zip(("gpu", "encoder", "free_mib", "temp"), map(int, out.strip().splitlines()[0].split(",")), strict=True))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def obs_open():
    try:
        return LP.obs_running()
    except Exception:
        return True


def quiet(job, cfg, now):
    """The part that must react at once: is the person still away?"""
    need = TIERS[job["tier"]]
    if not need or (job["tier"] == "DREAM_COMPUTE" and cfg["dream_window"] and in_window(cfg["dream_window"], now)):
        return True
    idle = idle_seconds()
    return idle is not None and idle >= need


def why_not(job, cfg, *, starting=True):
    """OBS and the graphics card. None = go. VRAM is only asked before the start: afterwards the job itself holds it."""
    # ponytail: OBS open counts as live; ask obs-websocket for the real state if dream compute waits too often.
    obs, r = obs_open(), job["resources"]
    if obs and not job["allow_during_obs"]:
        return "OBS is open"
    if not r["requires_gpu"] and (not obs or job["tier"] == "LIGHT_SLEEP"):
        return None
    g = gpu()
    if g is None:
        return "the graphics card could not be measured"
    # a running GPU job raises the GPU figure itself, so from then on only the encoder is telling
    load_ = g["encoder"] if r["requires_gpu"] and not starting else max(g["gpu"], g["encoder"])
    if obs and load_ > 100 - cfg["obs_headroom_percent"]:
        return "OBS needs the graphics card"
    if r["requires_gpu"] and g["temp"] > r["max_gpu_temp_c"]:
        return "the graphics card is hot"
    if r["requires_gpu"] and starting and g["free_mib"] < r["min_vram_gb"] * 1024:
        return "not enough free graphics memory"
    return None


# ---------------------------------------------------------------- choosing and running
def due(s, cfg, now):
    out = []
    for j in cfg["jobs"]:
        st, sch = s.get(STATE + j["job_id"], {}), j["schedule"]
        every = sch["min_interval_hours"] * 3600 * s.get(PACE + j["job_id"], {}).get("times", 1)   # slower when its drafts are not used (idle_work.usefulness)
        if st.get("quarantined") or now - st.get("last_ok", 0) < every or now - max(st.get("last_fail", 0), st.get("last_wait", 0)) < RETRY_S:
            continue
        if sch["preferred_window"] == "any_idle" or in_window(sch["preferred_window"], now):
            out.append(j)
    return sorted(out, key=lambda j: (-j["priority"], j["job_id"]))


def _settle(s, job, run, now):
    """Record the run. Repeated failures -> quarantine and one work order. Yielding and waiting are not failing."""
    key = STATE + job["job_id"]
    with _txn(s):
        st = s.get(key, {})
        st["runs"] = (st.get("runs", []) + [run])[-KEEP_RUNS:]
        if run["result"] == "ok":
            st.update(last_ok=now, fails=0)
        elif run["result"] == "deferred":
            st["last_wait"] = now
        elif run["result"] != "yielded":
            st.update(last_fail=now, fails=st.get("fails", 0) + 1)
            if st["fails"] >= job["execution"]["max_retries"]:
                st["quarantined"] = True
                s.set(ORDER + _sha(job["job_id"])[:16], {
                    "objective": f"Repair the idle job {job['job_id']}: it failed {st['fails']} times in a row", "capability": job["job_id"], "frequency": st["fails"],
                    "constraints": ["propose only", "no paid calls", "independent check before use"], "evidence": [key], "max_tokens": 4096, "state": "PROPOSED"})
        s.set(key, st)


def release(s, job_id):
    """The owner says a quarantined job may try again."""
    with _txn(s):
        st = s.get(STATE + job_id)
        if not st:
            raise KeyError(job_id)
        st.update(quarantined=False, fails=0, last_fail=0)
        s.set(STATE + job_id, st)


def _command(s, job):
    return [sys.executable, "-m", *job["execution"]["command"], "--store", str(s.root)]


def _child(s, job, log):
    """-> (Popen, end): see contained.start."""
    low = {"creationflags": subprocess.IDLE_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"preexec_fn": lambda: os.nice(15)}
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(Path(__file__).resolve().parents[1]), *filter(None, [os.environ.get("PYTHONPATH")])]))
    return contained.start(_command(s, job),
                            stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, **low)


def run_one(s, cfg, waiting, clock=time.time, off=lambda: False):
    """Run the first due job that may run now. -> its run record, or None when nothing did. off() = the owner switched the jobs off meanwhile."""
    if not cfg["enabled"]:
        return None
    now = clock()
    job = next((j for j in due(s, cfg, now) if quiet(j, cfg, now) and why_not(j, cfg) is None), None)
    if job is None or waiting():
        return None
    start = looked = time.monotonic()
    reason = result = None
    with tempfile.TemporaryFile() as log:
        p, end = _child(s, job, log)
        try:
            while p.poll() is None:
                t = time.monotonic()
                if t - start > job["schedule"]["timeout_seconds"]:
                    result = "timeout"
                elif off():
                    result, reason = "yielded", "switched off"
                elif waiting():
                    result, reason = "yielded", "work is waiting"
                elif not quiet(job, cfg, clock()):
                    result, reason = "yielded", "someone is using the PC"
                elif t - looked >= GPU_POLL_S:
                    looked, reason = t, why_not(job, cfg, starting=False)
                    result = "yielded" if reason else None
                if result:
                    break
                time.sleep(POLL_S)
        finally:   # also when the supervisor itself is stopped: never leave a job behind
            try:
                end()   # also after a normal finish: nothing the job started stays behind
            except contained.Leftover as e:
                result, reason = "failed", str(e)   # whatever ended the job: never report it done or merely yielded with something alive
        if result is None:
            result = {0: "ok", DEFERRED: "deferred"}.get(p.returncode, "failed")
        if result in ("failed", "deferred") and not reason:
            log.seek(max(0, log.seek(0, 2) - 400))
            reason = log.read().decode("utf-8", "replace").strip()
    run = {"job_id": job["job_id"], "at": now, "result": result, "seconds": round(time.monotonic() - start, 2), **({"why": reason} if reason else {})}
    _settle(s, job, run, clock())
    return run
