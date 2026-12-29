"""Idle job tiers, OBS rules, preemption and quarantine (hive.idle_jobs). Real child processes; the PC's own state is faked."""
import copy
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from hive import idle_jobs as IJ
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


def child(monkeypatch, code):
    monkeypatch.setattr(IJ, "_child", lambda s, j, log: subprocess.Popen([sys.executable, "-c", code], stdout=log, stderr=log))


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
    run = IJ.run_one(store, cfg(job("DEEP_SLEEP")), NEVER)
    assert run["result"] == "yielded" and time.monotonic() - back[0] < .5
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

    def start(s, j, log):
        SV.control_flags(sv.s, **{flag: True})
        return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=log, stderr=log)
    monkeypatch.setattr(IJ, "_child", start)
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


@pytest.mark.skipif(os.name != "nt", reason="job objects")
def test_a_stopped_job_takes_its_own_children_with_it(store, pc, monkeypatch, tmp_path):
    mark = tmp_path / "alive"
    grandchild = f"import time, pathlib\nwhile True: pathlib.Path({str(mark)!r}).write_text(str(time.time())); time.sleep(.05)"
    child(monkeypatch, f"import sys; sys.path[:0] = {sys.path!r}\nfrom hive.bounded import run_bounded; run_bounded([sys.executable, '-c', {grandchild!r}], timeout=60)")
    IJ.run_one(store, cfg(job()), lambda: mark.exists())
    time.sleep(.5)
    before = mark.read_text()
    time.sleep(.5)
    assert mark.read_text() == before
