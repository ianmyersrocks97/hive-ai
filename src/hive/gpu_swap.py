"""One owner of the GPU between the everyday model and any other team member that needs the card (configs/model_dispatch.json "roster"/"on_demand").

The 16 GB card holds one big model. A HexGenieOS adapter module does the actual start/stop (scaffold.gateway.big_model for Basalt,
scaffold.gateway.lms_lane for LM Studio members; contract `start|stop|status <id> <context>`, both unload and restore the everyday model);
this module decides WHEN, across HIVE processes:
  session(backend)  run a job on that member: queue, load once, share the load (same-model jobs go first), stop after a bounded idle time (at once on failure or cancel)
  group()           keep one load across the sessions of this block
  resident()        a job on the everyday model: never overlaps a swap
  beside(backend)   a small member that fits next to the everyday model: no swap; unloaded afterwards only if this call caused the load
  interactive(...)  which model a desktop or urgent request may use right now; never waits, never swaps
Only an approved member is ever loaded or handed out. Ownership is an OS file lock (freed by the OS when the holder dies); users and waiters are
locked marker files. A state file left by a dead owner is recovered (stop = everyday model back) by the next caller, or by `python -m hive.gpu_swap restore`.
Only an instance HIVE can prove it started is ever stopped: before `start` HIVE writes a random owner token to its state file and passes it to the
adapter, which keeps it and reports it in `status`. An instance with any other (or no) token is left running (swap_not_ours); stop it yourself with
`python -m <adapter module> stop` in HexGenieOS, then run `restore`."""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import m2_model as M
from . import model_dispatch as MD
from . import roster

ROOT = Path(__file__).resolve().parents[2]
POLL_S = 1.0
BASALT = "scaffold.gateway.big_model"


class SwapError(RuntimeError):
    """`code` is one of swap_queue_timeout | swap_in_progress | swap_start_failed (retryable), or swap_restore_failed | swap_not_ours (stop: nothing may be assumed loaded)."""

    def __init__(self, code, detail):
        super().__init__(f"{code}: {detail}")
        self.code = code


def settings(cfg=None):
    return MD.load(cfg)["on_demand"]


def on_demand_ids(cfg=None):
    """Every member that needs the card to itself: the always-on-demand backends plus joined roster swap members."""
    try:
        cfg = MD.load(cfg)
        flagged = [e["id"] for e in cfg["backends"]["list"] if e.get("on_demand")]
        return flagged + [i for i in roster.ids(cfg) if i not in flagged and roster.is_swap(i, cfg)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def state_dir(cfg=None):
    return Path(os.environ.get("HIVE_SWAP_DIR") or settings(cfg)["state_dir"])


def possible(cfg=None):
    """False while the feature has never been used: no swap member has an activated approval and nothing ever swapped here. Then no file is created."""
    try:
        cfg = MD.load(cfg)
        ids = on_demand_ids(cfg)
        return bool(ids) and (any(roster.joined(i, cfg) for i in ids) or state_dir(cfg).is_dir())
    except (OSError, ValueError, KeyError, TypeError):
        return False


def lanes_held(cfg=None):
    """HexGenieOS engines that hold the card or were not cleanly stopped: each keeps a state file for as long as it does, also when started by hand."""
    folder = Path(os.environ.get("HIVE_SWAP_DIR") or settings(cfg)["lane_state_dir"])  # an isolated run looks at its own folder only
    return sorted(p.name for p in folder.glob("hexgenie-*.json") if p.name == "hexgenie-local-big.json" or p.name.endswith("-lane.json"))


def running(cfg=None):
    """The member HIVE currently holds the card for (loaded or loading), else None."""
    d = state_dir(cfg)
    return (_state(d) or {}).get("backend") if d.is_dir() else None


def borrowed(cfg=None):
    """Whether the current tenant was started by someone else."""
    return bool((_state(state_dir(cfg)) or {}).get("borrowed"))


def adapter(backend, cfg=None):
    return (roster.entry(backend, cfg) or {}).get("adapter") or BASALT


def _adapters(cfg):
    return list(dict.fromkeys(adapter(i, cfg) for i in on_demand_ids(cfg)))


# ---------------------------------------------------------------- locks and markers
def _try_lock(path):
    """An open fd holding an exclusive OS lock on `path`, or None when someone else holds it."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


@contextlib.contextmanager
def _marker(d, kind):
    path = d / f"{kind}-{os.getpid()}-{uuid.uuid4().hex[:8]}.lock"
    fd = _try_lock(path)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        with contextlib.suppress(OSError):
            path.unlink()


def _live(d, kind):
    """Markers of `kind` still held by a live process; dead ones are removed."""
    n = 0
    for path in d.glob(f"{kind}-*.lock"):
        try:
            fd = _try_lock(path)
        except OSError:  # being created or removed right now: count it
            n += 1
            continue
        if fd is None:
            n += 1
        else:
            os.close(fd)
            with contextlib.suppress(OSError):
                path.unlink()
    return n


def _state(d):
    try:
        return json.loads((d / "swap.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"backend": None, "phase": "unknown", "jobs": 0}


def _write(d, state):
    tmp = d / f"swap.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, d / "swap.json")


# ---------------------------------------------------------------- HexGenieOS adapters (the only things that touch the GPU)
def _big(verb, cfg, timeout, owner=None, target=None, module=None):
    """(returncode, stdout+stderr) of `python -m <adapter> <verb> [id context]`; raises subprocess.TimeoutExpired (the child is killed).
    `owner` (start only) is the token the adapter records with the instance it starts."""
    s = settings(cfg)
    root = os.environ.get("HIVE_HEXGENIE_ROOT") or s["hexgenie_root"]
    module = module or adapter(target, cfg)
    extra = [target, str((roster.entry(target, cfg) or {}).get("context") or 4096)] if target else []
    log = state_dir(cfg) / f"big-model-{verb}.log"
    env = {k: v for k, v in os.environ.items() if k != "HIVE_SWAP_OWNER"}
    if owner:
        env["HIVE_SWAP_OWNER"] = owner
    with open(log, "wb") as out:  # a file, not a pipe: the model server outlives `start` and must not hold our pipe open
        rc = subprocess.run([s["python"], "-B", "-m", module, verb, *extra], cwd=root, stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env,
                            timeout=timeout, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
    return rc, log.read_text(encoding="utf-8", errors="replace")


def run_job(backend, work, cfg=None):
    """One job on a member with a `runner` (HexGenieOS media_lane run). Inside a session() it uses the engine HIVE loaded, proven by the owner token."""
    if bad := roster.problems(backend, cfg, check=False):
        raise M.Refused(f"{backend} is not an approved team member, nothing was run: {'; '.join(bad)}")
    if roster.is_swap(backend, cfg) and not in_session(backend):
        raise M.Refused(f"{backend} needs the card: run it inside a session()")
    s, d = settings(cfg), state_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "HIVE_SWAP_OWNER"}
    if in_session(backend):
        env["HIVE_SWAP_OWNER"] = _state(d)["token"]
    with tempfile.TemporaryDirectory(dir=d, prefix="job-", ignore_cleanup_errors=True) as t:
        job, log = Path(t) / "job.json", Path(t) / "run.log"
        job.write_text(json.dumps(work), encoding="utf-8")
        with open(log, "wb") as out:
            rc = subprocess.run([s["python"], "-B", "-m", roster.entry(backend, cfg)["runner"], "run", backend, str(job)],
                                cwd=os.environ.get("HIVE_HEXGENIE_ROOT") or s["hexgenie_root"], stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env,
                                timeout=s["media_timeout_s"], check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
        text = log.read_text(encoding="utf-8", errors="replace")
    line = next((x for x in reversed(text.splitlines()) if x.startswith('{"engine"')), None)
    if rc or not line:
        raise RuntimeError(f"{backend} job failed (exit {rc}): {text.strip()[-400:]}")
    result = json.loads(line)
    if result["engine"] != backend or not Path(result["output"]).is_file():
        raise RuntimeError(f"{backend} reported no output file: {line[:300]}")
    return result


def _status(cfg, target=None, module=None):
    _, text = _big("status", cfg, 120, target=target, module=module)
    start = text.find("{")
    return json.loads(text[start:text.rfind("}") + 1])


def _ours(state, now):
    """HIVE's own state proves HIVE started the instance `status` reports: same owner token."""
    token = (state or {}).get("token")
    return bool(token) and now.get("owner") == token


def _stop_locked(d, cfg):
    """Stop the member HIVE started and give the everyday one back. Caller holds the owner lock. An instance HIVE cannot prove it started is
    left running and reported (swap_not_ours). The state file is kept whenever the everyday model is not proven back."""
    state = _state(d)
    if state and state.get("borrowed"):  # adopted a running instance: not ours to stop
        with contextlib.suppress(FileNotFoundError):
            (d / "swap.json").unlink()
        return
    if state:
        _write(d, dict(state, phase="stopping"))
        deadline = time.monotonic() + settings(cfg)["guest_wait_s"]
        while _live(d, "guest") and time.monotonic() < deadline:
            time.sleep(POLL_S)
    try:
        target = (state or {}).get("backend")
        for module in [adapter(target, cfg)] if target else _adapters(cfg):
            now = _status(cfg, target=target, module=module)
            if (now.get("started") or now.get("port_open")) and not _ours(state, now):
                if state:
                    _write(d, dict(state, phase="foreign"))
                raise SwapError("swap_not_ours", f"a model is up (pids {now.get('pids')}) that HIVE cannot tie to its own start: left running, the everyday "
                                f"model is NOT restored. Stop it with `python -m {module} stop` in HexGenieOS (a server started without that "
                                "helper: close it yourself), then run `python -m hive.gpu_swap restore`.")
        if state is None:
            return  # HIVE started nothing and nothing is up
        # also when nothing shows as up: `stop` is then a no-op, and it is refused while a start of ours is still running
        rc, text = _big("stop", cfg, settings(cfg)["stop_timeout_s"], target=target, module=None if target else _adapters(cfg)[0])
        after = _status(cfg, target=target, module=None if target else _adapters(cfg)[0])
        if rc or after.get("started") or after.get("port_open"):
            raise ValueError(f"stop exit {rc}: {text.strip()[-300:]}")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise SwapError("swap_restore_failed", f"{type(e).__name__}: {str(e)[:400]}. Run `python -m hive.gpu_swap restore` after fixing the cause.") from None
    with contextlib.suppress(FileNotFoundError):
        (d / "swap.json").unlink()
    if target:
        _settle_stopped(target, state)


def _settle_stopped(target, state):
    """The server process of `target` is proven gone, so nothing it was asked can still be running: end its uncertain lane leases (charged in full).
    Best effort: a lease that cannot be read stays held, which is the safe side."""
    from . import resource_leases as RL
    try:
        if M._gate_state() == "active":
            RL.settle_stopped_lane(target, {"kind": "lane_stopped", "backend": target, "token": state.get("token"), "at": time.time()})
    except Exception as e:  # noqa: BLE001 - accounting must never undo a proven restore
        print(f"gpu_swap: lane leases of {target} stay held: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)


def _start_locked(d, cfg, backend):
    """Load `backend` (or adopt one somebody else started, which is then never stopped by us). Any failure restores the everyday model."""
    now = _status(cfg, target=backend)
    if now.get("started") or now.get("port_open"):
        if now.get("healthy") is not True or now.get("loaded") is False:  # loaded False = the lane is up with a different member
            raise SwapError("swap_start_failed", f"the lane is already up but unhealthy or not serving {backend}: {now.get('problems')}")
        _write(d, {"backend": backend, "phase": "ready", "jobs": 0, "borrowed": True})
        return
    if "owner" not in now:
        raise SwapError("swap_start_failed", "this HexGenieOS adapter does not record who started the model: HIVE could never prove it may stop it. Nothing was started.")
    token = uuid.uuid4().hex
    state = {"backend": backend, "phase": "loading", "jobs": 0, "token": token}
    _write(d, state)  # before the call: a killed process leaves the proof of ownership to recover with
    try:
        rc, text = _big("start", cfg, settings(cfg)["start_timeout_s"], owner=token, target=backend)
        after = _status(cfg, target=backend)
        if rc or after.get("healthy") is not True or not _ours(state, after):
            raise ValueError(f"start exit {rc}, healthy={after.get('healthy')}, ours={_ours(state, after)}: {text.strip()[-300:]}")
    except BaseException as e:
        _stop_locked(d, cfg)  # raises (and keeps the state) when the everyday model cannot be proven back
        if isinstance(e, Exception):
            raise SwapError("swap_start_failed", f"{type(e).__name__}: {str(e)[:400]}") from None
        raise
    _write(d, dict(state, phase="ready"))


# ---------------------------------------------------------------- the owner (one per process)
_own = {"fd": None, "thread": None, "depth": 0, "group": 0, "cfg": None}


def wants(on_demand, stub_endpoint):
    """Whether this call needs a real load: never for a stub endpoint."""
    return on_demand and not stub_endpoint


def holding():
    """This THREAD owns the swap. Any other thread waits on the file lock like another process."""
    return _own["fd"] is not None and _own["thread"] == threading.get_ident()


def in_session(backend):
    """This thread is inside a session() on `backend` right now: the model is loaded for it."""
    return holding() and _own["depth"] > 0 and (_state(state_dir(_own["cfg"])) or {}).get("backend") == backend


def _release():
    fd, _own["fd"] = _own["fd"], None
    if fd is not None:
        os.close(fd)


def _finish(stop_now):
    """After a job: stop now, hand the load to a queued job, or wait up to idle_s for one and then stop."""
    cfg = _own["cfg"]
    d = state_dir(cfg)
    try:
        s = settings(cfg)
        deadline = time.monotonic() + s["idle_s"]
        while not stop_now:
            state = _state(d) or {}
            if state.get("jobs", 0) >= s["max_jobs_per_load"] or _live(d, "reswait"):
                break
            if _live(d, "bigwait"):
                return  # stays loaded; the waiter takes the owner lock
            if time.monotonic() >= deadline:
                break
            time.sleep(POLL_S)
        _stop_locked(d, cfg)
    finally:
        _release()


def _want(backend):
    """Marker kind of a job waiting for `backend`."""
    return "bigwait-" + "".join(ch if ch.isalnum() else "_" for ch in backend) + "~"


def _acquire(backend, cfg):
    d = state_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + settings(cfg)["queue_wait_s"]
    with _marker(d, _want(backend)):
        while True:
            fd = _try_lock(d / "owner.lock")
            if fd is not None:
                state = _state(d)
                loaded = state is not None and state.get("phase") == "ready" and state.get("backend") == backend
                # never start while a job is using the everyday model; a waiting everyday job goes first when a new load would be needed
                # jobs for the model already on the card are batched before a different one is loaded (bounded by max_jobs_per_load)
                batch = (not loaded and state is not None and state.get("backend") and state.get("jobs", 0) < settings(cfg)["max_jobs_per_load"]
                         and _live(d, _want(state["backend"])))
                if not _live(d, "resident") and (loaded or not (_live(d, "reswait") or batch)):
                    break
                os.close(fd)
            if time.monotonic() >= deadline:
                raise SwapError("swap_queue_timeout", f"the GPU stayed busy for {settings(cfg)['queue_wait_s']} s; nothing was started")
            time.sleep(POLL_S)
        _own.update(fd=fd, cfg=cfg, thread=threading.get_ident())
        try:
            now = _status(cfg, target=backend) if loaded and not state.get("borrowed") else None
            if now is not None and not (now.get("healthy") is True and _ours(state, now)):
                loaded = False  # handed over but dead or replaced: restore (refused if it is no longer ours), then load again
                _stop_locked(d, cfg)
            elif not loaded and state is not None:
                _stop_locked(d, cfg)  # left behind by a dead owner
            if not loaded:
                _start_locked(d, cfg, backend)
        except BaseException:
            _release()
            raise


class _Session:
    def __init__(self):
        self.broken = False

    def failed(self):
        """The job could not use the model (crash, timeout): stop at once, no idle wait."""
        self.broken = True


@contextlib.contextmanager
def session(backend, cfg=None):
    if backend not in on_demand_ids(cfg):
        raise ValueError(f"{backend!r} is not an on-demand backend")
    if bad := roster.problems(backend, cfg, check=False):
        raise M.Refused(f"{backend} is not an approved team member, nothing was loaded: {'; '.join(bad)}")
    if holding() and (_state(state_dir(cfg)) or {}).get("jobs", 0) >= settings(cfg)["max_jobs_per_load"] and not _own["depth"]:
        _finish(True)
    if not holding():
        _acquire(backend, cfg)
    d = state_dir(cfg)
    if not _own["depth"]:
        state = _state(d)
        _write(d, dict(state, jobs=state.get("jobs", 0) + 1))
    _own["depth"] += 1
    s = _Session()
    try:
        yield s
    except BaseException:
        s.failed()
        raise
    finally:
        _own["depth"] -= 1
        if not _own["depth"] and holding() and (s.broken or not _own["group"]):
            _finish(s.broken)


@contextlib.contextmanager
def group():
    """Jobs queued back to back in this block share one load; it ends (idle wait, then stop) when the block does."""
    _own["group"] += 1
    ok = False
    try:
        yield
        ok = True
    finally:
        _own["group"] -= 1
        if not _own["group"] and not _own["depth"] and holding():
            _finish(not ok)


@contextlib.contextmanager
def resident(cfg=None, wait_s=None):
    """Hold this around work on the everyday model. Waits for a swap to end (bounded), never overlaps one."""
    if not possible(cfg):
        yield
        return
    if holding():  # this process still has the on-demand model loaded and now needs the everyday one (a recorded fallback or the next job)
        if _own["depth"]:
            raise SwapError("swap_in_progress", "this job is already running on the on-demand model")
        _finish(True)
    d = state_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    wait = settings(cfg)["resident_wait_s"] if wait_s is None else wait_s
    deadline = time.monotonic() + max(wait, POLL_S)  # even a no-wait caller tolerates another job passing through the lock
    with contextlib.ExitStack() as held:
        with _marker(d, "reswait" if wait else "probe"):
            while True:
                fd = _try_lock(d / "owner.lock")
                if fd is not None:
                    try:
                        state = _state(d)
                        if wait and state is not None and not state.get("borrowed") and not _live(d, "bigwait"):
                            _stop_locked(d, cfg)  # a dead owner left the on-demand model loaded
                            state = None
                        if (state is None or state.get("borrowed")) and not lanes_held(cfg):
                            held.enter_context(_marker(d, "resident"))
                            break
                    finally:
                        os.close(fd)
                if time.monotonic() >= deadline:
                    raise SwapError("swap_in_progress", "the everyday model is offline while the GPU holds or loads another engine"
                                    + "".join(f"; {n} (stop it with its own HexGenieOS lane)" for n in lanes_held(cfg)))
                time.sleep(min(POLL_S, 0.1))
        yield


def restore(cfg=None):
    """Operator recovery: give the everyday model back when no live process owns the swap."""
    d = state_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    fd = _try_lock(d / "owner.lock")
    if fd is None:
        raise SwapError("swap_in_progress", "a live process owns the swap")
    try:
        _stop_locked(d, cfg)
    finally:
        os.close(fd)


@contextlib.contextmanager
def beside(backend, cfg=None):
    """A job on a small member next to the everyday model (LM Studio loads it on first use). No swap can start meanwhile. If it was not loaded
    before, it is unloaded afterwards, so it never stays in the way of a later swap; a copy someone else loaded is left alone."""
    cfg = MD.load(cfg)
    if bad := roster.problems(backend, cfg, check=False):
        raise M.Refused(f"{backend} is not an approved team member: {'; '.join(bad)}")
    if not roster.fits_beside(backend, cfg):
        raise M.Refused(f"{backend} does not fit beside the everyday model by the recorded memory numbers")
    state_dir(cfg).mkdir(parents=True, exist_ok=True)
    with resident(cfg):
        was = _status(cfg, target=backend).get("loaded") is True
        try:
            yield
        finally:
            if not was:
                _big("drop", cfg, 120, target=backend)


def _loaded(endpoint, model):
    """True when the local LM Studio says `model` is loaded right now (a cheap loopback question; None = it cannot say)."""
    return MD.loaded(endpoint, model)


@contextlib.contextmanager
def interactive(big_state="off", cfg=None, job=None):
    """A desktop or urgent request never waits for a load and never causes one: it uses the suitable local model that is already running.
    `big_state` is what the caller sees of the Basalt lane: "off" | "loading" | "ready".
    Yields {"backend", "endpoint", "model", "reason", "preferred", "role", "job_role"}; model None = no local model may be called now."""
    cfg = MD.load(cfg)
    everyday, ids = cfg["backends"]["default"], on_demand_ids(cfg)
    job_role, _ = roster.classify(job or {}, cfg)
    team = roster.chain(job or {}, cfg)["chain"]
    preferred = team[0] if team else everyday

    def pick(backend, reason):
        m = (roster.entry(backend, cfg) or {}) if backend else {}
        endpoint = None if backend is None else m.get("endpoint") or M.W.load_policy()["model"]["endpoint"]
        return {"backend": backend, "endpoint": endpoint, "model": backend, "reason": reason, "preferred": preferred,
                "role": m.get("role"), "job_role": job_role, "request_extra": m.get("request_extra") or {}}

    def chat_ready(backend):
        return roster.ready(backend, cfg) and roster.entry(backend, cfg)["role"] not in roster.CHAT_ROLES_EXCLUDED

    d = state_dir(cfg)
    state = _state(d) if d.is_dir() else None
    phase = (state or {}).get("phase")
    if phase == "foreign":
        yield pick(None, "gpu_held_outside_hive")
    elif big_state == "loading" or phase in ("loading", "stopping", "unknown"):
        yield pick(None, "swap_in_progress")
    elif big_state == "ready" or phase == "ready":
        up = (state or {}).get("backend") or next((i for i in ids if adapter(i, cfg) == BASALT), None)
        if up is None or not chat_ready(up):
            yield pick(None, "gpu_held_by_unapproved_model")
        else:
            d.mkdir(parents=True, exist_ok=True)
            with _marker(d, "guest"):
                yield pick(up, "preferred_is_running" if up == preferred else "running_model_used_no_swap_for_interactive")
    else:
        use = everyday
        others = [i for i in roster.ids(cfg) if i != everyday and roster.joined(i, cfg)]
        if others:  # someone may have loaded a team member by hand: use it rather than make LM Studio load the everyday model
            endpoint = M.W.load_policy()["model"]["endpoint"]
            if _loaded(endpoint, everyday) is False:
                use = next((i for i in others if chat_ready(i) and _loaded(endpoint, i) is True), everyday)
        choice = pick(use, "preferred_is_running" if use == preferred else "running_model_used_no_swap_for_interactive")
        guard = resident(cfg, wait_s=0)
        try:
            guard.__enter__()
        except SwapError:
            yield pick(None, "swap_in_progress")
            return
        try:
            yield choice
        finally:
            guard.__exit__(None, None, None)


if __name__ == "__main__":
    if sys.argv[1:] != ["restore"]:
        print("usage: python -m hive.gpu_swap restore")
        sys.exit(2)
    try:
        restore()
    except SwapError as e:
        sys.exit(str(e))
    print("everyday model restored (or nothing was swapped)")
