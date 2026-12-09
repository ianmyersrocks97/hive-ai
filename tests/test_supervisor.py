"""WO-02 durable supervisor: queue, leases, recovery, episodes, maintenance cadence, operator controls. Docker-free: the isolated runner is faked as in test_goal_runner."""
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from hive import cli
from hive import experiment_compare as EC
from hive import goal_runner as G
from hive import operator_runtime as O
from hive import supervisor as S
from hive.memory_store import MemoryStore
from hive.storage import Store, _alive

GOOD = b"id,group,bytes\na.txt,docs,10\nb.png,img,2048\nc.md,docs,5\n"
GOAL = "Convert this to canonical JSON"
ROOT = Path(__file__).resolve().parents[1]


def _fake(src, text, checks, timeout=None, max_out=None, *, backend, operator_class):
    ns = {}
    exec(compile(src, "<genome>", "exec"), ns)
    return ns["apply"](text, checks)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(EC, "run_isolated", _fake)
    monkeypatch.setattr(S.shutil, "disk_usage", lambda path: types.SimpleNamespace(total=16 << 30, used=8 << 30, free=8 << 30))
    store = tmp_path / "s"
    s = Store(store); O.import_bundle(s); s.close()
    allowed = tmp_path / "allowed"; allowed.mkdir()
    (allowed / "one.csv").write_bytes(GOOD)
    return store, allowed


def kv(store, key):
    s = Store(store)
    try: return s.get(key)
    finally: s.close()


def job(store, jid): return kv(store, "supervisor/job/" + jid)


def submit(env, **kw):
    store, allowed = env
    return S.submit(store, GOAL, ["one.csv"], allowed, **kw)["job_id"]


def sup(env, **kw): return S.Supervisor(env[0], **kw)


def crash(*a, **k): raise KeyboardInterrupt()  # BaseException: simulates the process dying, nothing after it runs


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
    assert not _alive(p.pid)
    return p.pid


def kill_lease(store, jid):
    s = Store(store)
    try: S._mut(s, jid, lambda r: r["lease"].update(pid=dead_pid()))
    finally: s.close()


def fake_receipt(state="VERIFIED"):
    ok = state == "VERIFIED"
    steps = [{"step_id": "s1", "op": "convert", "kind": "registry", "state": "VERIFIED" if ok else "REFUSED", "verdict": "PASS", "genome": "abc123",
              "reason": None if ok else "file 0123456789abcdef bad", "artifacts": []}]
    return {"state": state, "reason": None if ok else "step s1 (convert): REFUSED", "steps": steps, "plan": {"steps": [{"op": "convert"}]},
            "deliverable": [{"name": "o.json", "sha256": "ab" * 32}] if ok else [], "usage": {"model_calls": 0}}


def test_submit_run_once_complete_with_episode(env):
    store, _ = env
    jid = submit(env)
    r = job(store, jid)
    assert r["state"] == "QUEUED" and r["campaign_id"].startswith("c5d-20261128") and len(r["input_manifest_hash"]) == 64
    assert sup(env).run(once=True) == "ran"
    r = job(store, jid)
    assert r["state"] == "COMPLETE" and r["checkpoint"] == "recorded" and r["episode_id"] == "episode:" + jid and r["lease"]["generation"] == 1
    assert [h["state"] for h in r["history"]] == ["QUEUED", "RUNNING", "VERIFYING", "COMPLETE"]
    assert r["selected_recipe"] == ["convert"] and r["actual_usage"]["model_calls"] == 0 and r["verification_result"]["verified"] and r["output_manifest_hash"]
    assert r["prefs_used"]["effective_wall_s"] == 600 and r["goal_id"].startswith("g-")
    s = Store(store); ep = MemoryStore(s).get("episode:" + jid); s.close()
    assert ep["verified"] and ep["value"]["outcome"] == "COMPLETE" and ep["value"]["family"] == "other" and ep["value"]["failed_step"] is None
    assert [e["job_id"] for e in kv(store, "supervisor/episodes")] == [jid]
    assert sup(env).run(once=True) == "idle"


def test_failed_goal_is_failure_history_with_stable_signature(env, monkeypatch):
    store, _ = env
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: fake_receipt("STEP_FAILED"))
    jid = submit(env)
    sup(env).run(once=True)
    r = job(store, jid)
    assert r["state"] == "FAILED" and "STEP_FAILED" in r["reason"]
    s = Store(store); ep = MemoryStore(s).get("episode:" + jid); s.close()
    fs = ep["value"]["failed_step"]
    assert not ep["verified"] and ep["metadata"]["kind"] == "failure_history"
    assert (fs["step_id"], fs["capability"], fs["version"], fs["failure_class"]) == ("s1", "convert", "abc123", "REFUSED") and "0123456789abcdef" not in fs["signature"]


def test_family_from_plan_ops():
    assert S.family(["site.ref-check"]) == "A" and S.family(["x", "site.release-diff"]) == "B" and S.family(["image.resize"]) == "C" and S.family(["convert"]) == "other"


def test_stale_writer_ignored(env):
    store, _ = env
    jid = submit(env)
    a = sup(env); gen1 = a.claim(jid)
    kill_lease(store, jid)
    b = sup(env); gen2 = b.claim(jid, takeover=True)
    assert (gen1, gen2) == (1, 2)
    with pytest.raises(S.Stale):
        S._mut(a.s, jid, lambda r: r.update(checkpoint="prepared"), gen1)
    S._mut(b.s, jid, lambda r: r.update(checkpoint="prepared"), gen2)


def test_dead_lease_executed_records_without_rerun(env, monkeypatch):
    store, _ = env
    calls, real = [], G.run_goal
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: calls.append(1) or real(*a, **k))
    jid = submit(env)
    with monkeypatch.context() as m:
        m.setattr(S.Supervisor, "_record", crash)
        with pytest.raises(KeyboardInterrupt):
            sup(env).run(once=True)
    r = job(store, jid)
    assert (r["state"], r["checkpoint"]) == ("VERIFYING", "executed") and len(calls) == 1
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: pytest.fail("re-executed"))
    kill_lease(store, jid)
    sup(env).run(once=True)
    r = job(store, jid)
    assert r["state"] == "COMPLETE" and r["resumed"] and r["lease"]["generation"] == 2 and r["episode_id"]
    assert len(kv(store, "supervisor/episodes")) == 1


def test_dead_lease_executing_adopts_terminal_goal_then_records(env, monkeypatch):
    store, _ = env
    calls, real = [], G.run_goal
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: calls.append(1) or real(*a, **k))
    jid = submit(env)
    with monkeypatch.context() as m:
        m.setattr(S.Supervisor, "_executed", crash)
        with pytest.raises(KeyboardInterrupt):
            sup(env).run(once=True)
    assert job(store, jid)["checkpoint"] == "executing" and len(calls) == 1
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: pytest.fail("re-executed"))
    kill_lease(store, jid)
    sup(env).run(once=True)
    r = job(store, jid)
    assert r["state"] == "COMPLETE" and r["resumed"]
    assert len([e for e in kv(store, "operator/log") if e["op"] == "goal"]) == 1


def test_dead_lease_executing_without_goal_record_reruns_once(env, monkeypatch):
    store, _ = env
    jid = submit(env)
    with monkeypatch.context() as m:
        m.setattr(S, "execute_goal", crash)
        with pytest.raises(KeyboardInterrupt):
            sup(env).run(once=True)
    assert job(store, jid)["checkpoint"] == "executing"
    kill_lease(store, jid)
    sup(env).run(once=True)
    r = job(store, jid)
    assert r["state"] == "COMPLETE" and r["resumed"]
    assert len([e for e in kv(store, "operator/log") if e["op"] == "goal"]) == 1


def test_dead_lease_discovery_goal_in_flight_fails_uncertain(env, monkeypatch):
    store, _ = env
    jid = submit(env, allow_discovery=True)
    with monkeypatch.context() as m:
        m.setattr(S, "execute_goal", crash)
        with pytest.raises(KeyboardInterrupt):
            sup(env).run(once=True)
    r = job(store, jid)
    s = Store(store); s.set("operator/goal/" + r["goal_id"], {"goal_id": r["goal_id"], "state": "RUNNING", "plan": None}); s.close()
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: pytest.fail("repeated blindly"))
    kill_lease(store, jid)
    sup(env).run(once=True)
    r = job(store, jid)
    assert r["state"] == "FAILED" and r["reason"] == S.UNCERTAIN
    assert kv(store, "supervisor/episodes")[0]["outcome"] == "FAILED"


def test_live_lease_is_left_alone(env):
    store, _ = env
    jid = submit(env)
    sup(env).claim(jid)
    assert sup(env).run(once=True) == "idle" and job(store, jid)["state"] == "RUNNING"


def test_pause_resume_stop_flags_and_job_stop(env):
    store, _ = env
    jid = submit(env)
    S.control(store, pause=True)
    assert sup(env).run(once=True) == "paused" and job(store, jid)["state"] == "QUEUED"
    S.control(store, pause=False, stop=True)
    assert sup(env).run(once=True) == "stop" and not kv(store, "supervisor/control")["stop"]
    assert S.stop_job(store, jid)["state"] == "STOPPED" and sup(env).run(once=True) == "idle"
    with pytest.raises(ValueError):
        S.stop_job(store, jid)
    j2 = submit(env)
    a = sup(env); a.claim(j2)
    assert S.stop_job(store, j2)["state"] == "STOPPED" and (store / "supervisor" / "stop" / j2).exists()
    with pytest.raises(S.Stale):  # the runner can no longer write the stopped job
        S._mut(a.s, j2, lambda r: r.update(checkpoint="prepared"), 1)


def test_global_stop_file_holds_claims(env):
    store, _ = env
    jid = submit(env)
    (store / "STOP").write_text("x")
    assert sup(env).run(once=True) == "paused" and job(store, jid)["state"] == "QUEUED"


def test_resource_wait_is_bounded(env):
    store, _ = env
    jid = submit(env)
    t = [1000.0]
    for i in range(3):
        sup(env, clock=lambda: t[0], disk_floor=1 << 60, max_waits=2, wait_s=10).run(once=True)
        t[0] += 11
        r = job(store, jid)
        assert r["state"] == ("WAITING_RESOURCE" if i < 2 else "FAILED")
    assert "resource wait limit" in r["reason"] and r["waits"] == 3
    assert kv(store, "supervisor/episodes")[0]["outcome"] == "FAILED"


def test_waiting_job_not_retried_before_retry_after(env):
    store, _ = env
    jid = submit(env)
    t = [0.0]
    sup(env, clock=lambda: t[0], disk_floor=1 << 60, wait_s=100).run(once=True)
    sup(env, clock=lambda: t[0], disk_floor=0).run(once=True)
    assert job(store, jid)["state"] == "WAITING_RESOURCE"
    t[0] = 101
    sup(env, clock=lambda: t[0], disk_floor=0).run(once=True)
    assert job(store, jid)["state"] == "COMPLETE"


def test_discovery_jobs_do_not_overlap(env):
    store, _ = env
    a, b = submit(env, allow_discovery=True), submit(env, allow_discovery=True)
    sup(env).claim(a)
    assert sup(env).run(once=True) == "idle" and job(store, b)["state"] == "WAITING_RESOURCE"


def test_maintenance_cadence_8_episodes_and_4h(env, monkeypatch):
    store, _ = env
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: fake_receipt("STEP_FAILED"))
    t = [5000.0]
    clock = lambda: t[0]
    for i in range(7):
        submit(env); assert sup(env, clock=clock).run(once=True) == "ran"
    assert sup(env, clock=clock).run(once=True) == "idle"  # 7 episodes: not yet
    submit(env); submit(env)
    assert sup(env, clock=clock).run(once=True) == "ran"  # 8th episode; a queued job is always taken before maintenance
    assert sup(env, clock=clock).run(once=True) == "ran"
    assert sup(env, clock=clock).run(once=True) == "maintenance"
    m = kv(store, "supervisor/maintenance/1")
    assert m["state"] == "COMPLETE" and m["result"]["decision"] == "no justified change" and m["result"]["storage_bytes"] > 0
    assert m["result"]["ranking"][0]["frequency"] == 9 and m["result"]["ranking"][0]["priority"] > 80
    assert sup(env, clock=clock).run(once=True) == "idle"
    submit(env); sup(env, clock=clock).run(once=True)
    t[0] += 4 * 3600 - 1
    assert sup(env, clock=clock).run(once=True) == "idle"
    t[0] += 2
    assert sup(env, clock=clock).run(once=True) == "maintenance" and kv(store, "supervisor/maintenance/2")["state"] == "COMPLETE"


def test_no_maintenance_after_4h_without_new_episode(env):
    t = [0.0]
    s = sup(env, clock=lambda: t[0])
    s._due(); t[0] = 10 * 3600
    assert not s.maintenance_due()


def seed_episodes(s, n, outcome="FAILED"):
    with O._txn(s.s):
        s.s.set(S.EPI, [{"job_id": f"x{i}", "outcome": outcome, "family": "other", "signature": "S", "at": 0} for i in range(n)])


def test_maintenance_yields_to_queued_job(env):
    store, _ = env
    s = sup(env)
    submit(env)
    seed_episodes(s, 8)
    assert s.maintenance_due()
    s._hold()
    s.maintenance()
    assert kv(store, "supervisor/maintenance/1")["state"] == "YIELDED" and s.maintenance_due()  # still due
    assert s.step() == "ran"  # the queued job wins over maintenance


def test_maintenance_uses_wo03_module_when_present(env, monkeypatch):
    mod = types.ModuleType("hive.maintenance")
    mod.run_cycle = lambda root, ctx: {"decision": "custom", "root": str(root)}
    monkeypatch.setitem(sys.modules, "hive.maintenance", mod)
    monkeypatch.setattr(S.importlib.util, "find_spec", lambda name: True)
    s = sup(env)
    seed_episodes(s, 8, "COMPLETE")
    s._hold()
    s.maintenance()
    assert kv(env[0], "supervisor/maintenance/1")["result"]["decision"] == "custom"


def test_prefs_persist_and_change_result_and_wall_cannot_rise(env, monkeypatch):
    store, _ = env
    walls = []
    monkeypatch.setattr(S, "execute_goal", lambda root, contract, *a, **k: walls.append(contract["budget"]["wall_s"]) or fake_receipt())
    s = Store(store)
    for bad in (("unknown", "x"), ("report_format", "html"), ("max_job_wall_s", "0")):
        with pytest.raises(ValueError): S.set_pref(s, *bad)
    S.set_pref(s, "report_format", "markdown"); S.set_pref(s, "max_job_wall_s", "99999"); s.close()
    assert S._with(store, S.prefs) == {"report_format": "markdown", "max_job_wall_s": 99999}  # a new Store sees them
    jid = submit(env)
    sup(env).run(once=True)
    r = job(store, jid)
    assert r["state"] == "COMPLETE", r["reason"]
    assert r["prefs_used"] == {"report_format": "markdown", "max_job_wall_s": 99999, "effective_wall_s": 600} and walls == [600]
    assert S.result(store, jid).startswith("# Job " + jid) and S.result(store, jid, as_json=True)["state"] == "COMPLETE"
    S._with(store, lambda s: S.set_pref(s, "report_format", "json"))
    assert S.result(store, jid)["job_id"] == jid
    S._with(store, lambda s: S.set_pref(s, "max_job_wall_s", "90"))
    j2 = submit(env); sup(env).run(once=True)
    assert job(store, j2)["prefs_used"]["effective_wall_s"] == 90 and walls == [600, 90]


def test_cli_submit_status_result_prefs(env, capsys):
    store, allowed = env
    base = ["--store", str(store)]
    assert cli.main(base + ["job", "submit", GOAL, "one.csv", "--allowed-root", str(allowed)]) == 0
    jid = json.loads(capsys.readouterr().out)["job_id"]
    assert cli.main(base + ["supervisor", "run", "--once"]) == 0 and json.loads(capsys.readouterr().out)["exit"] == "ran"
    assert cli.main(base + ["job", "status", jid, "--json"]) == 0 and json.loads(capsys.readouterr().out)["state"] == "COMPLETE"
    assert cli.main(base + ["job", "status"]) == 0 and json.loads(capsys.readouterr().out)["jobs"][0]["job_id"] == jid
    assert cli.main(base + ["job", "prefs", "set", "report_format", "markdown"]) == 0
    capsys.readouterr()
    assert cli.main(base + ["job", "result", jid]) == 0 and capsys.readouterr().out.startswith("# Job")
    assert cli.main(base + ["job", "result", jid, "--json"]) == 0 and json.loads(capsys.readouterr().out)["state"] == "COMPLETE"
    assert cli.main(base + ["job", "prefs", "set", "nope", "1"]) == 2
    capsys.readouterr()
    assert cli.main(base + ["supervisor", "pause"]) == 0 and json.loads(capsys.readouterr().out)["control"]["pause"] is True
    assert cli.main(base + ["supervisor", "status"]) == 0
    assert cli.main(base + ["job", "stop", jid]) == 2  # already terminal


SITECUSTOMIZE = """
import os, time
d = os.environ.get("SUP_TEST_DIR")
if d:
    import shutil, types
    shutil.disk_usage = lambda path: types.SimpleNamespace(total=16 << 30, used=8 << 30, free=8 << 30)
    from hive import experiment_compare as EC, goal_runner as G
    def fake(src, text, checks, timeout=None, max_out=None, *, backend, operator_class):
        ns = {}; exec(compile(src, "<genome>", "exec"), ns); return ns["apply"](text, checks)
    EC.run_isolated = fake
    orig = G.run_goal
    def wrapped(*a, **k):
        open(os.path.join(d, "started"), "a").write("x")
        time.sleep(float(os.environ.get("SUP_SLOW", "0")))
        r = orig(*a, **k)
        open(os.path.join(d, "done"), "a").write("x")
        return r
    G.run_goal = wrapped
"""


def test_real_subprocess_kill_mid_execution_then_restart(env, tmp_path):
    store, _ = env
    jid = submit(env)
    hook = tmp_path / "hook"; hook.mkdir()
    (hook / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    penv = dict(os.environ, PYTHONPATH=os.pathsep.join([str(hook), str(ROOT / "src")]), SUP_TEST_DIR=str(hook), SUP_SLOW="60")
    cmd = [sys.executable, "-m", "hive", "--store", str(store), "supervisor", "run", "--max-idle-s", "3", "--once"]
    p = subprocess.Popen(cmd, env=penv, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 90
        while not (hook / "started").exists() and time.time() < end:
            time.sleep(0.1)
        assert (hook / "started").exists(), "supervisor never reached execution"
        r = job(store, jid)
        assert r["checkpoint"] == "executing" and r["lease"]["pid"] == p.pid
    finally:
        p.kill(); p.wait()  # by handle, never by image name
    assert job(store, jid)["state"] == "RUNNING" and not (hook / "done").exists()
    q = subprocess.run(cmd, env=dict(penv, SUP_SLOW="0"), cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert q.returncode == 0, q.stderr
    r = job(store, jid)
    assert r["state"] == "COMPLETE" and r["resumed"] and r["lease"]["generation"] == 2 and r["lease"]["pid"] != p.pid
    assert (hook / "done").read_text() == "x"  # executed to completion exactly once
    assert len([e for e in kv(store, "operator/log") if e["op"] == "goal"]) == 1
    assert len(kv(store, "supervisor/episodes")) == 1


# ---------------------------------------------------------------- WO-07: R-03 review defects
def discovery_receipt():
    r = fake_receipt("STEP_FAILED")
    r.update(state="DISCOVERY_QUEUED", experiment_id="exp1", reason=None)
    return r


def no_episode(store, jid):
    s = Store(store)
    try: return MemoryStore(s).get("episode:" + jid) is None and not s.get(S.EPI)
    finally: s.close()


def test_stop_mid_discovery_gets_the_job_stop_path_and_leaves_no_ghost_episode(env, monkeypatch):
    store, _ = env
    seen = []
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: discovery_receipt())
    jid = submit(env, allow_discovery=True)

    def disc(root, exp, stop_path=None):
        seen.append(stop_path); S.stop_job(store, jid)  # the operator stops the job while the experiment runs
        return {"state": "STOPPED"}
    monkeypatch.setattr(S, "run_discovery", disc)
    sup(env).run(once=True)
    assert seen == [store / "supervisor" / "stop" / jid]
    r = job(store, jid)
    assert r["state"] == "STOPPED" and r["episode_id"] is None and no_episode(store, jid)


def test_record_checks_the_lease_before_starting_discovery(env, monkeypatch):
    store, _ = env
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: discovery_receipt())
    jid = submit(env, allow_discovery=True)
    with monkeypatch.context() as m:
        m.setattr(S.Supervisor, "_record", crash)
        with pytest.raises(KeyboardInterrupt):
            sup(env).run(once=True)
    kill_lease(store, jid)
    sup(env).claim(jid, takeover=True)  # generation 2 now owns the job
    monkeypatch.setattr(S, "run_discovery", lambda *a, **k: pytest.fail("discovery started without the lease"))
    c = sup(env)
    with pytest.raises(S.Stale):  # the stale generation-1 caller: Stale is raised, not swallowed into a note
        c._record(S.get_job(c.s, jid), 1)


def test_stale_finish_writes_no_ghost_episode(env):
    store, _ = env
    jid = submit(env)
    a = sup(env); gen1 = a.claim(jid)
    kill_lease(store, jid)
    sup(env).claim(jid, takeover=True)
    with pytest.raises(S.Stale):
        a._finish(S.get_job(a.s, jid), gen1, "FAILED", "x", None)
    assert no_episode(store, jid)


def test_crash_between_finish_cas_and_episode_is_backfilled(env, monkeypatch):
    store, _ = env
    jid = submit(env)
    with monkeypatch.context() as m:
        m.setattr(S.Supervisor, "_episode", crash)
        with pytest.raises(KeyboardInterrupt):
            sup(env).run(once=True)
    assert job(store, jid)["state"] == "COMPLETE" and no_episode(store, jid)
    sup(env).run(once=True)  # recover() backfills the missing episode
    s = Store(store); ep = MemoryStore(s).get("episode:" + jid); s.close()
    assert ep and ep["verified"] and [e["job_id"] for e in kv(store, "supervisor/episodes")] == [jid]
    sup(env).run(once=True)
    assert len(kv(store, "supervisor/episodes")) == 1


def test_paused_or_stopped_supervisor_never_recovers(env):
    store, _ = env
    jid = submit(env)
    sup(env).claim(jid)
    kill_lease(store, jid)
    S.control(store, pause=True)
    assert sup(env).run(once=True) == "paused"
    S.control(store, pause=False, stop=True)
    assert sup(env).run(once=True) == "stop"
    r = job(store, jid)
    assert r["state"] == "RUNNING" and r["lease"]["generation"] == 1 and not r["resumed"]


def test_busy_gpu_wait_does_not_count_but_disk_wait_does(env):
    store, _ = env
    a, b = submit(env, allow_discovery=True), submit(env, allow_discovery=True)
    sup(env).claim(a)
    t = [0.0]
    for _ in range(4):
        sup(env, clock=lambda: t[0], max_waits=1, wait_s=10).run(once=True)
        t[0] += 11
    r = job(store, b)
    assert r["state"] == "WAITING_RESOURCE" and r["waits"] == 0


def test_queue_waiting_counts_waiting_resource_jobs(env):
    jid = submit(env)
    s = sup(env, disk_floor=1 << 60)
    s.next_job()
    assert job(env[0], jid)["state"] == "WAITING_RESOURCE" and s._queue_waiting()


def test_singleton_lease_refuses_a_live_second_supervisor_and_takes_over_a_dead_one(env):
    store, _ = env
    a, b = sup(env), sup(env)
    assert a.step() == "idle"
    with pytest.raises(S.AlreadyRunning, match="already running"):
        b.step()
    a.close()  # releases the lease
    assert b.step() == "idle" and kv(store, S.INST)["owner"] == b.owner
    s = Store(store); s.set(S.INST, {"owner": "ghost", "pid": dead_pid(), "token": None, "heartbeat_at": 0}); s.close()
    c = sup(env)
    assert c.step() == "idle" and kv(store, S.INST)["owner"] == c.owner  # dead holder: taken over


def test_maintenance_is_fenced_to_the_instance_and_numbered_in_one_txn(env):
    store, _ = env
    s = sup(env)
    seed_episodes(s, 8)
    s._hold()
    s.s.set(S.INST, {"owner": "someone-else", "pid": os.getpid(), "token": None, "heartbeat_at": s.clock()})
    with pytest.raises(S.Stale):
        s.maintenance()
    assert kv(store, "supervisor/maintenance/1") is None  # no record written by a displaced instance
    s.s.set(S.INST, {"owner": s.owner, "pid": os.getpid(), "token": None, "heartbeat_at": s.clock()})
    s.maintenance()
    assert kv(store, "supervisor/maintenance/1")["state"] == "COMPLETE" and kv(store, S.MAINT)["n"] == 1


def test_maintenance_crash_is_recorded_failed_and_does_not_crash_loop(env, monkeypatch):
    store, _ = env
    mod = types.ModuleType("hive.maintenance")
    def boom(root, ctx): raise RuntimeError("boom")
    mod.run_cycle = boom
    monkeypatch.setitem(sys.modules, "hive.maintenance", mod)
    monkeypatch.setattr(S.importlib.util, "find_spec", lambda name: True)
    t = [100.0]
    s = sup(env, clock=lambda: t[0])
    seed_episodes(s, 8)
    assert s.step() == "maintenance"  # the loop continues: step returns, nothing raised
    m = kv(store, "supervisor/maintenance/1")
    assert m["state"] == "FAILED" and "RuntimeError: boom" in m["error"]
    assert kv(store, S.MAINT)["last_at"] == 100.0 and not s.maintenance_due() and s.step() == "idle"


def test_start_token_pid_reuse_is_dead_and_unconfirmable_token_uses_heartbeat(env, monkeypatch):
    from hive import storage
    from hive.storage import _start_token
    store, _ = env
    assert _start_token(os.getpid())
    # Simulate a reaped process deterministically: its numeric PID can be
    # reused immediately after wait(), especially during a busy full suite.
    with monkeypatch.context() as m:
        m.setattr(storage, "_alive", lambda pid: False)
        assert not storage._lease_alive(12345, "old-token", 100, 100, 20)
    jid = submit(env)
    sup(env).claim(jid)
    lease = job(store, jid)["lease"]
    s = sup(env)
    assert lease["token"] == _start_token(os.getpid()) and s._live(lease)
    assert not s._live(dict(lease, token="1"))  # same pid, different start time: a reused pid
    now = s.clock()
    assert s._live({"pid": os.getpid(), "token": None, "heartbeat_at": now})
    assert not s._live({"pid": os.getpid(), "token": None, "heartbeat_at": now - 21})  # older than 10 x poll (2 s)
    S._with(store, lambda st: S._mut(st, jid, lambda r: r["lease"].update(token="1")))
    sup(env).run(once=True)  # recovery treats the reused pid as dead and takes the job over
    r = job(store, jid)
    assert r["state"] == "COMPLETE" and r["lease"]["generation"] == 2


def test_executing_adopts_only_a_goal_created_after_the_checkpoint(env, monkeypatch):
    store, _ = env
    jid = submit(env)
    with monkeypatch.context() as m:
        m.setattr(S, "execute_goal", crash)
        with pytest.raises(KeyboardInterrupt):
            sup(env).run(once=True)
    r = job(store, jid)
    assert r["checkpoint"] == "executing" and r["executing_at"]
    s = Store(store)  # a terminal goal under the same content-derived key, from some earlier run
    s.set("operator/goal/" + r["goal_id"], {"goal_id": r["goal_id"], "state": "VERIFIED", "plan": None, "steps": [], "submitted_at": "2000-01-01T00:00:00+00:00"}); s.close()
    calls = []
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: calls.append(1) or fake_receipt())
    kill_lease(store, jid)
    sup(env).run(once=True)
    assert calls == [1] and job(store, jid)["state"] == "COMPLETE"
