"""P10 OBS wrapper/checker validation against a FAKE obs-websocket process, inside the admitted scratch only (pytest --basetemp under C:/hive-work/p10-obs-prep).
No real obs64.exe, browser, model, LM Studio, desktop capture or ordinary job runs. Real: the wrapper's own code, Store/disk-admission fixture accounting, the OS mutex, real
subprocesses with real start tokens, real GetExtendedTcpTable, real sockets, the installed ffmpeg/ffprobe on a tiny synthetic mkv, the real checker.

  python -B -X utf8 -m pytest -p no:cacheprovider --basetemp=C:/hive-work/p10-obs-prep/pt-N -q build/engine-20261204/cohesive/p10-obs-tests.py
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REQ_SHA = "1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025"  # the frozen requirements


def load(name, fname):
    spec = importlib.util.spec_from_file_location(name, HERE / fname)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


W = load("p10_obs_capture_t", os.environ.get("P10_WRAPPER_FILE", "p10-obs-capture.py"))  # P10_WRAPPER_FILE: a mutated copy, for the discrimination runs only
CK = load("p10_obs_check_t", "p10-obs-check.py")
FAKE = HERE / "p10-obs-fake.py"
PORT = 27199
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")  # disk accounting books on the test's own fixture store
    monkeypatch.setattr(W, "SHUTDOWN_GRACE_S", 1.5)  # tests only: the inherited 20 s grace would make the forced-stop cases slow


@pytest.fixture(scope="session")
def mkv(tmp_path_factory):
    c = json.loads(Path("C:/Users/ianmy/AppData/Local/MOM-Consolidation-20261203/runtime.json").read_bytes())
    p = tmp_path_factory.mktemp("media") / "tiny.mkv"
    subprocess.run([c["ffmpeg"], "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30", "-t", "1", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(p)], check=True)
    return p


GOV = {"measure": {"obs_running": True}, "local_inference": {"value": {"profile": "interactive_obs"}}, "local_training": {"refused": "ValueError: interactive OBS profile excludes concurrent training"},
       "cpu_demand": {"refused": "ValueError: interactive OBS profile excludes concurrent CPU-heavy work"}}


class Rig:
    def __init__(self, tmp, mkv, name="run-001", flags=(), demands=None, host_mod=None, **kw):
        self.tmp, self.name, self.mkv = Path(tmp), name, mkv
        t = self.tmp
        self.src = t / "p07/portable"
        files = {"bin/64bit/obs64.exe": b"fake exe bytes", "bin/64bit/a.dll": b"dll", "data/x.bin": os.urandom(1024), "obs-plugins/64bit/y.dll": b"plugin"}
        for rel, data in files.items():
            (self.src / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.src / rel).write_bytes(data)
        (self.src / "config/obs-studio").mkdir(parents=True, exist_ok=True)
        (self.src / "config/obs-studio/old.ini").write_text("[P07 config must never be copied]", encoding="utf-8")
        self.binding = t / "p07/source-binding-v2.json"
        self.binding.write_text(json.dumps({"files": {r: {"bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()} for r, d in files.items()}}), encoding="utf-8")
        (t / "p07/qualification-1").mkdir(parents=True, exist_ok=True)
        (t / "p07/qualification-1/obs-receipt.json").write_text("{}", encoding="utf-8")
        (t / "p07/input").mkdir(exist_ok=True)
        (t / "p07/input/preview.png").write_bytes(b"png")
        self.orig = t / "appdata/obs-studio"
        (self.orig / "basic").mkdir(parents=True, exist_ok=True)
        (self.orig / "basic/a.ini").write_text("original", encoding="utf-8")
        self.coh = t / "coh"
        self.coh.mkdir(exist_ok=True)
        (self.coh / "p07-x.txt").write_text("accepted", encoding="utf-8")
        self.store = t / "store"
        self.demands = demands or {"portable": 5_000_000, "out": 5_000_000, "run": 5_000_000}
        self.cfg_kwargs = dict(store=str(self.store), op_key="p10-test-" + name + uuid.uuid4().hex[:6], demands=self.demands, interval_s=0.25, expect_sha=REQ_SHA,
                               runtime_src=self.src, binding=self.binding, original_obs=self.orig, cohesive=self.coh, port=PORT, mutex="Local\\HIVE_P10_TEST_" + uuid.uuid4().hex, p07=t / "p07", **kw)
        self.cfg = W.Cfg(t / "runs" / name, **self.cfg_kwargs)
        self.host = W.Host()
        self.flags = list(flags)
        self.extra_procs = []
        # the REAL confined Host.spawn (suspended -> job -> resume) runs; only the executable is mapped to the fake server
        self.host.map_argv = lambda argv: [sys.executable, "-B", "-X", "utf8", str(FAKE), "--config", str(self.cfg.cfgdir), "--mkv", str(self.mkv), *self.flags]
        self.host.post_close = lambda pid: (self.cfg.cfgdir / "QUIT").write_text("x")
        self.host.governor = lambda root: json.loads(json.dumps(GOV))
        if host_mod:
            host_mod(self.host, self)
        self.cap = W.Capture(self.cfg, self.host)
        self.result = None

    def rows(self):
        p = self.cfg.evidence / "samples.jsonl"
        return len(p.read_text().splitlines()) if p.exists() else 0

    def wait(self, cond, timeout=40):
        t = time.time()
        while time.time() - t < timeout:
            if cond():
                return True
            time.sleep(0.05)
        return False

    def go(self, job=True, rows_in_job=3, before_finish=None, ctl=None):
        out = {}
        thr = threading.Thread(target=lambda: out.update(self.cap.run()))
        thr.start()
        if job:
            assert self.wait(lambda: (self.cfg.control / "ready.json").exists() or not thr.is_alive()), "never ready"
            if (self.cfg.control / "ready.json").exists():
                self.dispatched = time.time()
                (self.cfg.control).joinpath("job-started.json").write_text(json.dumps({"job_id": "job-1", "dispatched_wall": self.dispatched}))
                n = self.rows()
                self.wait(lambda: self.rows() >= n + rows_in_job or not thr.is_alive())
                if before_finish:
                    before_finish(self)
                self.finished = time.time()
                (self.cfg.control).joinpath("job-finished.json").write_text(json.dumps({"job_id": "job-1", "terminal_state": "DELIVERED", "finished_wall": self.finished,
                                                                                         "checker": {"native": "ok"}, "model_identity": "openai/gpt-oss-20b resident"}))
        elif ctl:
            assert self.wait(lambda: (self.cfg.control / "ready.json").exists() or not thr.is_alive())
            ctl(self)
        thr.join(60)
        assert not thr.is_alive()
        self.result = out
        return out

    def reservation(self):
        from hive.storage import Store
        from hive import disk_admission as DA
        s = Store(str(self.store))
        try:
            return [s.get(DA.REC + r) for r in s.get(DA.IDX, [])]
        finally:
            s.close()

    def check(self, run=None, live=True, **kw):
        return CK.Check(run or self.cfg.run, REQ_SHA, p07=self.tmp / "p07", original_obs=self.orig, cohesive=self.coh, binding=self.binding, store=str(self.store), live=live, port=PORT,
                        exe_pin=sha(self.src / "bin/64bit/obs64.exe"), **kw).run_all()

    @property
    def procs(self):
        return [self.cap.proc] if self.cap.proc is not None else []

    def cleanup(self):
        for p in [*self.procs, *self.extra_procs]:
            try:
                if p.poll() is None:
                    p.kill()
                    p.wait()
            except Exception:
                pass
        if (self.tmp / "child.pid").exists():  # a descendant a failing test left behind
            try:
                from hive.storage import _alive
                pid = int((self.tmp / "child.pid").read_text())
                if _alive(pid):
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
            except Exception:
                pass


@pytest.fixture
def rig(tmp_path, mkv):
    made = []

    def make(**kw):
        r = Rig(tmp_path, mkv, **kw)
        made.append(r)
        return r
    yield make
    for r in made:
        r.cleanup()


def failed_ids(res):
    return [c["id"].split()[0] for c in res["checks"] if c["ok"] is False]


# ---------------------------------------------------------------- frozen inputs and pure functions
def test_requirements_are_frozen_and_the_wrapper_refuses_an_unpinned_or_changed_pin(tmp_path):
    assert sha(HERE / "p10-obs-requirements.json") == REQ_SHA
    cap = W.Capture(W.Cfg(tmp_path / "r", expect_sha="0" * 64))
    with pytest.raises(W.Refusal, match="not pinned or changed"):
        cap.req_sha()
    assert W.Capture(W.Cfg(tmp_path / "r", expect_sha=REQ_SHA)).req_sha() == REQ_SHA


def test_plan_demands_follow_the_formula_with_no_margin():
    plan = {"coefficients": {"runtime_bytes": 1000, "config_logs_bytes": 50, "row_bytes_max": 20, "recording_bytes_per_s_max": 200.0}}
    d = W.demands_from_plan(plan, job_timeout_s=100, interval_s=2)
    t = 100 + 2 + W.SHUTDOWN_GRACE_S
    assert d == {"portable": 1050, "out": int(200.0 * t) + 1, "run": int(20 / 2 * t) + 50 + 1, "T_s": t}


def test_listener_pids_reads_real_ipv4_and_ipv6_listeners_by_owning_pid():
    h = W.Host()
    a = socket.socket()
    a.bind(("127.0.0.1", 27197))
    a.listen(1)
    b = socket.socket(socket.AF_INET6)
    b.bind(("::1", 27196))
    b.listen(1)
    try:
        assert h.listener_pids(27197) == {os.getpid()} and h.listener_pids(27196) == {os.getpid()} and h.listener_pids(27195) == set()
    finally:
        a.close()
        b.close()
    child = subprocess.Popen([sys.executable, "-B", "-c", "import socket,time;s=socket.socket();s.bind(('127.0.0.1',27194));s.listen(1);print('up',flush=True);time.sleep(30)"], stdout=subprocess.PIPE)
    try:
        child.stdout.readline()
        assert h.listener_pids(27194) == {child.pid}
    finally:
        child.kill()
        child.wait()


# ---------------------------------------------------------------- preflight refusals (nothing is written, nothing is reserved)
@pytest.mark.parametrize("what", ["obs_running", "port_busy", "run_root_used", "stale_owner", "bad_pin"])
def test_preflight_refuses_each_blocker_and_writes_nothing(rig, what):
    r = rig(host_mod=(lambda h, rg: setattr(h, "obs_processes", lambda: [4242])) if what == "obs_running" else None)
    s = None
    if what == "port_busy":
        s = socket.socket()
        s.bind(("127.0.0.1", PORT))
        s.listen(1)
    if what == "run_root_used":
        r.cfg.run.mkdir(parents=True)
        (r.cfg.run / "x").write_text("x")
    if what == "stale_owner":
        o = r.cfg.run.parent / "run-000"
        o.mkdir(parents=True)
        (o / "owner.json").write_text(json.dumps({"pid": os.getpid(), "token": r.host.token(os.getpid())}))
    if what == "bad_pin":
        r.cfg.expect_sha = "f" * 64
    try:
        pre, _ = r.cap.preflight()
        assert pre["ok"] is False and [c["id"] for c in pre["checks"] if not c["ok"]]
        res = r.go(job=False)
        assert res["status"] == "NOT_STARTED" and not r.reservation() and r.procs == []
        if what not in ("run_root_used", "stale_owner"):
            assert not r.cfg.run.exists()
    finally:
        if s:
            s.close()


# ---------------------------------------------------------------- the happy path, end to end, then the independent checker
def test_full_lifecycle_is_owned_covers_the_job_stops_positively_and_the_independent_checker_accepts(rig):
    r = rig(host_mod=lambda h, rg: None)
    res = r.go()
    assert res["status"] == "CLOSED_CLEAN" and res["reason"] == "job_finished" and not res["failures"], res
    c = r.cfg
    rec = json.loads((c.run / "receipt.json").read_bytes())
    owner = json.loads((c.run / "owner.json").read_bytes())
    # ordering evidence: session first, owner before any websocket evidence, ready only after record + a full row
    mt = lambda p: Path(p).stat().st_mtime
    assert mt(c.run / "session.json") <= min(mt(p) for p in c.run.rglob("*") if p.is_file() and p.name != "session.json")
    assert mt(c.run / "owner.json") <= mt(c.evidence / "scene-readback.json") <= mt(c.control / "ready.json")
    ready = json.loads((c.control / "ready.json").read_bytes())
    assert (ready["pid"], ready["token"]) == (owner["pid"], owner["token"]) and rec["start"]["start_record_to_first_bytes_ms"] >= 0
    # exactly one further row after the finish marker, rows cover the three windows
    rows = [json.loads(x) for x in (c.evidence / "samples.jsonl").read_text().splitlines()]
    assert sum(1 for x in rows if x["wall"] > r.finished) == 1 and any(x["wall"] < r.dispatched for x in rows) and any(r.dispatched <= x["wall"] <= r.finished for x in rows)
    assert all(x["stream_active"] is False and x["owner_listener_ok"] for x in rows)
    # native output redirected inside the admitted run root, owned process and port gone, reservation settled ok
    assert (c.native / "obs.stdout.txt").read_text().startswith("fake obs listening") and (c.native / "obs.stderr.txt").read_text().startswith("fake obs stderr")
    assert not r.host.alive(owner["pid"], owner["token"]) and not r.host.listener_pids(PORT)
    rs = r.reservation()
    assert len(rs) == 1 and rs[0]["state"] == "RELEASED" and rs[0]["outcome"] == "ok" and [d["bytes"] for d in rs[0]["demands"]] and rs[0]["pid"] == os.getpid()
    # the secret lives only in the generated config, never in evidence/receipt/samples/control
    secret = json.loads((c.cfgdir / "plugin_config/obs-websocket/config.json").read_bytes())["server_password"]
    for p in [c.run / "receipt.json", c.run / "owner.json", c.run / "session.json", *c.evidence.glob("*"), *c.control.glob("*")]:
        assert secret not in p.read_text(encoding="utf-8")
    # no P07/AppData config was copied; the runtime copy equals the binding; originals unchanged
    assert not (c.portable / "config/obs-studio/old.ini").exists() and (c.orig if hasattr(c, "orig") else r.orig).exists()
    assert json.loads((c.evidence / "protected-before.json").read_bytes()) == json.loads((c.evidence / "protected-after.json").read_bytes())
    chk = r.check()
    assert chk["verdict"] == "ACCEPTED_MECHANICAL" and not chk["failed"] and not chk["unchecked"], chk["checks"]
    obs = chk["observations"]
    assert obs["windows"]["job"]["rows"] >= 1 and obs["windows"]["whole"]["output_total"] is not None and obs["latency"]["stop_ack_ms"] is not None
    assert chk["claims"].startswith("mechanical acceptance only")


# ---------------------------------------------------------------- stop / ownership failure paths
def test_forced_stop_is_never_accepted_and_the_reservation_records_error_with_the_process_confirmed_gone(rig):
    r = rig(flags=["--ignore-close"])
    res = r.go()
    assert res["status"] == "FORCED_STOP"
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())
    assert rec["stop"]["method"] == "forced" and rec["stop"]["exit_confirmed"] is True and rec["recording"] is None or rec["recording"]
    assert r.reservation()[0]["outcome"] == "error" and r.reservation()[0]["state"] == "RELEASED"
    chk = r.check()
    assert chk["verdict"] == "FORCED_STOP" and "C09" in failed_ids(chk)


class Stuck:
    """An owned handle that never reports exit and ignores terminate/kill (the real process is killed by the rig's cleanup)."""
    def __init__(self, p): self.p, self.pid, self.returncode = p, p.pid, None
    def poll(self): return None
    def wait(self, timeout=None): raise subprocess.TimeoutExpired("owned", timeout)
    def terminate(self): pass
    def kill(self): pass


def stuck_spawn(h, rg):
    """Host.spawn replacement: the real confined spawn, wrapped so the owner can never see the exit; the job close is a no-op so nothing else can end it."""
    real = h.spawn

    def spawn(*a):
        p, close = real(*a)
        rg.extra_procs.append(p)
        return Stuck(p), (lambda: None)
    h.spawn = spawn


def test_unconfirmed_exit_keeps_the_reservation_uncertain_and_never_targets_by_name(rig):
    r = rig(host_mod=stuck_spawn)
    res = r.go()
    assert res["status"] == "UNCONFIRMED_EXIT"
    rs = r.reservation()
    assert rs[0]["state"] == "UNCERTAIN" and rs[0]["outcome"] == "unknown"
    assert r.check(live=False)["verdict"] == "UNCONFIRMED_EXIT"


def test_stale_generation_is_refused_and_the_owned_process_is_still_stopped(rig):
    def tamper(rg):
        o = rg.cfg.run / "owner.json"
        d = json.loads(o.read_bytes())
        d["generation"] = "someone-else"
        o.write_text(json.dumps(d))
    r = rig()
    res = r.go(before_finish=tamper)
    assert res["status"] == "FAILED" and any("stale application session generation" in f for f in res["failures"])
    assert not r.host.alive(r.procs[0].pid, r.cap.ident["token"]) and not r.host.listener_pids(PORT)  # stopped by the owned handle path, nothing else touched
    assert r.reservation()[0]["outcome"] == "error"


@pytest.mark.parametrize("how", ["abort", "root_gone", "allowance"])
def test_abort_root_death_and_allowance_stop_positively_and_are_not_accepted(rig, how):
    kw = {}
    if how == "root_gone":
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        kw.update(root_pid=dead.pid, root_token="gone-token")
    r = rig(demands={"portable": 5_000_000, "out": 9_000 if how == "allowance" else 5_000_000, "run": 5_000_000}, **kw)
    res = r.go(job=False, ctl=(lambda rg: (rg.cfg.control / "abort.json").write_text(json.dumps({"reason": "test"}))) if how == "abort" else (lambda rg: None))
    assert res["status"] == "FAILED" and res["reason"] == {"abort": "abort_file", "root_gone": "root_process_gone", "allowance": "RECORDING_ALLOWANCE_REACHED"}[how]
    assert not r.host.alive(r.procs[0].pid, r.cap.ident["token"]) and not r.host.listener_pids(PORT) and r.reservation()[0]["outcome"] == "error"
    assert r.check(live=False)["verdict"] == "FAILED"


def test_keyboard_interrupt_still_stops_the_owned_process_and_settles_the_reservation(rig):
    def mod(h, rg):
        n = {"i": 0}
        base = h.sleep

        def sleep(s):
            n["i"] += 1
            if n["i"] > 12 and (rg.cfg.control / "ready.json").exists():
                raise KeyboardInterrupt()
            base(s)
        h.sleep = sleep
    r = rig(host_mod=mod)
    res = r.go(job=False, ctl=lambda rg: None)
    assert res["status"] == "FAILED" and any("KeyboardInterrupt" in f for f in res["failures"]) and not r.host.alive(r.procs[0].pid, r.cap.ident["token"]) and r.reservation()[0]["state"] == "RELEASED"


def test_second_session_and_unrelated_obs_are_refused_before_any_effect(rig):
    r = rig()
    held = W.Mutex(r.cfg.mutex).__enter__()
    try:
        res = r.go(job=False)
        assert res["status"] == "NOT_STARTED" and any("another coordinator" in f for f in res["failures"]) and not r.reservation() and not r.procs
    finally:
        held.__exit__(None, None, None)
    r2 = rig(name="run-002", host_mod=lambda h, rg: setattr(h, "obs_processes", lambda: [31337]))
    res = r2.go(job=False)
    assert res["status"] == "NOT_STARTED" and not r2.reservation() and not r2.procs and not r2.cfg.run.exists()


# ---------------------------------------------------------------- source and runtime refusals
def test_runtime_copy_that_differs_from_the_binding_is_refused_before_launch(rig):
    r = rig()
    (r.src / "data/x.bin").write_bytes(b"tampered after binding")
    res = r.go(job=False)
    assert res["status"] == "FAILED" and any("runtime" in f for f in res["failures"]) and not r.procs and r.reservation()[0]["outcome"] == "error"
    r2 = rig(name="run-002")
    (r2.src / "data/extra.bin").write_bytes(b"not in binding")
    res2 = r2.go(job=False)  # an extra file is now refused earlier, by the read-only preflight: no run root, no reservation, no process
    assert res2["status"] == "NOT_STARTED" and any("runtime_source_set_matches_binding" in f for f in res2["failures"]) and len(r2.reservation()) == 1 and not r2.cfg.run.exists()  # only the first rig's reservation exists in the shared store


@pytest.mark.parametrize("flag,expect", [("--no-scroll-kind", "CAPTURE_SOURCE_UNAVAILABLE"), ("--extra-input", "scene readback differs")])
def test_source_policy_refuses_missing_kinds_and_any_extra_capture_source_and_still_stops_obs(rig, flag, expect):
    r = rig(flags=[flag])
    res = r.go(job=False)
    assert res["status"] == "FAILED" and any(expect in f for f in res["failures"])
    assert not r.host.alive(r.procs[0].pid, r.cap.ident["token"]) and not r.host.listener_pids(PORT) and r.reservation()[0]["outcome"] == "error"
    assert not (r.cfg.control / "ready.json").exists()  # recording never started


def test_a_failed_sample_request_is_recorded_in_that_row_and_the_run_continues(rig):
    r = rig(flags=["--fail-stats-once"])
    res = r.go()
    assert res["status"] == "CLOSED_CLEAN"
    rows = [json.loads(x) for x in (r.cfg.evidence / "samples.jsonl").read_text().splitlines()]
    assert rows[0]["obs"] is None and "GetStats" in rows[0]["unavailable"] and all(x["obs"] for x in rows[1:])
    assert r.check()["verdict"] == "ACCEPTED_MECHANICAL"


# ---------------------------------------------------------------- the checker bites: each mutation of retained evidence fails the matching check
def mutate(r, how):
    run = r.tmp / "mut" / how
    shutil.copytree(r.cfg.run, run)
    ev = run / "evidence"
    if how == "stream_active":
        rows = [json.loads(x) for x in (ev / "samples.jsonl").read_text().splitlines()]
        rows[1]["stream_active"] = True
        (ev / "samples.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\n")
    elif how == "job_finished_removed":
        (run / "control/job-finished.json").unlink()
    elif how == "job_not_covered":
        f = json.loads((run / "control/job-finished.json").read_bytes())
        f["finished_wall"] += 1000
        (run / "control/job-finished.json").write_text(json.dumps(f))
    elif how == "recording_bytes":
        rec = json.loads((run / "receipt.json").read_bytes())
        p = Path(rec["recording"]["path"].replace(str(r.cfg.run), str(run)))
        p.write_bytes(p.read_bytes()[:-9] + b"corrupted")
        rec["recording"]["path"] = str(p)
        (run / "receipt.json").write_text(json.dumps(rec))
    elif how == "runtime_file":
        (run / "portable/data/x.bin").write_bytes(b"changed")
    elif how == "protected_changed":
        (r.orig / "basic/a.ini").write_text("changed by someone", encoding="utf-8")
    elif how == "capture_source_in_scene":
        sc = json.loads((ev / "scene-readback.json").read_bytes())
        sc["inputs"].append({"name": "x", "kind": "monitor_capture"})
        (ev / "scene-readback.json").write_text(json.dumps(sc))
    elif how == "stop_forced":
        rec = json.loads((run / "receipt.json").read_bytes())
        rec["stop"]["method"] = "forced"
        (run / "receipt.json").write_text(json.dumps(rec))
    elif how == "decreasing_counter":
        rows = [json.loads(x) for x in (ev / "samples.jsonl").read_text().splitlines()]
        rows[2]["obs"]["renderTotalFrames"] = 0
        (ev / "samples.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\n")
    elif how == "governor_missing":
        (ev / "governor-during.json").unlink()
    elif how == "p07_path_leak":
        o = json.loads((run / "owner.json").read_bytes())
        o["argv"].append("C:/hive-work/p07-apps/obs/portable")
        (run / "owner.json").write_text(json.dumps(o))
    elif how == "model_not_gptoss":
        f = json.loads((run / "control/job-finished.json").read_bytes())
        f["model_identity"] = "qwen3-0.6b cpu"
        (run / "control/job-finished.json").write_text(json.dumps(f))
    return run


@pytest.mark.parametrize("how,expected", [("stream_active", "C06"), ("job_finished_removed", "C07"), ("job_not_covered", "C07"), ("recording_bytes", "C11"), ("runtime_file", "C03"),
                                          ("protected_changed", "C12"), ("capture_source_in_scene", "C05"), ("stop_forced", "C09"), ("decreasing_counter", "C08"), ("governor_missing", "C16"),
                                          ("p07_path_leak", "C04"), ("model_not_gptoss", "C13")])
def test_checker_fails_the_matching_check_for_each_tampering(rig, how, expected):
    r = rig()
    assert r.go()["status"] == "CLOSED_CLEAN"
    base = r.check()
    assert base["verdict"] == "ACCEPTED_MECHANICAL"
    res = r.check(run=mutate(r, how))
    assert res["verdict"] in ("FAILED", "FORCED_STOP") and expected in failed_ids(res), (how, failed_ids(res))
    if how == "protected_changed":
        (r.orig / "basic/a.ini").write_text("original", encoding="utf-8")


def test_checker_requirements_pin_and_incomplete_checks_block_acceptance(rig):
    r = rig()
    assert r.go()["status"] == "CLOSED_CLEAN"
    res = CK.Check(r.cfg.run, "0" * 64, p07=r.tmp / "p07", original_obs=r.orig, cohesive=r.coh, binding=r.binding, store=str(r.store), live=True, port=PORT, exe_pin=sha(r.src / "bin/64bit/obs64.exe")).run_all()
    assert "C01" in failed_ids(res)
    res = r.check(live=False)  # no --live: C15 cannot be checked, so acceptance is withheld
    assert res["verdict"] == "INCOMPLETE_CHECK" and res["unchecked"] == ["C15 no_leftovers_live"]


def test_real_governor_read_path_is_read_only_and_returns_verbatim_outcomes(tmp_path):
    out = W.Host().governor(tmp_path)  # the existing local_profile, unmodified; nvidia-smi query + tasklist only
    assert set(out) == {"measure", "local_inference", "local_training", "cpu_demand"}
    assert all(("value" in v or "refused" in v) for k, v in out.items() if k != "measure")


def test_library_seam_start_refuses_a_foreign_obs_and_a_foreign_listener_by_itself(rig):
    """start() is the seam root may call without run()/preflight: its own guards must hold."""
    r = rig(host_mod=lambda h, rg: setattr(h, "obs_processes", lambda: [31337]))
    with pytest.raises(W.Refusal, match="obs64.exe process already exists"):
        r.cap.start()
    r.cap.mutex.__exit__(None, None, None)
    assert not r.reservation() and not r.procs and not r.cfg.run.exists()
    r2 = rig(name="run-002", host_mod=lambda h, rg: setattr(h, "listener_pids", lambda port: set() if not rg.procs else {999999}))
    res = r2.go(job=False)
    assert res["status"] == "FAILED" and any("listener ownership is not the owned pid" in f for f in res["failures"])
    assert not r2.host.alive(r2.procs[0].pid, r2.cap.ident["token"]) and r2.reservation()[0]["outcome"] == "error" and not (r2.cfg.control / "ready.json").exists()


# ================================================================ review fixes B1 / B2 / I1 (independent review of the prepared wrapper)
def alive(pid):
    from hive.storage import _alive
    return bool(pid) and _alive(pid)


def wait_dead(pids, timeout=15):
    t = time.time()
    while time.time() - t < timeout:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.1)
    return False


# ---------------------------------------------------------------- B1: suspended -> kill-on-close job -> resume
def test_b1_confined_spawn_keeps_normal_priority_cwd_separate_stdout_and_hidden_window(rig, tmp_path, monkeypatch):
    seen = {}
    real = subprocess.Popen

    def spy(*a, **k):
        if k.get("creationflags"):  # only the confined OBS spawn (other helpers use subprocess too)
            seen.update(k)
        return real(*a, **k)
    monkeypatch.setattr(subprocess, "Popen", spy)
    marker = tmp_path / "marker.json"
    r = rig(flags=["--marker", str(marker)])
    assert r.go()["status"] == "CLOSED_CLEAN"
    from hive import adapter_runtime as AR
    assert seen["creationflags"] == AR.CREATE_SUSPENDED  # no BELOW_NORMAL (would bias OBS timing), no NO_WINDOW, no breakaway flag
    assert seen["startupinfo"].dwFlags & subprocess.STARTF_USESHOWWINDOW and seen["startupinfo"].wShowWindow == 0  # the requested hidden window, as before
    assert seen["cwd"] == str(r.cfg.exe.parent) and seen["stdout"] is not seen["stderr"]
    started = json.loads(marker.read_text())
    assert Path(started["cwd"]).resolve() == r.cfg.exe.parent.resolve()
    out, err = (r.cfg.native / "obs.stdout.txt").read_text(), (r.cfg.native / "obs.stderr.txt").read_text()
    assert out.startswith("fake obs listening") and err.startswith("fake obs stderr") and "stderr" not in out  # separate files, not merged
    # normal priority class of the real child while it ran, recorded by the fake itself
    import ctypes
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.GetPriorityClass.argtypes = [ctypes.c_void_p]
    assert started["priority_class"] == k.GetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess())) and started["priority_class"] != 0x4000  # inherits the owner's class, never BELOW_NORMAL


@pytest.mark.parametrize("break_what", ["assign_fails", "resume_fails", "no_job_object"])
def test_b1_assignment_or_resume_failure_means_the_child_never_executed(rig, tmp_path, monkeypatch, break_what):
    from hive import adapter_runtime as AR
    from hive import experiment_compare as EC
    closed = []
    real = EC._new_job
    if break_what == "assign_fails":
        monkeypatch.setattr(EC, "_new_job", lambda: (lambda p: 0, lambda: closed.append(1)))
    elif break_what == "no_job_object":
        monkeypatch.setattr(EC, "_new_job", lambda: None)
    else:
        def made():
            assign, close = real()
            return assign, (lambda: (closed.append(1), close()))
        monkeypatch.setattr(EC, "_new_job", made)

        def boom(p):
            raise OSError("could not resume the suspended child")
        monkeypatch.setattr(AR, "_resume_process", boom)
    marker = tmp_path / "must-not-exist.json"
    r = rig(flags=["--marker", str(marker)])
    res = r.go(job=False)
    assert res["status"] == "FAILED" and any(("never ran" in f) or ("could not resume" in f) or ("unavailable" in f) for f in res["failures"]), res
    time.sleep(0.6)  # long enough for a wrongly started child to write its first effect
    assert not marker.exists() and not r.cfg.native.joinpath("obs.stdout.txt").read_text()  # it executed nothing
    assert not r.host.listener_pids(PORT) and r.reservation()[0]["outcome"] == "error"
    if break_what != "no_job_object":
        assert closed == [1]  # the job handle is closed on the failure path


def test_b1_graceful_exit_closes_the_job_after_the_confirmed_exit_and_kills_descendants(rig, tmp_path):
    r = rig(flags=["--spawn-child", str(tmp_path / "child.pid")])
    assert r.go()["status"] == "CLOSED_CLEAN"
    kid = int((tmp_path / "child.pid").read_text())
    assert wait_dead([kid]), "the descendant outlived the closed job"
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())["stop"]
    assert rec["method"] == "graceful" and rec["job_closed"] is True and rec["job_closed_after_confirmed_exit"] is True


def test_b1_wrapper_owner_death_kills_the_fake_obs_and_its_descendants(rig, tmp_path):
    r = rig(flags=["--spawn-child", str(tmp_path / "child.pid")])
    kw = {k: (str(v) if isinstance(v, Path) else v) for k, v in r.cfg_kwargs.items()}
    payload = {"wrapper": str(HERE / "p10-obs-capture.py"), "fake": str(FAKE), "mkv": str(r.mkv), "run_root": str(r.cfg.run), "cfg": kw, "child": str(tmp_path / "child.pid")}
    script = tmp_path / "owner.py"
    script.write_text('''import importlib.util, json, os, sys
a = json.loads(sys.argv[1])
os.environ["HIVE_RESOURCE_FIXTURE"] = "1"
spec = importlib.util.spec_from_file_location("w", a["wrapper"])
W = importlib.util.module_from_spec(spec); sys.modules["w"] = W; spec.loader.exec_module(W)
cfg = W.Cfg(a["run_root"], **a["cfg"])
host = W.Host()
host.map_argv = lambda argv: [sys.executable, "-B", "-X", "utf8", a["fake"], "--config", str(cfg.cfgdir), "--mkv", a["mkv"], "--spawn-child", a["child"]]
host.governor = lambda root: {"measure": {}, "local_inference": {"refused": "x"}, "local_training": {"refused": "x"}, "cpu_demand": {"refused": "x"}}
W.Capture(cfg, host).run()
''', encoding="utf-8")
    owner = subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(script), json.dumps(payload, default=str)], env=dict(os.environ, HIVE_RESOURCE_FIXTURE="1", PYTHONPATH=str(Path(HERE).parents[2] / "src")),
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    r.extra_procs.append(owner)
    try:
        assert r.wait(lambda: (r.cfg.control / "ready.json").exists() or owner.poll() is not None, timeout=60), "owner never reached recording"
        assert owner.poll() is None, owner.stderr.read().decode()[-800:]
        fake_pid = json.loads((r.cfg.run / "owner.json").read_bytes())["pid"]
        kid = int((tmp_path / "child.pid").read_text())
        assert alive(fake_pid) and alive(kid) and r.host.listener_pids(PORT) == {fake_pid}
        owner.kill()  # abrupt: no finally, no stop, no QUIT file
        owner.wait()
        assert wait_dead([fake_pid, kid]), "the fake OBS or its descendant survived the death of the wrapper owner"
        assert not r.host.listener_pids(PORT)
        assert not (r.cfg.cfgdir / "QUIT").exists()  # it was the job, not a graceful stop
        from hive import disk_admission as DA
        rec = r.reservation()[0]
        assert DA._state(rec, time.time()) == "UNCERTAIN"  # the dead owner's hold stays uncertain (correct accounting)
    finally:
        if owner.poll() is None:
            owner.kill()


# ---------------------------------------------------------------- B2: recording judged against out, everything else against run
def test_b2_a_recording_larger_than_the_run_allowance_continues_while_under_the_out_cap(rig):
    r = rig(flags=["--rate", "300000"], demands={"portable": 5_000_000, "out": 5_000_000, "run": 120_000})
    res = r.go(rows_in_job=4)
    assert res["status"] == "CLOSED_CLEAN" and res["reason"] == "job_finished", res
    rows = [json.loads(x) for x in (r.cfg.evidence / "samples.jsonl").read_text().splitlines()]
    assert max(x["disk"]["out_bytes"] for x in rows) > 120_000  # the recording alone exceeded the run allowance
    assert max(x["disk"]["dynamic_run_bytes"] for x in rows) < 120_000  # non-recording growth stayed inside it
    assert r.check()["verdict"] == "ACCEPTED_MECHANICAL"


def test_b2_non_recording_growth_beyond_the_run_allowance_still_stops_positively(rig):
    r = rig(demands={"portable": 5_000_000, "out": 5_000_000, "run": 4_000})
    res = r.go(job=False, ctl=lambda rg: None)
    assert res["status"] == "FAILED" and res["reason"] == "RECORDING_ALLOWANCE_REACHED"
    assert not r.host.alive(r.procs[0].pid, r.cap.ident["token"]) and r.reservation()[0]["outcome"] == "error"


# ---------------------------------------------------------------- I1: never release while the owned process lives
def test_i1_token_unavailable_after_spawn_is_stopped_from_the_owned_handle_and_settles_only_after_the_exit(rig):
    def mod(h, rg):
        base = h.token
        h.token = lambda pid: None if rg.procs and rg.procs[0].pid == pid else base(pid)
    r = rig(host_mod=mod)
    res = r.go(job=False)
    assert res["status"] == "FAILED" and any("start token unavailable" in f for f in res["failures"])
    assert r.cap.ident is None  # the very case that used to raise TypeError inside stop()
    assert r.procs[0].poll() is not None and not r.host.listener_pids(PORT)  # the owned process is really gone
    assert r.reservation()[0]["state"] == "RELEASED" and r.reservation()[0]["outcome"] == "error"


def test_i1_token_unavailable_and_unstoppable_stays_uncertain_never_error(rig):
    def mod(h, rg):
        stuck_spawn(h, rg)
        base = h.token
        h.token = lambda pid: None if rg.extra_procs and rg.extra_procs[0].pid == pid else base(pid)
    r = rig(host_mod=mod)
    res = r.go(job=False)
    assert res["status"] == "UNCONFIRMED_EXIT" and r.cap.ident is None
    rs = r.reservation()
    assert rs[0]["state"] == "UNCERTAIN" and rs[0]["outcome"] == "unknown"  # held, explicitly unconfirmed, because the owned process is still alive


def test_i1_an_exception_inside_stop_cleans_up_through_the_owned_handle_before_any_release(rig):
    def mod(h, rg):
        def boom(pid):
            raise RuntimeError("post_close exploded")
        h.post_close = boom
    r = rig(host_mod=mod)
    res = r.go()
    assert res["status"] == "FORCED_STOP" and any("post_close exploded" in f for f in res["failures"])
    stop = r.cap.stop_facts
    assert stop["last_resort"].startswith("stop-raised") and stop["exit_confirmed"] is True and r.procs[0].poll() is not None and not r.host.listener_pids(PORT)
    assert r.reservation()[0]["outcome"] == "error" and r.reservation()[0]["state"] == "RELEASED"


def test_i1_an_exception_inside_stop_with_an_unstoppable_process_holds_the_reservation(rig):
    def mod(h, rg):
        stuck_spawn(h, rg)
        def boom(pid):
            raise RuntimeError("post_close exploded")
        h.post_close = boom
    r = rig(host_mod=mod)
    res = r.go()
    assert res["status"] == "UNCONFIRMED_EXIT"
    rs = r.reservation()
    assert rs[0]["state"] == "UNCERTAIN" and rs[0]["outcome"] == "unknown"


def test_i1_release_itself_refuses_ok_or_error_while_the_owned_process_is_alive(rig):
    # a caller that wrongly claims a clean, confirmed exit still cannot release while the handle shows the process alive
    r2 = rig(name="run-002", host_mod=stuck_spawn)
    r2.cap.mutex = None
    r2.cap.proc = Stuck(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]))
    r2.extra_procs.append(r2.cap.proc.p)
    r2.cap.res = W.DA.reserve(r2.cfg.store, "p10-test-release-guard", [{"path": str(r2.cfg.out), "bytes": 1000, "kind": "output"}])
    r2.cap.status, r2.cap.exit_confirmed = "CLOSED_CLEAN", True
    out = r2.cap.release()
    assert out["outcome"] == "unknown" and out["state"] == "UNCERTAIN"


# ================================================================ portable_mode.txt marker fix (actual first launch refused: source marker is not in the immutable binding)
def tree_state(root):
    return {p.relative_to(root).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None, p.stat().st_mtime_ns) for p in Path(root).rglob("*")}


def set_check(pre):
    return next(c for c in pre["checks"] if c["id"] == "runtime_source_set_matches_binding")


def test_marker_real_source_zero_byte_marker_is_recognised_copy_succeeds_and_source_is_untouched(rig):
    r = rig()
    (r.src / "portable_mode.txt").write_bytes(b"")  # exactly what the real P07 portable tree has: zero bytes, not in the binding
    bound = set(json.loads(r.binding.read_bytes())["files"])
    before = tree_state(r.src)
    pre, _ = r.cap.preflight()
    assert set_check(pre)["ok"] is True and not r.cfg.run.exists()  # preflight sees it is fine and copied nothing
    r.cfg.evidence.mkdir(parents=True)
    facts = r.cap._copy_runtime()
    copied = {p.relative_to(r.cfg.portable).as_posix() for p in r.cfg.portable.rglob("*") if p.is_file()}
    assert facts["mismatches"] == [] and facts["files"] == len(bound) and copied == bound | {"portable_mode.txt"}
    assert (r.cfg.portable / "portable_mode.txt").stat().st_size == 0 and not (r.cfg.portable / "config").exists()  # the wrapper's own empty marker; no P07 config
    assert tree_state(r.src) == before  # the source tree (marker included) is byte- and mtime-identical


@pytest.mark.parametrize("kind", ["nonempty", "directory", "symlink"])
def test_marker_that_is_not_a_regular_zero_byte_file_is_refused_by_preflight_and_by_the_copy(rig, kind, monkeypatch):
    r = rig()
    m = r.src / "portable_mode.txt"
    if kind == "nonempty":
        m.write_bytes(b"x")
    elif kind == "directory":
        m.mkdir()
    else:
        try:
            os.symlink(r.src / "data/x.bin", m)
        except OSError:  # no symlink privilege on this host: a zero-byte regular file that the OS layer REPORTS as a link exercises the same branch
            m.write_bytes(b"")
            real = Path.is_symlink
            monkeypatch.setattr(Path, "is_symlink", lambda self: True if self.name == "portable_mode.txt" and self.parent == r.src else real(self))
    pre, _ = r.cap.preflight()
    assert set_check(pre)["ok"] is False and "zero-byte" in set_check(pre)["detail"] and not r.cfg.run.exists()
    r.cfg.evidence.mkdir(parents=True)
    with pytest.raises(W.Refusal, match="zero-byte"):
        r.cap._copy_runtime()
    assert not r.cfg.portable.exists()  # refused before any copy


@pytest.mark.parametrize("extra", ["data/extra.bin", "sub/portable_mode.txt", "portable_mode.txt.old"])
def test_marker_excuses_nothing_else_only_the_exact_root_name_is_the_sentinel(rig, extra):
    r = rig()
    (r.src / "portable_mode.txt").write_bytes(b"")
    p = r.src / extra
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"")
    pre, _ = r.cap.preflight()
    assert set_check(pre)["ok"] is False and extra in set_check(pre)["detail"]["extra"] and not r.cfg.run.exists()
    r.cfg.evidence.mkdir(parents=True)
    with pytest.raises(W.Refusal, match="file set differs"):
        r.cap._copy_runtime()
    assert not r.cfg.portable.exists()


def test_marker_present_does_not_hide_a_missing_member_or_a_bound_byte_mismatch(rig):
    r = rig()
    (r.src / "portable_mode.txt").write_bytes(b"")
    (r.src / "data/x.bin").write_bytes(b"changed after the binding")
    r.cfg.evidence.mkdir(parents=True)
    with pytest.raises(W.Refusal, match="mismatches binding"):
        r.cap._copy_runtime()
    r2 = rig(name="run-002")
    (r2.src / "portable_mode.txt").write_bytes(b"")
    (r2.src / "bin/64bit/a.dll").unlink()
    pre, _ = r2.cap.preflight()
    assert set_check(pre)["ok"] is False and "bin/64bit/a.dll" in set_check(pre)["detail"]["missing"]
    r2.cfg.evidence.mkdir(parents=True)
    with pytest.raises(W.Refusal, match="file set differs"):
        r2.cap._copy_runtime()


def test_marker_real_run_with_a_source_marker_passes_the_runtime_copy_stage_end_to_end(rig):
    r = rig()
    (r.src / "portable_mode.txt").write_bytes(b"")
    before = tree_state(r.src)
    res = r.go()
    assert res["status"] == "CLOSED_CLEAN" and not res["failures"], res
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())
    assert rec["start"]["runtime"]["mismatches"] == [] and rec["start"]["runtime"]["files"] == len(json.loads(r.binding.read_bytes())["files"])
    assert tree_state(r.src) == before
    assert r.check()["verdict"] == "ACCEPTED_MECHANICAL"  # the unchanged checker (C03 excludes the marker) agrees


# ================================================================ readiness handshake (run-002: OBS accepted the websocket, then answered GetVersion "OBS is not ready to perform the request.")
def ready_attempts(r):
    return json.loads((r.cfg.evidence / "ready-attempts.json").read_text())


def test_ready_transient_not_ready_then_ready_retries_on_the_open_connection_and_records_every_attempt(rig):
    r = rig(flags=["--not-ready-for", "1.5"])
    res = r.go()
    assert res["status"] == "CLOSED_CLEAN" and not res["failures"], res
    att = ready_attempts(r)
    nr = [a for a in att if a["outcome"] == "not_ready"]
    assert len(nr) >= 2 and all(a["code"] == 207 and "not ready" in a["comment"].lower() for a in nr)  # run-002's exact answer, polled, not fatal
    assert att[-1]["outcome"] == "ready" and [a["outcome"] for a in att].count("ready") == 1 and [a["wall"] for a in att] == sorted(a["wall"] for a in att)
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())
    assert rec["start"]["ready_attempts"] == att and len(rec["latency_ms_by_request"]["GetVersion"]) == len(att)  # preserved in the receipt too
    assert r.check()["verdict"] == "ACCEPTED_MECHANICAL"


def test_ready_transient_transport_and_connect_errors_are_retried_with_a_fresh_socket_and_preserved(rig, monkeypatch):
    # injected at the client layer: on Windows an OS-level refusal to a not-yet-listening loopback port is itself delayed, so the retry logic is exercised deterministically
    real = W.RP.Obs.connect.__func__
    calls = []

    def flaky(cls, *a, **k):
        calls.append(1)
        if len(calls) == 1:  # connects, then the connection is dead when first used (a closed socket must never be reused)
            o = real(cls, *a, **k)
            o.sock.close()
            return o
        if len(calls) == 2:
            raise ConnectionRefusedError("refused (injected: not listening yet)")
        return real(cls, *a, **k)
    monkeypatch.setattr(W.RP.Obs, "connect", classmethod(flaky))
    r = rig()
    res = r.go()
    assert res["status"] == "CLOSED_CLEAN", res
    att = ready_attempts(r)
    assert [(a["phase"], a["outcome"]) for a in att] == [("transport", "transient"), ("connect", "transient"), ("ready", "ready")] and len(calls) == 3


def test_ready_never_ready_is_a_bounded_refusal_with_owned_cleanup_and_no_closed_socket_use(rig, monkeypatch):
    monkeypatch.setattr(W, "CONNECT_DEADLINE_S", 2.0)  # the SAME constant that bounds the real handshake, shortened for the test only
    r = rig(flags=["--never-ready"])
    t0 = time.time()
    res = r.go(job=False)
    elapsed = time.time() - t0
    assert res["status"] == "FAILED" and any("did not become ready within 2.0s" in f for f in res["failures"]), res
    assert not any("10038" in f or "not a socket" in f for f in res["failures"])  # run-002's closed-socket StopRecord failure cannot recur
    att = ready_attempts(r)
    assert len([a for a in att if a["outcome"] == "not_ready"]) >= 3 and att[-1]["phase"] == "deadline" and att[-1]["outcome"] == "refused"
    assert elapsed < 2.0 + 15  # deadline + cleanup, not an open-ended wait
    assert r.cap.obs is None and "StopRecord" not in r.cap.lat and not (r.cfg.control / "ready.json").exists()  # no websocket stop on a never-ready OBS, no recording
    assert r.procs[0].poll() is not None and not r.host.listener_pids(PORT) and r.reservation()[0]["state"] == "RELEASED" and r.reservation()[0]["outcome"] == "error"


@pytest.mark.parametrize("flag,expect_code,expect_text", [("--fail-version", 600, "unsupported rpc version"), ("--bad-version", None, "without obsVersion")])
def test_ready_non_transient_failure_is_fatal_at_once_with_owned_cleanup(rig, monkeypatch, flag, expect_code, expect_text):
    monkeypatch.setattr(W, "CONNECT_DEADLINE_S", 5.0)
    r = rig(flags=[flag])
    t0 = time.time()
    res = r.go(job=False)
    assert res["status"] == "FAILED" and any(expect_text in f for f in res["failures"]), res
    att = ready_attempts(r)
    assert len(att) == 1 and att[0]["outcome"] == "fatal" and att[0].get("code") == expect_code  # never retried
    assert time.time() - t0 < 5.0 + 15 and r.cap.obs is None
    assert r.procs[0].poll() is not None and not r.host.listener_pids(PORT) and r.reservation()[0]["outcome"] == "error"


# ================================================================ run-003: FilePath serialization (single backslashes are escapes in OBS's config parser)
# OBSERVED in run-003: the wrapper wrote a FilePath with single backslashes (C:, hive-work, p10-obs, run-003, out); OBS logged "Recording stopped because of bad output path" and resaved the
# line as RUN003_RESAVED below (the bytes it left in run-003/.../basic.ini): a lone backslash before "run" survived as the two-character escape for carriage return.
BS = chr(92)
RUN003_RESAVED = "FilePath=C:" + BS * 2 + "hive-work" + BS * 2 + "p10-obs" + BS + "run-003" + BS * 2 + "out"
CR, LF, TAB = chr(13), chr(10), chr(9)


def obs_unescape(raw):
    """MODEL (inferred; checked against the observations in the first test) of how OBS reads an .ini value: a doubled backslash is one backslash, backslash-r/n/t are control characters,
    any other backslash-x stays as written."""
    table, out, i = {BS: BS, "r": CR, "n": LF, "t": TAB}, [], 0
    while i < len(raw):
        if raw[i] == BS and i + 1 < len(raw) and raw[i + 1] in table:
            out.append(table[raw[i + 1]])
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return "".join(out)


def obs_escape(value):
    """The form OBS writes back (observed in run-003, the P07 profile and the AppData profile): backslash doubled, carriage return as backslash-r."""
    return value.replace(BS, BS + BS).replace(CR, BS + "r").replace(LF, BS + "n").replace(TAB, BS + "t")


def filepath_value(ini_text):
    return next(line.split("=", 1)[1] for line in ini_text.splitlines() if line.startswith("FilePath="))


def test_outpath_model_reproduces_both_observations_run003_resave_and_the_p07_good_case():
    run003 = "C:" + BS + "hive-work" + BS + "p10-obs" + BS + "run-003" + BS + "out"
    parsed = obs_unescape(run003)  # what OBS parsed from the single-backslash line the historical wrapper wrote
    assert CR in parsed and parsed != run003  # observed: bad output path
    assert "FilePath=" + obs_escape(parsed) == RUN003_RESAVED  # and the model reproduces OBS's observed resave byte for byte
    p07 = "C:" + BS + "hive-work" + BS + "p07-apps" + BS + "obs" + BS + "qualification-1796517592036200600"  # single backslashes, no r/n/t after a separator: it recorded fine in P07
    assert obs_unescape(p07) == p07


@pytest.mark.parametrize("name", ["run-003", "run-004", "n-1", "t-1", "x-1"])
def test_outpath_written_by_the_wrapper_round_trips_through_the_obs_parser_for_escape_bearing_paths(rig, name):
    r = rig(name=name)
    r.cap._write_config()
    ini = (r.cfg.cfgdir / "basic/profiles/P10/basic.ini").read_text(encoding="utf-8")
    raw, want = filepath_value(ini), str(r.cfg.out.resolve())
    assert obs_unescape(raw) == want, (raw, want)  # OBS reads back exactly the real out directory
    assert not any(c in obs_unescape(raw) for c in (CR, LF, TAB))  # no control character in the parsed path
    assert not [m for m in re.finditer(r"(?<!\\)\\(?!\\)", raw)]  # every backslash is doubled, none is a lone escape introducer
    assert raw == want.replace(BS, BS + BS)


def test_outpath_historical_single_backslash_serialization_is_detected_as_corrupt_by_the_same_check(rig):
    r = rig(name="run-003")
    want = str(r.cfg.out.resolve())
    assert BS + "run-003" in want and BS + "runs" in want  # the escape-bearing shape: a separator followed by r
    historical = want  # d00947ab wrote str(path): single backslashes
    parsed = obs_unescape(historical)
    assert parsed != want and CR in parsed  # the historical form is corrupted by the parser: the defect this test must catch
    r.cap._write_config()
    assert filepath_value((r.cfg.cfgdir / "basic/profiles/P10/basic.ini").read_text(encoding="utf-8")) != historical


def test_outpath_fixed_config_still_runs_end_to_end_for_a_run003_shaped_root(rig):
    r = rig(name="run-003")
    res = r.go()
    assert res["status"] == "CLOSED_CLEAN" and not res["failures"], res
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())["recording"]
    assert Path(rec["path"]).resolve().parent == r.cfg.out.resolve() and rec["decode_ok"] and rec["stable"]


# ================================================================ R1 (run-004 review): the out allowance must follow the live OBS byte counter, not only a stale directory size
# OBSERVED in run-004: the on-disk size of the open recording stayed 421888 while GetRecordStatus.outputBytes advanced 1715140 -> 3664694.
OUT_ALLOWANCE = 1_000_000
STALE_DISK = 421_888


def stale_out_dir(monkeypatch, r, value):
    """Windows' stale directory size for the open recording: dir_bytes(out) returns `value`; every other directory is measured for real."""
    real = W.dir_bytes
    monkeypatch.setattr(W, "dir_bytes", lambda p: value if Path(p) == r.cfg.out else real(p))


def tamper_native_counter(monkeypatch, r, mode, when="ready"):
    """Make GetRecordStatus.outputBytes absent or invalid for every row after `when` ("ready": ready.json exists; "finished": job-finished.json exists, i.e. the end-of-job final sample).
    mode "fail_once": the first GetRecordStatus after the gate RAISES (the row then has no RecordStatus at all). The start sequence is never touched (it needs the real counter)."""
    real = W.Guard.request
    seen = {"failed": False}
    invalid = {"negative": -5, "string": "999999999999", "bool": True, "fraction": 12.5, "huge_string": "1e12", "null": None, "nan": float("nan"), "inf": float("inf"), "neg_inf": float("-inf")}

    def request(self, kind, data=None):
        gate = (r.cfg.control / ("ready.json" if when == "ready" else "job-finished.json")).exists()
        if kind == "GetRecordStatus" and gate and mode == "fail_once" and not seen["failed"]:
            seen["failed"] = True
            raise RuntimeError("GetRecordStatus: injected failure")
        res = real(self, kind, data)
        if kind == "GetRecordStatus" and gate and mode != "fail_once" and "outputBytes" in res:
            res = dict(res)
            if mode == "missing":
                res.pop("outputBytes")
            else:
                res["outputBytes"] = invalid[mode]
        return res
    monkeypatch.setattr(W.Guard, "request", request)


def run_rows(r):
    return [json.loads(x) for x in (r.cfg.evidence / "samples.jsonl").read_text().splitlines()]


def test_allowance_r1_stale_disk_below_but_native_counter_above_stops_the_recording(rig, monkeypatch):
    r = rig(flags=["--rate", "2000000"], demands={"portable": 5_000_000, "out": OUT_ALLOWANCE, "run": 5_000_000})
    stale_out_dir(monkeypatch, r, STALE_DISK)
    res = r.go(rows_in_job=14)
    assert res["status"] == "FAILED" and res["reason"] == "RECORDING_ALLOWANCE_REACHED", res
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())
    trig = rec["allowance_trigger"]
    assert trig["out_bytes"] == STALE_DISK < OUT_ALLOWANCE <= trig["out_bytes_obs"] and trig["out_bytes_effective"] == trig["out_bytes_obs"] and trig["out_bytes_source"] == "obs"
    assert all(x["disk"]["out_bytes"] == STALE_DISK for x in run_rows(r))  # the frozen disk field still reports the disk measurement, unchanged
    assert not r.host.alive(r.procs[0].pid, r.cap.ident["token"]) and r.reservation()[0]["outcome"] == "error"  # same positive stop and settlement as any allowance stop


def test_allowance_r1_disk_above_while_native_below_still_stops(rig, monkeypatch):
    r = rig(demands={"portable": 5_000_000, "out": OUT_ALLOWANCE, "run": 5_000_000})
    stale_out_dir(monkeypatch, r, 2_000_000)
    res = r.go(rows_in_job=14)
    assert res["status"] == "FAILED" and res["reason"] == "RECORDING_ALLOWANCE_REACHED", res
    trig = json.loads((r.cfg.run / "receipt.json").read_bytes())["allowance_trigger"]
    assert trig["out_bytes_obs"] < OUT_ALLOWANCE <= trig["out_bytes"] and trig["out_bytes_effective"] == trig["out_bytes"] and trig["out_bytes_source"] == "disk"


def test_allowance_r1_both_below_continues_to_a_clean_finish(rig, monkeypatch):
    r = rig(demands={"portable": 5_000_000, "out": OUT_ALLOWANCE, "run": 5_000_000})
    stale_out_dir(monkeypatch, r, STALE_DISK)
    res = r.go()
    assert res["status"] == "CLOSED_CLEAN" and res["reason"] == "job_finished", res
    rows = run_rows(r)
    assert all(x["disk"]["out_bytes_effective"] < OUT_ALLOWANCE and x["disk"]["out_bytes_effective"] == max(x["disk"]["out_bytes"], x["disk"]["out_bytes_obs"]) for x in rows)
    assert json.loads((r.cfg.run / "receipt.json").read_bytes())["allowance_trigger"] is None


INVALID_MODES = ["missing", "negative", "string", "bool", "fraction", "huge_string", "null", "nan", "inf", "neg_inf", "fail_once"]


@pytest.mark.parametrize("mode", INVALID_MODES)
def test_allowance_r1b_a_live_row_without_a_valid_native_counter_stops_the_owned_recording_with_an_explicit_error_never_clean(rig, monkeypatch, mode):
    # the supplied counter-example: 4 MB/s into a 1 MB out allowance, stale 421888 on disk, native counter unavailable -> this used to finish CLOSED_CLEAN
    r = rig(flags=["--rate", "4000000"], demands={"portable": 5_000_000, "out": OUT_ALLOWANCE, "run": 5_000_000})
    stale_out_dir(monkeypatch, r, STALE_DISK)
    tamper_native_counter(monkeypatch, r, mode)
    res = r.go(rows_in_job=14)
    assert res["status"] == "FAILED" and res["reason"] == "OUT_BYTES_UNAVAILABLE", res
    assert any("measurement unavailable" in f for f in res["failures"])
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())
    mu = rec["measurement_unavailable"]
    assert mu["reason"] and mu["out_bytes_disk"] == STALE_DISK and mu["out_allowance"] == OUT_ALLOWANCE and rec["allowance_trigger"] is None and rec["status"] == "FAILED"
    last = run_rows(r)[-1]  # the null+reason reporting is preserved: not a zero, not carried forward, and the disk value is still reported as the disk value
    assert last["disk"]["out_bytes_obs"] is None and last["disk"]["out_bytes_source"] == "disk_only_obs_unavailable" and last["disk"]["out_bytes_effective"] == STALE_DISK and "outputBytes" in last["unavailable"]
    # existing positive stop and cleanup: graceful owned exit confirmed, nothing left, settlement from the confirmed exit (error, not unknown)
    assert rec["stop"]["reason"] == "OUT_BYTES_UNAVAILABLE" and rec["stop"]["method"] == "graceful" and rec["stop"]["exit_confirmed"] is True and rec["stop"]["listener_after"] == []
    assert not r.host.alive(r.procs[0].pid, r.cap.ident["token"]) and r.reservation()[0]["state"] == "RELEASED" and r.reservation()[0]["outcome"] == "error"
    assert r.check(live=True)["verdict"] == "FAILED"  # the unchanged checker does not accept it either (C09: the stop reason is not job_finished)


@pytest.mark.parametrize("mode", ["missing", "string", "nan", "fail_once"])
def test_allowance_r1b_an_end_of_job_final_sample_with_an_invalid_counter_is_not_accepted(rig, monkeypatch, mode):
    r = rig(demands={"portable": 5_000_000, "out": OUT_ALLOWANCE, "run": 5_000_000})  # valid and small until the job finishes
    stale_out_dir(monkeypatch, r, STALE_DISK)
    tamper_native_counter(monkeypatch, r, mode, when="finished")
    res = r.go()
    assert res["status"] == "FAILED" and res["reason"] == "OUT_BYTES_UNAVAILABLE", res
    rec = json.loads((r.cfg.run / "receipt.json").read_bytes())
    assert rec["measurement_unavailable"] is not None and rec["status"] == "FAILED" and r.check()["verdict"] != "ACCEPTED_MECHANICAL"


@pytest.mark.parametrize("how,expected", [("abort", "abort_file"), ("root_gone", "root_process_gone")])
def test_allowance_r1b_abort_and_root_death_keep_their_precedence_over_the_unavailable_counter(rig, monkeypatch, how, expected):
    kw = {}
    if how == "root_gone":
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        kw.update(root_pid=dead.pid, root_token="gone-token")
    r = rig(demands={"portable": 5_000_000, "out": OUT_ALLOWANCE, "run": 5_000_000}, **kw)
    tamper_native_counter(monkeypatch, r, "missing")
    res = r.go(job=False, ctl=(lambda rg: (rg.cfg.control / "abort.json").write_text(json.dumps({"reason": "test"}))) if how == "abort" else (lambda rg: None))
    assert res["status"] == "FAILED" and res["reason"] == expected, res
    assert not any("measurement unavailable" in f for f in res["failures"])  # the new branch was not reached


@pytest.mark.parametrize("mode", ["missing", "string"])
def test_allowance_r1_unavailable_native_counter_does_not_loosen_the_disk_refusal(rig, monkeypatch, mode):
    r = rig(demands={"portable": 5_000_000, "out": OUT_ALLOWANCE, "run": 5_000_000})
    stale_out_dir(monkeypatch, r, 2_000_000)
    tamper_native_counter(monkeypatch, r, mode)
    res = r.go(rows_in_job=14)
    assert res["status"] == "FAILED" and res["reason"] == "RECORDING_ALLOWANCE_REACHED", res
    trig = json.loads((r.cfg.run / "receipt.json").read_bytes())["allowance_trigger"]
    assert trig["out_bytes_source"] == "disk_only_obs_unavailable" and trig["out_bytes_obs"] is None and trig["out_bytes_effective"] == 2_000_000


def test_allowance_r1_native_counter_does_not_trip_the_separate_run_allowance(rig, monkeypatch):
    r = rig(flags=["--rate", "300000"], demands={"portable": 5_000_000, "out": 5_000_000, "run": 120_000})  # recording far above the run allowance, far below out
    res = r.go(rows_in_job=4)
    assert res["status"] == "CLOSED_CLEAN" and res["reason"] == "job_finished", res
    assert max(x["disk"]["out_bytes_effective"] for x in run_rows(r)) > 120_000 and max(x["disk"]["dynamic_run_bytes"] for x in run_rows(r)) < 120_000
