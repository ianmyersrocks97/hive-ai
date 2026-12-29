"""Idle job tiers, OBS rules, preemption and quarantine (hive.idle_jobs). Real child processes; the PC's own state is faked."""
import copy
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from hive import contained
from hive import idle_jobs as IJ
from hive import idle_work as IW
from hive import supervisor as SV
from hive.storage import Store

NEVER = lambda: False


@pytest.fixture
def pc(monkeypatch):
    p = SimpleNamespace(idle=0, obs=False, gpu={"gpu": 10, "encoder": 10, "free_mib": 9000, "temp": 50})
    monkeypatch.setattr(IJ, "idle_seconds", lambda: p.idle)
    monkeypatch.setattr(IJ, "obs_open", lambda: p.obs)
    monkeypatch.setattr(IJ, "gpu", lambda: p.gpu)
    return p


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s")
    yield s
    s.close()


def cfg(*jobs, **top): return {**IJ.load(), "enabled": True, "jobs": list(jobs), **top}


def job(tier="LIGHT_SLEEP", **kw):
    return {**copy.deepcopy(IJ.load()["jobs"][0]), "job_id": "hive.test", "tier": tier, **kw}


def child(monkeypatch, code): command(monkeypatch, code)


def allowed(*jobs): return [IJ.quiet(j, cfg(j), time.time()) and IJ.why_not(j, cfg(j)) is None for j in jobs]


def test_tiers_and_obs(pc):
    three = job(), job("DEEP_SLEEP"), job("DREAM_COMPUTE", allow_during_obs=False)
    assert allowed(*three) == [True, False, False]
    pc.idle = 1800
    assert allowed(*three) == [True, True, False]
    pc.idle = 7200
    assert allowed(*three) == [True, True, True]
    pc.obs = True
    assert allowed(*three) == [True, True, False]
    pc.gpu["encoder"] = 71
    assert allowed(*three) == [True, False, False]
    pc.gpu = None                                  # cannot be measured = busy
    assert allowed(*three) == [True, False, False]
    pc.idle, pc.obs = None, False
    assert allowed(*three) == [True, False, False]


def test_dream_window_replaces_the_two_hours(pc):
    j = job("DREAM_COMPUTE", allow_during_obs=False)
    assert IJ.quiet(j, cfg(j, dream_window="00:00-23:59"), time.mktime((2026, 12, 27, 3, 0, 0, 0, 0, -1)))
    assert not IJ.quiet(j, cfg(j, dream_window="01:00-02:00"), time.mktime((2026, 12, 27, 3, 0, 0, 0, 0, -1)))


def test_gpu_job_needs_memory_and_a_cool_card(pc):
    j = IJ._job(job("DEEP_SLEEP", resources={"requires_gpu": True, "min_vram_gb": 4, "max_gpu_temp_c": 78}))
    assert IJ.why_not(j, cfg(j)) is None
    pc.gpu["temp"] = 79
    assert "hot" in IJ.why_not(j, cfg(j))
    pc.gpu.update(temp=50, free_mib=4000)
    assert "memory" in IJ.why_not(j, cfg(j)) and IJ.why_not(j, cfg(j), starting=False) is None


def test_windows():
    at = lambda h, m: time.mktime((2026, 12, 27, h, m, 0, 0, 0, -1))
    assert IJ.in_window("23:00-07:00", at(23, 30)) and IJ.in_window("23:00-07:00", at(6, 59)) and not IJ.in_window("23:00-07:00", at(7, 0))
    assert IJ.in_window("05:00-11:00", at(5, 0)) and not IJ.in_window("05:00-11:00", at(4, 59))


@pytest.mark.parametrize("bad", [
    dict(tier="NAP"), dict(allow_during_obs="yes"), dict(tier="DREAM_COMPUTE", allow_during_obs=True), dict(extra=1), dict(resources={"requires_gpu": True}),
    dict(resources={"requires_gpu": True, "min_vram_gb": 4, "max_gpu_temp_c": 78}),
    dict(execution={"command": ["os", "x"], "max_retries": 3}), dict(execution={"command": "python -m hive.sleep_cycle", "max_retries": 3}),
    dict(schedule={"min_interval_hours": 0, "preferred_window": "any_idle", "timeout_seconds": 5}),
    dict(schedule={"min_interval_hours": 1, "preferred_window": "25:00-26:00", "timeout_seconds": 5})])
def test_bad_manifests_are_refused(bad):
    with pytest.raises(ValueError):
        IJ._job({**job(), **bad})


def test_the_real_jobs_run_in_order_and_write_only_to_staging(store, pc):
    pc.idle, pc.obs = 9999, True
    c = IJ.load()
    assert c["enabled"] is False and IJ.run_one(store, c, NEVER) is None   # shipped switched off: nothing is due until the owner says so
    c["enabled"] = True
    c["jobs"] = [j for j in c["jobs"] if j["execution"]["command"][0] == "hive.sleep_cycle"]   # idle_work has its own tests
    for j in c["jobs"]:
        j["schedule"]["preferred_window"] = "any_idle"
    ran = [IJ.run_one(store, c, NEVER) for _ in range(5)]
    assert [(r["job_id"], r["result"], r.get("why")) for r in ran[:4]] == [(j["job_id"], "ok", None) for j in c["jobs"]] and ran[4] is None
    assert {p.name for p in store.root.iterdir()} <= {"hive.sqlite3", "hive.sqlite3-wal", "hive.sqlite3-shm", "artifacts", "staging"}
    assert "hive.sleep.deep: 1 finished" in (store.root / "staging" / "Morning_Briefing.md").read_text(encoding="utf-8")


def test_a_returning_person_stops_the_job_quickly(store, pc, monkeypatch):
    child(monkeypatch, "import time; time.sleep(60)")
    first, back = [], []

    def idle():
        now = time.monotonic()
        first or first.append(now)
        if now - first[0] < 1:
            return 1800
        back.append(now)
        return 0
    monkeypatch.setattr(IJ, "idle_seconds", idle)
    settle, gone = IJ._settle, []   # called once the job's processes are confirmed gone; the record's own disk write may be slow
    monkeypatch.setattr(IJ, "_settle", lambda *a: (gone.append(time.monotonic()), settle(*a)))
    run = IJ.run_one(store, cfg(job("DEEP_SLEEP")), NEVER)
    assert run["result"] == "yielded" and gone[0] - back[0] < .5
    st = store.get(IJ.STATE + "hive.test")
    assert not st.get("fails") and "last_ok" not in st


def test_obs_opening_stops_a_dream(store, pc, monkeypatch):
    child(monkeypatch, "import time; time.sleep(60)")
    monkeypatch.setattr(IJ, "GPU_POLL_S", .2)
    pc.idle, seen = 9999, []
    monkeypatch.setattr(IJ, "obs_open", lambda: seen.append(1) or len(seen) > 1)
    assert IJ.run_one(store, cfg(job("DREAM_COMPUTE", allow_during_obs=False)), NEVER)["why"] == "OBS is open"


def test_three_failures_quarantine_with_one_work_order(store, pc, monkeypatch):
    child(monkeypatch, "raise SystemExit('broken part')")
    c, now = cfg(job()), [time.time()]
    for _ in range(3):
        run = IJ.run_one(store, c, NEVER, clock=lambda: now[0])
        assert run["result"] == "failed" and "broken part" in run["why"]
        assert IJ.run_one(store, c, NEVER, clock=lambda: now[0]) is None      # not again at once
        now[0] += IJ.RETRY_S
    assert store.get(IJ.STATE + "hive.test")["quarantined"] and IJ.due(store, c, now[0] + 1e6) == []
    assert len(store.db.execute("SELECT key FROM kv WHERE key LIKE 'sleep/order/%'").fetchall()) == 1
    IJ.release(store, "hive.test")
    assert len(IJ.due(store, c, now[0])) == 1


def test_timeout_counts_as_a_failure(store, pc, monkeypatch):
    child(monkeypatch, "import time; time.sleep(60)")
    j = job(schedule={"min_interval_hours": 1, "preferred_window": "any_idle", "timeout_seconds": .3})
    assert IJ.run_one(store, cfg(j), NEVER)["result"] == "timeout" and store.get(IJ.STATE + "hive.test")["fails"] == 1


def test_supervisor_runs_idle_jobs_beside_obs_but_never_when_held(tmp_path, pc, monkeypatch):
    pc.obs = True
    monkeypatch.setattr(SV, "_obs_active", lambda: True)
    monkeypatch.setattr(SV, "_idle_jobs", lambda: cfg(job()))
    child(monkeypatch, "pass")
    sv = SV.Supervisor(tmp_path / "s")
    try:
        for hold in ({"maintenance_hold": True}, {"maintenance_hold": False, "pause": True}):
            SV.control_flags(sv.s, **hold)
            assert sv.step() in ("idle", "paused") and sv.s.get(IJ.STATE + "hive.test") is None
        SV.control_flags(sv.s, pause=False)
        assert sv.step() == "maintenance" and sv.s.get(IJ.STATE + "hive.test")["runs"][0]["result"] == "ok"
        assert sv.step() == "idle"
        monkeypatch.setattr(SV, "_idle_jobs", lambda: IJ.load(tmp_path / "missing.json"))
        assert sv.step() == "idle" and sv.step() == "idle"
        assert len(sv.s.db.execute("SELECT key FROM kv WHERE key LIKE 'supervisor/idle-errors/%'").fetchall()) == 1
    finally:
        sv.close()


@pytest.mark.parametrize("flag", ["maintenance_hold", "pause"])
def test_a_hold_set_during_a_job_ends_it(tmp_path, pc, monkeypatch, flag):
    monkeypatch.setattr(SV, "_idle_jobs", lambda: cfg(job(schedule={"min_interval_hours": 1, "preferred_window": "any_idle", "timeout_seconds": 20})))
    sv = SV.Supervisor(tmp_path / "s")

    def start(s, j):
        SV.control_flags(sv.s, **{flag: True})
        return [sys.executable, "-c", "import time; time.sleep(60)"]
    monkeypatch.setattr(IJ, "_command", start)
    try:
        sv.step()
        assert sv.s.get(IJ.STATE + "hive.test")["runs"][0]["result"] == "yielded"
    finally:
        sv.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows input timer")
def test_this_pc_can_be_measured():
    assert IJ.idle_seconds() >= 0


def test_waiting_for_a_model_is_not_a_failure_and_unused_drafts_slow_a_job(store, pc, monkeypatch):
    child(monkeypatch, "print('model not loaded'); raise SystemExit(75)")
    c, now = cfg(job()), [time.time()]
    for _ in range(4):
        run = IJ.run_one(store, c, NEVER, clock=lambda: now[0])
        assert run["result"] == "deferred" and "not loaded" in run["why"] and IJ.due(store, c, now[0]) == []
        now[0] += IJ.RETRY_S
    assert not store.get(IJ.STATE + "hive.test").get("quarantined")
    child(monkeypatch, "pass")
    assert IJ.run_one(store, c, NEVER, clock=lambda: now[0])["result"] == "ok"
    store.set(IJ.PACE + "hive.test", {"times": 4})
    assert IJ.due(store, c, now[0] + 3 * 3600) == [] and len(IJ.due(store, c, now[0] + 4 * 3600)) == 1


# ---------------------------------------------------------------- containment: STOP, timeout and a dead supervisor end everything the job started
# Each grandchild detaches itself (own session on Linux, detached process on Windows) and beats into its own file, named after its pid.
GRANDCHILD = """import os, pathlib, sys, time
beat = pathlib.Path(sys.argv[1]) / str(os.getpid())
for _ in range(2400):   # ends by itself after two minutes, whatever happens to the test
    beat.write_text(str(time.time())); time.sleep(.05)
"""


def spawner(mark, then="time.sleep(60)"):
    """Code for a job that starts a grandchild, waits until it beats, then does `then`."""
    detach = "creationflags=0x00000008 | 0x00000200" if os.name == "nt" else "start_new_session=True"
    return (f"import os, pathlib, subprocess, sys, time\nm = pathlib.Path({str(mark)!r}); m.mkdir(exist_ok=True)\n"
            f"g = subprocess.Popen([sys.executable, '-c', {GRANDCHILD!r}, str(m)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, {detach})\n"
            f"n = len(list(m.iterdir()))\n"
            f"while len(list(m.iterdir())) == n and n == 0: time.sleep(.02)\n{then}")


def reap(mark):
    """Kill every grandchild that still beats (by the pid in its file name, so only our own live ones) and return those pids."""
    before = {f: f.stat().st_mtime_ns for f in mark.iterdir()}
    time.sleep(.6)
    alive = [int(f.name) for f, at in before.items() if f.stat().st_mtime_ns != at]
    for pid in alive:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    return alive


def gone(mark):
    assert any(mark.iterdir()), "no grandchild ever started"
    time.sleep(.5)
    return not reap(mark)


@pytest.fixture
def mark(tmp_path):
    m = tmp_path / "beat"
    m.mkdir()
    yield m
    reap(m)   # also when a test failed half way


def started(m): return any(m.iterdir())


def command(monkeypatch, code): monkeypatch.setattr(IJ, "_command", lambda s, j: [sys.executable, "-c", code])


def slow(seconds): return job(schedule={"min_interval_hours": 1, "preferred_window": "any_idle", "timeout_seconds": seconds})


def test_stop_ends_the_whole_tree(tmp_path, pc, monkeypatch, mark):
    monkeypatch.setattr(SV, "_idle_jobs", lambda: cfg(slow(20)))
    sv = SV.Supervisor(tmp_path / "s")
    command(monkeypatch, spawner(mark, f"pathlib.Path({str(sv.root / 'STOP')!r}).touch(); time.sleep(60)"))
    try:
        sv.step()
        assert sv.s.get(IJ.STATE + "hive.test")["runs"][0]["result"] == "yielded"
        assert gone(mark)
    finally:
        sv.close()


@pytest.mark.parametrize("then,result", [("time.sleep(60)", "timeout"), ("", "ok")])
def test_a_timeout_or_a_finished_job_ends_the_whole_tree(store, pc, monkeypatch, mark, then, result):
    command(monkeypatch, spawner(mark, then))
    assert IJ.run_one(store, cfg(slow(5)), NEVER)["result"] == result
    assert gone(mark)


def test_a_dead_supervisor_takes_the_whole_tree(tmp_path, mark):
    fake_supervisor = (f"import os, pathlib, sys\nsys.path[:0] = {sys.path!r}\nfrom hive import idle_jobs as IJ\nfrom hive.storage import Store\n"
                       f"IJ.idle_seconds, IJ.obs_open = lambda: 0, lambda: False\n"
                       f"IJ._command = lambda s, j: [sys.executable, '-c', {spawner(mark)!r}]\n"
                       f"pathlib.Path({str(tmp_path / 'pid')!r}).write_text(str(os.getpid()))\n"
                       f"job = {{**IJ.load()['jobs'][0], 'job_id': 'hive.test'}}\n"
                       f"IJ.run_one(Store({str(tmp_path / 's')!r}), {{**IJ.load(), 'enabled': True, 'jobs': [job]}}, lambda: False)\n")
    p = subprocess.Popen([sys.executable, "-c", fake_supervisor])
    try:
        end = time.monotonic() + 90
        while not started(mark):
            assert p.poll() is None and time.monotonic() < end, "the job never started"
            time.sleep(.05)
        os.kill(int((tmp_path / "pid").read_text()), getattr(signal, "SIGKILL", signal.SIGTERM))   # no chance to clean up
        p.wait(10)
        assert gone(mark)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def test_switching_the_jobs_off_stops_the_running_one(tmp_path, pc, monkeypatch, mark):
    command(monkeypatch, spawner(mark))

    def switch():
        return cfg(slow(8), enabled=not started(mark))   # the owner switches off once the job is under way
    monkeypatch.setattr(SV, "_idle_jobs", switch)
    sv = SV.Supervisor(tmp_path / "s")
    try:
        sv.step()
        run = sv.s.get(IJ.STATE + "hive.test")["runs"][0]
        assert (run["result"], run["why"]) == ("yielded", "switched off")
        assert gone(mark)
    finally:
        sv.close()


@pytest.mark.parametrize("what", ["worker", "sleep"])
def test_the_chaos_job_starts_nothing_that_can_outlive_it(tmp_path, monkeypatch, mark, what):
    monkeypatch.setattr(IW, "PY", [sys.executable, "-c", spawner(mark, "print('claimed', flush=True)" + ("; time.sleep(60)" if what == "worker" else ""))])
    if what == "worker":
        IW._chaos_worker(tmp_path)
    else:
        IW._sleep_fully(tmp_path)
    assert gone(mark)


# ---------------------------------------------------------------- Linux: logind says whether the person is away
def logind(monkeypatch, manager=("b true", "t 100000000"), sessions={"1": ("wayland", "user", "yes", "yes", "400000000")}, fail=False):
    """Fake busctl and loginctl. CLOCK_MONOTONIC reads 1000 s."""
    def run(argv, **kw):
        if fail:
            raise OSError("no logind")
        if argv[0] == "busctl":
            out = "\n".join(manager)
        elif argv[1] == "list-sessions":
            out = "".join(f"{i} 1000 person seat0 tty2\n" for i in sessions)
        else:
            out = "".join(f"{k}={v}\n" for k, v in zip(("Type", "Class", "Active", "IdleHint", "IdleSinceHintMonotonic"), sessions[argv[2]]))
        return SimpleNamespace(stdout=out)
    monkeypatch.setattr(IJ.subprocess, "run", run)
    monkeypatch.setattr(IJ.time, "clock_gettime", lambda c: 1000.0, raising=False)
    monkeypatch.setattr(IJ.time, "CLOCK_MONOTONIC", 1, raising=False)


def test_logind_counts_the_shortest_idle(monkeypatch):
    logind(monkeypatch)
    assert IJ._logind_idle_seconds() == 600   # the desktop says 600 s, the whole machine 900 s


@pytest.mark.parametrize("seat,expected", [
    (dict(manager=("b false", "t 100000000")), 0),                                             # something is in use
    (dict(sessions={"1": ("wayland", "user", "yes", "no", "400000000")}), 0),                   # the desktop is in use
    (dict(sessions={"1": ("tty", "user", "yes", "yes", "400000000")}), None),                   # no desktop: logind calls an empty machine idle
    (dict(sessions={}), None),
    (dict(sessions={"1": ("wayland", "greeter", "yes", "yes", "400000000")}), None),
    (dict(sessions={"1": ("wayland", "user", "no", "yes", "400000000")}), None),
    (dict(sessions={"1": ("wayland", "user", "yes", "yes", "0")}), None),
    (dict(manager=("nonsense",)), None),
    (dict(fail=True), None)])
def test_logind_in_doubt_is_not_idle(monkeypatch, seat, expected):
    logind(monkeypatch, **seat)
    assert IJ._logind_idle_seconds() == expected


# ---------------------------------------------------------------- the gaps: starting, a dying guard, and cleanup that cannot finish
SRC = str(Path(__file__).resolve().parents[1] / "src")

DIES_WHILE_STARTING = """import ctypes, os, pathlib, subprocess, sys
sys.path.insert(0, sys.argv[1])
from hive import contained
real = subprocess.Handle
def die_on_the_process_handle(h):
    pid = ctypes.WinDLL('kernel32').GetProcessId(ctypes.c_void_p(int(h)))   # 0 for the pipe and file handles
    if pid:
        pathlib.Path(sys.argv[2]).write_text(str(pid))
        os._exit(3)
    return real(h)
subprocess.Handle = die_on_the_process_handle
null = subprocess.DEVNULL
contained.start([sys.executable, '-c', 'import time; time.sleep(60)'], stdin=null, stdout=null, stderr=null)
"""


@pytest.mark.skipif(os.name != "nt", reason="job objects")
def test_a_supervisor_that_dies_while_starting_a_job_leaves_no_process(tmp_path):
    import ctypes
    assert subprocess.run([sys.executable, "-c", DIES_WHILE_STARTING, SRC, str(tmp_path / "pid")], timeout=60).returncode == 3
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000 | 1, False, int((tmp_path / "pid").read_text()))   # SYNCHRONIZE | TERMINATE
    if not h:
        return
    h = ctypes.c_void_p(h)
    try:
        ended = k.WaitForSingleObject(h, 5000) == 0
        if not ended:
            k.TerminateProcess(h, 1)   # our own stranded child
        assert ended, "a suspended child outlived the supervisor that was starting it"
    finally:
        k.CloseHandle(h)


ARMS_TOO_LATE = """import ctypes, os, signal, sys, time
sys.path.insert(0, sys.argv[1])
from hive import contained
real, mode = ctypes.CDLL(None, use_errno=True), sys.argv[3]
class Libc:
    def prctl(self, option, arg, *rest):
        if option == 1 and arg == signal.SIGKILL:   # the job's child, between fork and exec
            if mode == 'refused':
                return -1
            guard = os.getppid()
            os.kill(guard, signal.SIGKILL)
            while os.getppid() == guard:
                time.sleep(.01)
        return real.prctl(option, arg, *rest)
ctypes.CDLL = lambda *a, **k: Libc()
read, write = os.pipe()
args = [os.getppid(), write] if 'status' in contained._guard.__code__.co_varnames else [os.getppid()]
contained._guard(*args, [sys.executable, '-c', f'open({sys.argv[2]!r}, "w").close()'])
"""


@pytest.mark.skipif(sys.platform != "linux", reason="the Linux guard")
@pytest.mark.parametrize("mode", ["guard dies", "refused"])
def test_a_child_that_cannot_be_tied_to_its_guard_never_runs(tmp_path, mode):
    ran = tmp_path / "ran"
    subprocess.run([sys.executable, "-c", ARMS_TOO_LATE, SRC, str(ran), mode], timeout=60)
    time.sleep(2)
    assert not ran.exists()


# The real guard, with one thing about the machine changed.
BROKEN_GUARD = """import os, runpy, signal
kill, listdir = os.kill, os.listdir
if {how!r} == 'unkillable':   # as a process in uninterruptible sleep, or one that changed its credentials
    os.kill = lambda pid, sig: None if sig == signal.SIGKILL else kill(pid, sig)
if {how!r} == 'invisible':   # as with a restricted /proc
    os.listdir = lambda p='.': [] if p == '/proc' else listdir(p)
runpy.run_path({real!r}, run_name='__main__')
"""


def broken_guard(monkeypatch, tmp_path, how):
    wrapper = tmp_path / "guard.py"
    wrapper.write_text(BROKEN_GUARD.format(how=how, real=contained.__file__))
    monkeypatch.setattr(contained, "__file__", str(wrapper))


@pytest.mark.skipif(sys.platform != "linux", reason="the Linux guard")
@pytest.mark.parametrize("how", ["unkillable", "invisible"])
def test_cleanup_that_leaves_something_alive_is_a_failure_that_says_so(store, pc, monkeypatch, tmp_path, mark, how):
    broken_guard(monkeypatch, tmp_path, how)
    command(monkeypatch, spawner(mark, ""))   # the job itself ends well
    run = IJ.run_one(store, cfg(slow(60)), NEVER)
    survivors = [f.name for f in mark.iterdir()]
    assert run["result"] == "failed", run
    assert (survivors[0] if how == "unkillable" else "does not show") in run["why"]
    assert reap(mark), "the test lost its premise: nothing survived"


@pytest.mark.skipif(sys.platform != "linux", reason="the Linux guard")
def test_a_guard_that_was_killed_cannot_confirm_anything(store, pc, monkeypatch):
    command(monkeypatch, "import os, signal, time; os.kill(os.getppid(), signal.SIGKILL); time.sleep(60)")
    run = IJ.run_one(store, cfg(slow(60)), NEVER)
    assert run["result"] == "failed" and "not confirmed" in run["why"]


@pytest.mark.skipif(sys.platform != "linux", reason="the Linux guard")
def test_stopping_a_job_the_instant_it_starts_is_still_confirmed():
    for _ in range(5):
        p, end = contained.start([sys.executable, "-c", "import time; time.sleep(60)"])
        end()
        end()
        assert p.returncode is not None


@pytest.mark.skipif(os.name != "nt", reason="job objects")
def test_a_job_object_not_proven_empty_is_a_failure(store, pc, monkeypatch):
    from hive import source_workflow as SW
    monkeypatch.setattr(SW._CheckJob, "_stop_nt", lambda self, wait_s: False)
    command(monkeypatch, "pass")
    run = IJ.run_one(store, cfg(job()), NEVER)
    assert run["result"] == "failed" and "not confirmed" in run["why"]
