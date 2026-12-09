"""P02 focused checks: typed fenced history, crash transactions, projection, persistent Body reattach, lost
acknowledgement readback, duplicate dispatch, PID reuse / access denied, held pause across restart, resource lifetime."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from hive import body_jobs as B
from hive import disk_admission as DA
from hive import work_orders as W
from hive.storage import Fenced, Store, _start_token


@pytest.fixture(autouse=True)
def _fixture_disk_capacity(monkeypatch):
    # These tests exercise tiny fake native effects, not volume admission.
    # Their real scratch is independently admitted by the coordinator runner.
    # Pin the isolated Store's capacity so desktop headroom cannot mask recovery.
    from hive import disk_admission as disk
    monkeypatch.setattr(disk, "free_bytes", lambda path: 8 << 30)

SRC = str(Path(__file__).resolve().parents[1] / "src")

TOOL = """import json, os, sys, time
from pathlib import Path
sys.path.insert(0, %r)
from hive.storage import _start_token
mode = sys.argv[1]
p = json.load(sys.stdin)
art = Path(p["artifact"])
if mode == "verify":
    ok = art.is_file() and art.read_text() == "candidate"
    print(json.dumps({"ok": ok, "discrepancy": "" if ok else "missing candidate", "facts": {}}))
    sys.exit(0)
with open(sys.argv[2], "a") as f:
    f.write("start %%d\\n" %% os.getpid())
ctl = art.parent / ".engine-control"
ctl.mkdir(exist_ok=True)
(ctl / "execute-native.json").write_text(json.dumps({"pid": os.getpid(), "token": _start_token(os.getpid()), "mode": "execute"}))
time.sleep(float(os.environ.get("FAKE_BODY_S", "0.3")))
if os.environ.get("FAKE_BODY_NO_OUTPUT") != "1":
    art.write_text("candidate")
    print(json.dumps({"produced": str(art)}))
""" % SRC


def fixture(tmp_path, seconds="0.3"):
    os.environ["FAKE_BODY_S"] = seconds
    src = tmp_path / "input"; src.mkdir()
    (src / "index.html").write_text("<html>x</html>")
    (tmp_path / "tool.py").write_text(TOOL)
    counter = tmp_path / "starts.txt"
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"capabilities": {"body": {"file": "out.txt", "expect": "candidate", "timeout_s": 60, "repeat_safe": False,
        "actions": {"make": ["{python}", "tool.py", "make", str(counter)]}, "verify": ["{python}", "tool.py", "verify"]}}}))
    job = W.submit(tmp_path / "state", {"goal": "make a body artifact", "input": str(src), "steps": [{"capability": "body"}]}, reg)
    return tmp_path / "state", job["job_id"], counter


def starts(counter):
    return counter.read_text().splitlines() if counter.exists() else []


def wait_for(pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("condition not reached")


def mind(root, jid, env=None):
    code = "import sys,json;from hive import disk_admission as disk;disk.free_bytes=lambda path:8<<30;from hive.work_orders import run_job;print(json.dumps(run_job(sys.argv[1],sys.argv[2])['state']))"
    return subprocess.Popen([sys.executable, "-c", code, str(root), jid], env=dict(os.environ, PYTHONPATH=SRC, **(env or {})),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def body_rec(root, jid):
    s = Store(root)
    try:
        j = s.get(W.JOB + jid)
        a = next((a for st in j["steps"] for a in st["attempts"][-1:]), None)
        return j, (B.get(s, a["invocation_id"]) if a and a.get("invocation_id") else None)
    finally:
        s.close()


# ---------------------------------------------------------------- Store history
def test_fenced_commit_duplicate_crash_and_projection(tmp_path):
    s = Store(tmp_path / "s")
    key = "x/job/j1"
    with __import__("hive.operator_runtime", fromlist=["_txn"])._txn(s):
        s.commit_in_txn(key, fence=None, event_id="e0", event_type="t.created", create=True,
                        mutate=lambda r: r.update(n=0, requirement_revision=1, lease={"owner": "a", "generation": 1}))
    good = {"owner": "a", "generation": 1, "requirement_revision": 1}
    s.commit_record(key, fence=good, event_id="e1", event_type="t.inc", mutate=lambda r: r.update(n=r["n"] + 1))
    dup = s.commit_record(key, fence=good, event_id="e1", event_type="t.inc", mutate=lambda r: r.update(n=r["n"] + 1))
    assert dup["duplicate"] and s.get(key)["n"] == 1                       # duplicate delivery never mutates twice
    with pytest.raises(Fenced):
        s.commit_record(key, fence=dict(good, generation=0), event_id="e2", event_type="t.inc", mutate=lambda r: r.update(n=99))
    with pytest.raises(Fenced):
        s.commit_record(key, fence=dict(good, requirement_revision=0), event_id="e3", event_type="t.inc", mutate=lambda r: r.update(n=99))
    before = len(s.events_after("j1"))
    def crash(r):
        r["n"] = 50
        raise RuntimeError("crash inside the transaction")
    with pytest.raises(RuntimeError):
        s.commit_record(key, fence=good, event_id="e4", event_type="t.inc", mutate=crash)
    assert s.get(key)["n"] == 1 and len(s.events_after("j1")) == before and s.get("event/e4") is None
    p = s.project_job("j1")
    assert p["record"] == s.get(key) and p["gaps"] == [] and p["event_cursor"] == s.get(key)["event_cursor"]
    assert s.project_job("j1", through_seq=s.get("event/e0"))["record"]["n"] == 0
    raw = s.get(key); raw["n"] = 7; s.set(key, raw)                         # untracked writer
    s.commit_record(key, fence=good, event_id="e5", event_type="t.inc", mutate=lambda r: r.update(n=r["n"] + 1))
    p = s.project_job("j1")
    assert p["record"]["n"] == 8 and len(p["gaps"]) == 1                    # reported, never hidden
    s.close()


def test_projection_rebuilds_work_order_from_history(tmp_path):
    root, jid, _ = fixture(tmp_path)
    done = W.run_job(root, jid)
    assert done["state"] == "VERIFIED", done["blocker"]
    p = W.projection(root, jid)
    assert p["matches_current"] and p["typed_events"] >= 6 and p["event_cursor"] == done["event_cursor"]
    assert done["cursor"] == 1                                              # step index, distinct from event_cursor


# ---------------------------------------------------------------- Body lifecycle
def test_body_end_to_end_handles_and_disk_lifetime(tmp_path):
    root, jid, counter = fixture(tmp_path)
    done = W.run_job(root, jid)
    assert done["state"] == "VERIFIED", done["blocker"]
    a = done["steps"][0]["attempts"][0]
    assert a["body"] and a["outbox_state"] == "RECONCILED" and a["operation_id"] == f"{jid}/r1/step-1"
    j, inv = body_rec(root, jid)
    assert inv["state"] == "EXITED" and inv["outcome"] == "ok"
    for k in ("launch", "runner", "adapter", "native"):
        assert isinstance(inv[k]["pid"], int) and inv[k]["token"]
    assert inv["native"]["pid"] == inv["adapter"]["pid"]                    # fake tool reports itself as native
    assert inv["runner"]["pid"] != os.getpid() and inv["disk_owner"] == "body" and inv["disk_released"]
    s = Store(root)
    l = s.get(DA.REC + inv["disk_rid"])
    assert l["state"] == "RELEASED" and l["owner_history"][0]["to"]["pid"] == inv["runner"]["pid"]
    assert l["owner_history"][0]["operation_id"] == inv["operation_id"]
    s.close()
    assert len(starts(counter)) == 1


def test_mind_replacement_reattaches_same_body(tmp_path):
    root, jid, counter = fixture(tmp_path, "4")
    m = mind(root, jid)
    _, inv = wait_for(lambda: (r := body_rec(root, jid))[1] and r[1].get("native") and r)
    gen1 = body_rec(root, jid)[0]["generation"]
    m.kill(); m.wait(10)                                                    # designated Mind replacement (only that process)
    _, live = body_rec(root, jid)
    assert B.identity_state(live["runner"]) == "alive" and B.identity_state(live["native"]) == "alive"
    s = Store(root)
    l = s.get(DA.REC + live["disk_rid"])
    assert l["state"] == "RESERVED" and l["pid"] == live["runner"]["pid"]   # Body still owns its reservation
    s.close()
    assert W.next_runnable(root) == jid
    done = W.run_job(root, jid)                                             # new owner, new generation
    assert done["state"] == "VERIFIED", done["blocker"]
    a = done["steps"][0]["attempts"][0]
    assert done["generation"] == gen1 + 1 and a["reattached"][0]["generation"] == gen1 + 1
    assert a["reattached"][0]["runner"]["pid"] == inv["runner"]["pid"] and a["reattached"][0]["native"] == inv["native"]
    _, final = body_rec(root, jid)
    assert final["invocation_id"] == inv["invocation_id"] and final["state"] == "EXITED" and final["outcome"] == "ok"
    assert len(starts(counter)) == 1


def test_lost_acknowledgement_is_reconciled_by_native_readback(tmp_path):
    root, jid, counter = fixture(tmp_path)
    B.set_fault(root, f"{jid}/r1/step-1", "suppress_ack_after_effect", "P02 controlled lost-ack test")
    done = W.run_job(root, jid)
    assert done["state"] == "VERIFIED", done["blocker"]
    _, inv = body_rec(root, jid)
    assert inv["state"] == "RECONCILED" and inv["reconciled_by"] == "native_readback" and inv["exit"] is None
    assert inv["fault"]["controlled_injection"] and inv["disk_released"]["outcome"] == "confirmed-by-readback"
    s = Store(root)
    ev = s.read_artifact(inv["readback"])["evidence"]
    assert ev["proves_result"] and ev["liveness"] == {"runner": "dead", "adapter": "dead", "native": "dead"}
    s.close()
    assert len(starts(counter)) == 1                                        # one start, one effect


def test_unprovable_lost_ack_stays_unknown_and_never_relaunches(tmp_path, monkeypatch):
    root, jid, counter = fixture(tmp_path)
    monkeypatch.setenv("FAKE_BODY_NO_OUTPUT", "1")
    s = Store(root)
    s.set(B.FAULT + f"{jid}/r1/step-1", {"kind": "suppress_ack_after_effect", "label": "test", "controlled_injection": True})
    s.close()
    # The adapter exits 0 with empty output; the runner treats {} as ok, applies the fault and never acknowledges.
    done = W.run_job(root, jid)
    assert done["state"] == "BLOCKED" and "unknown" in done["blocker"]
    _, inv = body_rec(root, jid)
    assert inv["state"] == "UNKNOWN"
    W.retry(root, jid, "operator retry without reconciliation")
    again = W.run_job(root, jid)
    assert again["state"] == "BLOCKED"                                      # uncertain hold/invocation blocks a new start
    assert len(starts(counter)) == 1


def test_duplicate_runner_and_abandoned_launch(tmp_path):
    root = tmp_path / "s"; s = Store(root)
    s.set("wo/job", {"lease": None})
    art = tmp_path / "a" / "out.txt"; art.parent.mkdir()
    req = tmp_path / "req.json"; req.write_text("{}")
    kw = dict(job_key="wo/job", fence=None, operation_id="op1", request_ref="r", input_digest="d",
              argv=[sys.executable, "-c", "print('{}')"], cwd=str(tmp_path), packet_path=req, artifact=art, timeout_s=10)
    from hive import operator_runtime as O
    with O._txn(s):
        B.prepare_in_txn(s, invocation_id="i1", **kw)
    with pytest.raises(B.BodyUncertain):                                    # unresolved invocation: no second start
        with O._txn(s):
            B.prepare_in_txn(s, invocation_id="i2", **kw)
    rec_launch = {"pid": os.getpid(), "token": "reused-pid-other-start"}    # PID reuse: live PID, different start token
    s.commit_record(B.INV + "i1", fence=None, event_id="x1", event_type="t", mutate=lambda r: r.update(launch=rec_launch, prepared_at=time.time() - 120))
    assert B.identity_state(rec_launch) == "dead"
    out = B.reconcile(s, job_key="wo/job", fence=None, operation_id="op1")
    assert out["state"] == "ABANDONED" and out["outcome"] == "not_started"
    assert "refused" in B._run(s, "i1")                                     # a late runner cannot start after fencing out
    assert any(e["event_type"] == "body.runner_refused" for e in s.events_after("i1"))
    with O._txn(s):
        B.prepare_in_txn(s, invocation_id="i2", **kw)                       # proven not started: a fresh invocation is allowed
    s.close()


def test_identity_reuse_and_access_denied(monkeypatch):
    me = {"pid": os.getpid(), "token": _start_token(os.getpid())}
    assert B.identity_state(me) == "alive"
    assert B.identity_state(dict(me, token="other-start")) == "dead"       # reused PID
    monkeypatch.setattr(B, "_start_token", lambda pid: None)               # access denied
    assert B.identity_state(me) == "unknown"
    assert B.identity_state(None) == "unknown"


def test_reconcile_keeps_unknown_runner_attached(tmp_path, monkeypatch):
    root, jid, counter = fixture(tmp_path, "3")
    m = mind(root, jid)
    wait_for(lambda: (r := body_rec(root, jid))[1] and r[1].get("adapter"))
    m.kill(); m.wait(10)
    with monkeypatch.context() as mp:
        mp.setattr(B, "_start_token", lambda pid: None)                     # runner becomes inaccessible
        s = Store(root)
        out = B.reconcile(s, job_key=W.JOB + jid, fence=None, operation_id=f"{jid}/r1/step-1")
        assert out["state"] == "RUNNING" and out["readback"] is None       # no readback while identity is unknown
        s.close()
    done = W.run_job(root, jid)
    assert done["state"] == "VERIFIED", done["blocker"]
    assert len(starts(counter)) == 1


# ---------------------------------------------------------------- controls, fences, pause
def test_stale_generation_after_amendment_keeps_late_result_as_evidence(tmp_path):
    root, jid, counter = fixture(tmp_path, "3")
    m = mind(root, jid)
    wait_for(lambda: (r := body_rec(root, jid))[1] and r[1].get("runner"))
    W.amend(root, jid, "tighten the caption", "operator")
    out, err = m.communicate(timeout=60)
    assert m.returncode == 0, err
    s = Store(root)
    assert any(e["event_type"] == "workorder.stale_writer" for e in s.events_after(jid))
    s.close()
    j = W.inspect(root, jid)
    assert j["requirement_revision"] == 2 and j["lease"] is None and j["state"] == "RUNNING"
    done = W.run_job(root, jid)
    assert done['state'] == 'BLOCKED' and 'earlier-revision' in done['blocker']
    a = done["steps"][0]["attempts"][0]
    assert a["requirement_revision"] == 1 and a["reattached"][0]["generation"] == 2   # producing revision retained
    assert a['state'] == 'INTERRUPTED' and done['cursor'] == 0
    assert len(starts(counter)) == 1


def test_held_pause_survives_restart_and_needs_matching_resume(tmp_path):
    from test_work_orders import order, site
    root = tmp_path / "state"
    j = W.submit(root, order(site(tmp_path / "input")))
    ctl = W.control(root, j["job_id"], "pause", reason="operator hold")
    assert W.inspect(root, j["job_id"])["state"] == "PAUSED"
    code = "import sys,json;from hive.work_orders import next_runnable,run_job;print(json.dumps([next_runnable(sys.argv[1]),run_job(sys.argv[1],sys.argv[2])['state']]))"
    p = subprocess.run([sys.executable, "-c", code, str(root), j["job_id"]], env=dict(os.environ, PYTHONPATH=SRC), capture_output=True, text=True, timeout=60)
    assert json.loads(p.stdout) == [None, "PAUSED"], p.stderr              # fresh process: still held, nothing claimed
    with pytest.raises(ValueError, match="stale"):
        W.control(root, j["job_id"], "resume", intent_id="ctl-wrong")
    s = Store(root)
    assert any(e["event_type"] == "workorder.control_stale" for e in s.events_after(j["job_id"]))
    s.close()
    W.control(root, j["job_id"], "resume", intent_id=ctl["intent_id"])
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    assert [c["status"] for c in done["controls"]] == ["RELEASED", "APPLIED"]


def test_checkpoint_pause_is_not_held(tmp_path):
    from test_work_orders import order, site
    root = tmp_path / "state"
    j = W.submit(root, order(site(tmp_path / "input")))
    first = W.run_job(root, j["job_id"], max_steps=1)
    assert first["state"] == "PAUSED" and first["desired_state"] == "RUNNING"
    assert W.next_runnable(root) == j["job_id"]
    assert W.run_job(root, j["job_id"])["state"] == "VERIFIED"


def test_cancel_separates_request_ack_exit_and_resources(tmp_path):
    root, jid, counter = fixture(tmp_path, "20")
    m = mind(root, jid)
    wait_for(lambda: (r := body_rec(root, jid))[1] and r[1].get("native"))
    W.control(root, jid, "cancel", reason="operator stop")
    out, err = m.communicate(timeout=90)
    assert json.loads(out) == "BLOCKED", err
    j, inv = body_rec(root, jid)
    c = inv["cancel"]
    assert c["requested_at"] <= c["acknowledged_at"] <= c["exit_observed_at"]
    assert c["resource_released_at"] is None and inv["outcome"] == "unknown" and inv["disk_held"]["state"] == "UNCERTAIN"
    assert B.identity_state(inv["native"]) == "dead" and B.identity_state(inv["adapter"]) == "dead"
    s = Store(root)
    assert s.get(DA.REC + inv["disk_rid"])["state"] == "UNCERTAIN"          # unknown effect stays charged
    s.close()
    assert j["controls"][0]["status"] == "ACKNOWLEDGED" and j["desired_state"] == "CANCELLED"
    assert len(starts(counter)) == 1


# ---------------------------------------------------------------- coding-harness resource envelope (P03 shared API)
from hive import resource_leases as RL

RESIDENT = {"modelKey": "openai/gpt-oss-20b", "context_length": 32768, "parallel": 4, "config_sha256": "cfg-fixture", "identity_sha256": "instance-fixture"}


def test_harness_reservation_uses_declared_sdk_and_admitted_temp(harness, monkeypatch):
    seen = []
    def snapshot(model_id, fixture=False, *, sdk_root=None, capture_dir=None):
        seen.append((model_id, fixture, sdk_root, capture_dir))
        return dict(RESIDENT)
    monkeypatch.setattr(RL, "_harness_snapshot", snapshot)
    lease = RL.reserve_harness(harness, "sdk-capture", 10, 10, 60, model_id="openai/gpt-oss-20b", context_length=32768,
                               invocation_id="sdk-inv", fixture=True, sdk_root="C:/existing-sdk", capture_dir="D:/owned-inv/tmp")
    assert seen == [("openai/gpt-oss-20b", True, "C:/existing-sdk", "D:/owned-inv/tmp")]
    assert lease["resident_identity_sha256"] == "instance-fixture"
    s = Store(harness)
    try: assert s.read_artifact(lease["resident_capture_ref"])["snapshot"] == RESIDENT
    finally: s.close()
    RL.settle_harness(harness, lease["rid"], 1, 1, 1, completion_observed=True, outcome="ok")


@pytest.fixture
def harness(tmp_path, monkeypatch):
    monkeypatch.setattr(RL, "_harness_snapshot", lambda model_id, fixture=False: dict(RESIDENT))
    store = tmp_path / "acct"
    st = RL.status(store, fixture=True)
    need = {"in": 100000, "out": 100000, "active_s": 10000}
    RL.grant(store, active_s=need["active_s"], in_tokens=need["in"], out_tokens=need["out"], authority="test", basis="fixture headroom", fixture=True)
    return store


def hreserve(store, op, i=20000, o=4000, ctx=32768, model="openai/gpt-oss-20b", inv="inv-1"):
    return RL.reserve_harness(store, op, i, o, 60, model_id=model, context_length=ctx, invocation_id=inv, fixture=True)


def test_harness_envelope_binds_resident_context_and_keeps_role_caps(harness):
    l = hreserve(harness, "op:inv-1:req1")                                  # 24000 tokens: above the 4096/2048 role caps
    assert l["category"] == "coding_harness" and l["context_length"] == 32768 and l["resident_config_sha256"] == "cfg-fixture"
    assert l["invocation_id"] == "inv-1" and l["parallel"] == 4
    with pytest.raises(RL.Refused, match="role cap"):
        RL.reserve(harness, "plain", 5000, 100, 60, fixture=True)            # ordinary local inference unchanged
    with pytest.raises(RL.Refused, match="only by reserve_harness"):
        RL.reserve(harness, "forged", 10, 10, 60, category="coding_harness", fixture=True)
    with pytest.raises(RL.Refused, match="another lease is live"):
        hreserve(harness, "op:inv-2:req1", 10, 10, inv="inv-2")             # same exclusive GPU concurrency
    RL.settle_harness(harness, l["rid"], 1000, 200, 3.0, completion_observed=True, outcome="ok")
    for bad in (dict(i=30000, o=4000), dict(ctx=8192, i=10, o=10), dict(model="other/model", i=10, o=10)):
        with pytest.raises(RL.Refused):
            hreserve(harness, "op:bad:" + str(sorted(bad.items())), **bad)
    ok, why = RL.validate_ticket({"rid": l["rid"], "in": l["in"], "out": l["out"], "timeout_s": 60, "store": str(harness)})
    assert not ok                                                            # settled: no dispatch on it


def test_harness_unknown_holds_slot_until_completion_evidence(harness):
    l = hreserve(harness, "op:inv-1:req1")
    before = RL.status(harness, fixture=True)
    u = RL.settle_harness(harness, l["rid"], None, None, 60, completion_observed=False, outcome="timeout")
    assert u["state"] == "UNKNOWN" and u["completion_observed"] is False
    st = RL.status(harness, fixture=True)
    assert st["physical_holds"] == [l["rid"]] and st["reserved"] == before["reserved"]          # full charge retained
    assert RL.eligible(harness, 10, 10, 10, category="coding_harness", fixture=True)[0] is False
    assert RL.settle(harness, l["rid"], 0, 0, 0, "unknown")["state"] == "UNKNOWN"               # ordinary unknown cannot free it
    with pytest.raises(RL.Refused, match="another lease is live"):
        hreserve(harness, "op:inv-2:req1", 10, 10, inv="inv-2", )
    RL.reconcile(harness, now=time.time() + 10 ** 6, fixture=True)                              # expiry/owner death: still held
    assert RL.status(harness, fixture=True)["physical_holds"] == [l["rid"]]
    done = RL.reconcile_harness(harness, l["rid"], evidence="lms ps: openai/gpt-oss-20b idle, queued 0")
    assert done["state"] == "SETTLED" and done["outcome"] == "finished_without_usage"
    assert done["settled_usage"]["in"] == l["in"] and done["settled_usage"]["out"] == l["out"]  # never refunded
    assert RL.status(harness, fixture=True)["physical_holds"] == []
    hreserve(harness, "op:inv-2:req1", 10, 10, inv="inv-2")                                     # slot free again


def test_harness_finished_without_usage_releases_slot_with_full_charge(harness):
    l = hreserve(harness, "op:inv-1:req1", 1000, 500)
    done = RL.settle_harness(harness, l["rid"], None, None, 4.2, completion_observed=True, outcome="ok")
    assert done["state"] == "SETTLED" and done["outcome"] == "finished_without_usage"
    assert done["settled_usage"] == {"in": 1000, "out": 500, "active_s": 4.2}
    assert RL.status(harness, fixture=True)["physical_holds"] == []
    measured = RL.settle_harness(harness, hreserve(harness, "op:inv-1:req2", 1000, 500)["rid"], 700, 120, 2.0, completion_observed=True, outcome="ok")
    assert measured["outcome"] == "ok" and measured["settled_usage"]["in"] == 700


# ---------------------------------------------------------------- source fencing, held pause, invocation-bound recovery, harness seam
from hive import source_workflow as SW


def test_source_creation_rebuilds_without_a_live_record(tmp_path):
    import test_source_workflow as T
    root, contract, _ = T.make(tmp_path)
    job = SW.submit(root, contract)
    s = Store(root)
    projection = s.project_job(job["job_id"])
    assert projection["record"] == job and projection["gaps"] == []
    assert s.events_after(job["job_id"])[0]["event_type"] == "source.submitted"
    s.close()


def test_composition_commit_uses_captured_fence_and_typed_history(tmp_path):
    from hive import compositions as C
    s = Store(tmp_path / "state")
    job = {"job_id": "wo-comp", "requirement_revision": 1,
           "lease": {"owner": "first", "generation": 1}, "composition": {"calls": []}}
    with __import__("hive.operator_runtime", fromlist=["_txn"])._txn(s):
        s.commit_in_txn(W.JOB + "wo-comp", fence=None, event_id="created", event_type="workorder.submitted",
                        create=True, mutate=lambda r: r.update(job))
    token = W._EXEC_FENCE.set({"job_id": "wo-comp", "owner": "first", "generation": 1, "requirement_revision": 1})
    try:
        C._mut(s, "wo-comp", lambda j, c: c["calls"].append("first result"))
        W._mut(s, "wo-comp", None, lambda j: j.update(lease={"owner": "second", "generation": 2}))
        with pytest.raises((Fenced, W.IntegrityError)):
            C._mut(s, "wo-comp", lambda j, c: c["calls"].append("late result"))
        actual = s.get(W.JOB + "wo-comp")
        assert actual["composition"]["calls"] == ["first result"]
        rebuilt = s.project_job("wo-comp")
        assert rebuilt["record"] == actual and rebuilt["gaps"] == []
    finally:
        W._EXEC_FENCE.reset(token)
        s.close()


def test_harness_recovery_without_intent_can_retry_but_unknown_cannot(tmp_path, monkeypatch):
    import types
    s = Store(tmp_path / "store")
    pk = {"packet_ref": s.put_artifact({"messages": [{"role": "user", "content": "task"}]}), "limits": {"in": 100, "out": 100}}
    st = {"operation_id": "sj/r1/propose#1", "invocations": [{"invocation_id": "never-dispatched"}]}
    monkeypatch.setattr(SW, "_harness_module", lambda: types.SimpleNamespace(recover=lambda *_: None))
    assert SW._recon_propose(s, tmp_path, pk, st, None, {"harness": {"route": "opencode-local"}}, "sj", 1) is None
    def uncertain(*_): raise SW.NeedsReconciliation("intent exists and outcome unknown", "read back")
    monkeypatch.setattr(SW, "_harness_module", lambda: types.SimpleNamespace(recover=uncertain))
    with pytest.raises(SW.NeedsReconciliation):
        SW._recon_propose(s, tmp_path, pk, st, None, {"harness": {"route": "opencode-local"}}, "sj", 1)
    s.close()


def test_source_stale_generation_cannot_commit_and_late_write_is_evidence(tmp_path):
    import test_source_workflow as T
    store, contract, _ = T.make(tmp_path)
    jid = SW.submit(store, contract)["job_id"]
    s = Store(store)
    first = SW._claim(s, jid)
    lz = s.get(SW.JOB + jid); lz["lease"]["pid"] = 2 ** 22 - 1; lz["lease"]["token"] = "gone"; s.set(SW.JOB + jid, lz)  # first owner died
    second = SW._claim(s, jid)
    assert second["generation"] == first["generation"] + 1
    token = SW._FENCE.set(dict(first, jid=jid))
    try:
        with pytest.raises(Fenced):
            SW._beat(s, jid)                                                # stale heartbeat
        with pytest.raises(Fenced):
            SW._mut(s, jid, lambda j: j.update(state="FAILED"))             # stale terminal write
    finally:
        SW._FENCE.reset(token)
    assert s.get(SW.JOB + jid)["state"] == "RUNNING" and s.get(SW.JOB + jid)["lease"]["owner"] == second["owner"]
    s.close()


def test_source_held_pause_is_not_auto_selected(tmp_path):
    import test_source_workflow as T
    store, contract, _ = T.make(tmp_path)
    jid = SW.submit(store, contract)["job_id"]
    ctl = SW.control(store, jid, "pause", reason="hold")
    assert SW.next_runnable(store) is None
    assert SW.run_job(store, jid)["state"] == "PAUSED"                     # claim refused while held
    with pytest.raises(ValueError):
        SW.control(store, jid, "resume", intent_id="ctl-wrong")
    SW.control(store, jid, "resume", intent_id=ctl["intent_id"])
    assert SW.next_runnable(store) == jid


def test_recover_reply_binds_to_the_interrupted_invocation(tmp_path):
    s = Store(tmp_path / "store")
    messages = [{"role": "user", "content": "same packet"}]
    ref = s.put_artifact({"messages": messages})
    (tmp_path / "model").mkdir()
    data = {"model": "m", "id": "earlier", "choices": [{"message": {"content": '{"edits":[]}'}, "finish_reason": "stop"}]}
    row = {"status": "ok", "seed": 2026112901, "started_at": 1000.0, "request_body": json.dumps({"model": "m", "messages": messages}), "response_text": json.dumps(data)}
    (tmp_path / "model/model_calls.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    inv = {"invocation_id": "inv-now", "started_unix": 2000.0}
    assert SW._recover_reply(s, tmp_path, {"packet_ref": ref}, inv, 2026112901) is None   # identical EARLIER call is not this invocation
    row2 = dict(row, started_at=2001.0, response_text=json.dumps(dict(data, id="current")))
    with (tmp_path / "model/model_calls.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row2) + "\n")
    r = SW._recover_reply(s, tmp_path, {"packet_ref": ref}, inv, 2026112901)
    assert r["provider_request_id"] == "current" and r["recovery_binding"] == "invocation-start+seed+messages" and r["invocation_id"] == "inv-now"
    assert SW._recover_reply(s, tmp_path, {"packet_ref": ref}, inv, 2026112902) is None   # other attempt's seed
    s.close()


def test_harness_receipt_requires_echo_and_never_fabricates_zero_usage(tmp_path):
    s = Store(tmp_path / "store")
    j = {"job_id": "sj-h", "steps": {}, "usage": {"in": 0, "out": 0, "active_s": 0.0, "calls": 0}, "lease": {}}
    s.set(SW.JOB + "sj-h", j)
    ident = {"operation_id": "sj-h/r1/propose#1", "invocation_id": "inv-1", "source_request_digest": "d1", "harness_request_digest": "h1"}
    with pytest.raises(SW.Blocked):
        SW._harness_receipt(s, "sj-h", 1, ident, {"invocation_id": "minted-by-adapter", "source_request_digest": "d1", "edits": []})
    rc = SW._harness_receipt(s, "sj-h", 1, ident, {"invocation_id": "inv-1", "source_request_digest": "d1", "edits": [{"file": "a", "find": "x", "replace": "y"}],
                                                  "usage": {"in": 900, "out": None, "coverage": "partial"}, "provider": "opencode", "model": "openai/gpt-oss-20b",
                                                  "native": {"session_id": "ses", "turn_id": "t1"}})
    u = s.get(SW.JOB + "sj-h")["usage"]
    assert u["in"] == 900 and u["out"] == 0 and u["calls"] == 0 and u["harness_invocations"] == 1
    assert u["unknown"] == [{"invocation_id": "inv-1", "dimensions": ["active_s", "calls", "out"], "coverage": "partial"}]
    assert rc["usage_unknown"] == ["active_s", "calls", "out"] and rc["active_s"] is None and rc["harness_request_digest"] == "h1"
    s.close()


def test_harness_usage_is_booked_once_per_invocation_including_recovery(tmp_path, monkeypatch):
    import types
    s = Store(tmp_path / "store")
    inv = {"invocation_id": "inv-1", "op_key": "sj-h:propose#1:1", "started_unix": time.time()}
    j = {"job_id": "sj-h", "steps": {"propose#1": {"op_key": "sj-h:propose#1:1", "operation_id": "sj-h/r1/propose#1", "state": "STARTED", "tries": 1, "invocations": [inv]}},
         "usage": {"in": 0, "out": 0, "active_s": 0.0, "calls": 0}, "lease": {}}
    s.set(SW.JOB + "sj-h", j)
    pkt = s.put_artifact({"messages": [{"role": "user", "content": "p"}]})
    pk = {"packet_ref": pkt, "limits": {"in": 4096, "out": 2048}}
    digest = SW._sha(SW._canon({"messages": [{"role": "user", "content": "p"}], "limits": pk["limits"]}))
    result = {"invocation_id": "inv-1", "source_request_digest": digest, "edits": [], "usage": {"in": 10, "out": 5, "calls": 3, "coverage": "complete"}, "active_s": 1.5}
    ident = {"operation_id": "sj-h/r1/propose#1", "invocation_id": "inv-1", "source_request_digest": digest}
    SW._harness_receipt(s, "sj-h", 1, ident, result)
    SW._harness_receipt(s, "sj-h", 1, ident, result)                         # repeat after a crash before step DONE
    seen = []
    monkeypatch.setitem(sys.modules, "hive.harness_adapter", types.SimpleNamespace(propose=None, recover=lambda s_, i: seen.append(i) or result))
    rc = SW._recon_propose(s, tmp_path, pk, s.get(SW.JOB + "sj-h")["steps"]["propose#1"], None, {"harness": {"route": "opencode"}}, "sj-h", 1)
    u = s.get(SW.JOB + "sj-h")["usage"]
    assert u["in"] == 10 and u["out"] == 5 and u["calls"] == 3 and u["active_s"] == 1.5 and u["harness_invocations"] == 1
    assert seen[0]["invocation_id"] == "inv-1" and rc["invocation_id"] == "inv-1"              # recovered through the normal receipt path
    assert s.get(SW.JOB + "sj-h")["steps"]["propose#1"]["invocations"][-1]["usage_booked"] is True
    s.close()
