"""Opt-in until-completion occupancy for side calls on the canonical lease protocol (fixture accounting on the test's own
store): an uncertain send keeps its GPU slot across expiry and owner death until its owner's positive response or an
invocation-bound positive completion; idle inventory never releases an uncertain send."""
import pytest

from hive import resource_leases as RL
from hive import side_tasks as ST
from hive import work_orders as W
from hive.storage import Store
from test_side_tasks import env, register, dead_dispatch  # noqa: F401  (pytest fixture + helpers)


def test_real_loopback_timeout_retains_opt_in_slot(tmp_path):
    from hive import m2_model as M
    import test_source_workflow as T
    root = tmp_path / "store"
    stub = T.Stub(["late response"], delay=2)
    try:
        result = M.source_call(root, tmp_path / "call", [{"role": "user", "content": "Explain the risk"}],
                               "loopback-unknown", 1, timeout_s=.5, stub_endpoint=stub.url,
                               hold_until_completion=True)
        assert result["outcome"] == "unknown" and result["transport_status"] == "timeout"
        assert RL.status(root)["physical_holds"] == [result["lease"]]
        assert not RL.eligible(root, 10, 10, 10)[0]
    finally:
        stub.close()


def test_no_lease_cannot_prove_a_stalled_live_dispatch_never_sent(env, monkeypatch):
    import os
    from hive.storage import _start_token
    s, wo, _ = env
    monkeypatch.setattr(ST, "_accounting", lambda s_: (s_, True))
    sid = ST.ask(s, wo, "Explain the risk", intent_id="live-no-lease")["job_id"]
    dead_dispatch(s, sid, sid + ":answer:1")
    ST._settle_dead(s, sid)
    rec = s.get(W.JOB + sid)
    rec["blocker"]["dead_owner"].update(pid=os.getpid(), token=_start_token(os.getpid()))
    s.set(W.JOB + sid, rec)
    with pytest.raises(RL.Refused, match="may still be alive"):
        ST.reconcile_hold(s, sid, authority="operator")
    assert s.get(W.JOB + sid)["state"] == "UNKNOWN"

BUSY = [{"identifier": "base", "modelKey": "base", "status": "generating", "queued": 0}]
IDLE = [{"identifier": "base", "modelKey": "base", "status": "idle", "queued": 0}]


def _edit(root, rid, **fields):
    s = Store(root)
    try:
        l = s.get("resources/lease/" + rid)
        l.update(fields)
        s.set("resources/lease/" + rid, l)
    finally:
        s.close()


def test_ordinary_lease_semantics_are_unchanged(tmp_path):
    root = tmp_path / "st"
    a = RL.reserve(root, "plain", 10, 10, 10)
    assert "occupancy" not in a
    _edit(root, a["rid"], expires_at=0)                                            # expired, never settled
    assert RL.status(root)["physical_holds"] == [] and RL.status(root)["unknown_leases"] == [a["rid"]]
    RL.reserve(root, "next", 10, 10, 10)                                           # an expired ordinary lease no longer blocks


@pytest.mark.parametrize("lost", [{"expires_at": 0}, {"token": "1"}], ids=["expiry_race", "death_race"])
def test_reserved_hold_cannot_disappear_between_reconcile_and_admission(tmp_path, monkeypatch, lost):
    root = tmp_path / "store"
    lease = RL.reserve(root, "held-before-race", 100, 100, 100, hold_model="base")
    original = RL._reconcile

    def race(s, k, now):
        result = original(s, k, now)
        _edit(root, lease["rid"], **lost)
        return result

    monkeypatch.setattr(RL, "_reconcile", race)
    with pytest.raises(RL.Refused, match="another lease is live"):
        RL.reserve(root, "must-not-overlap", 10, 10, 10)
    s = Store(root)
    try:
        assert s.get("resources/lease/" + lease["rid"])["state"] == "RESERVED"
        assert not s.get("resources/ops/must-not-overlap")
    finally:
        s.close()


def test_hold_model_is_plain_local_inference_only(tmp_path):
    root = tmp_path / "st"
    with pytest.raises(RL.Refused, match="completion occupancy"):
        RL.reserve(root, "x", 10, 10, 10, hold_model="")
    with pytest.raises(RL.Refused, match="completion occupancy"):
        RL.reserve(root, "y", 10, 10, 10, hold_model="base", resident_trial_id="t", model_id="base")


@pytest.mark.parametrize("lost", [{"expires_at": 0}, {"token": "1"}], ids=["ttl_expiry", "owner_dead"])
def test_held_send_survives_expiry_and_owner_death(tmp_path, monkeypatch, lost):
    root = tmp_path / "st"
    l = RL.reserve(root, "sq-a:answer:1", 100, 100, 100, hold_model="base")
    assert l["occupancy"] == "until_completion" and l["occupancy_model"] == "base"
    _edit(root, l["rid"], **lost)
    st = RL.status(root)
    assert st["physical_holds"] == [l["rid"]] and st["reserved"]["in"] == 100     # still charged in full and occupying its slot
    assert not RL.eligible(root, 10, 10, 10)[0]
    with pytest.raises(RL.Refused, match="another lease is live"):
        RL.reserve(root, "ordinary", 10, 10, 10)
    with pytest.raises(RL.Refused, match="observed idle|idle"):
        monkeypatch.setattr(RL, "_lms_resident_rows", lambda lms: BUSY)
        RL.reconcile_occupancy(root, l["rid"], authority="operator")
    if "token" in lost:   # another process (here: a different start token) cannot assert completion through settle
        with pytest.raises(RL.Refused, match="only its owner"):
            RL.settle(root, l["rid"], 1, 1, 1, "ok")
        monkeypatch.setattr(RL, "_lms_resident_rows", lambda lms: IDLE)
        with pytest.raises(RL.Refused, match="invocation-bound"):
            RL.reconcile_occupancy(root, l["rid"], authority="operator")
        assert RL.status(root)["physical_holds"] == [l["rid"]]
        return  # dead owner has no qualified per-request terminal probe; hold remains
    else:                 # the live owner's late positive response releases it with measured usage
        done = RL.settle(root, l["rid"], 40, 5, 3, "ok")
        assert done["outcome"] == "ok" and done["settled_usage"]["in"] == 40
    st = RL.status(root)
    assert done["state"] == "SETTLED" and st["physical_holds"] == [] and st["reserved"]["in"] == 0
    RL.reserve(root, "ordinary", 10, 10, 10)


def test_uncertain_send_needs_observed_idle_server_and_pre_send_error_does_not_hold(tmp_path, monkeypatch):
    root = tmp_path / "st"
    l = RL.reserve(root, "sq-b:answer:1", 100, 100, 100, hold_model="base")
    with pytest.raises(RL.Refused, match="live owner"):
        RL.reconcile_occupancy(root, l["rid"], authority="operator")              # a live reservation settles through its owner
    assert RL.settle(root, l["rid"], 100, 100, 100, "timeout")["state"] == "UNKNOWN"   # sent, no positive response
    assert RL.status(root)["physical_holds"] == [l["rid"]]
    with pytest.raises(ValueError):
        RL.reconcile_occupancy(root, l["rid"], authority=" ")
    def unavailable(lms):
        raise OSError("lms missing")
    for rows in (unavailable, lambda lms: BUSY, lambda lms: IDLE, lambda lms: [], lambda lms: [dict(IDLE[0], queued=1)], lambda lms: "not a list"):
        monkeypatch.setattr(RL, "_lms_resident_rows", rows)
        with pytest.raises(RL.Refused):
            RL.reconcile_occupancy(root, l["rid"], authority="operator")
        assert RL.status(root)["physical_holds"] == [l["rid"]]
    monkeypatch.setattr(RL, "_lms_resident_rows", lambda lms: IDLE)
    with pytest.raises(RL.Refused, match="invocation-bound"):
        RL.reconcile_occupancy(root, l["rid"], authority="operator")
    RL.settle(root, l["rid"], 45, 6, 101, "ok")  # original owner's late positive response
    assert RL.reconcile_occupancy(root, l["rid"], authority="operator")["state"] == "SETTLED"
    p = RL.reserve(root, "sq-c:answer:1", 100, 100, 100, hold_model="base")
    assert RL.settle(root, p["rid"], 0, 0, 0.1, "error")["state"] == "SETTLED"   # pre-send failure: distinct, no hold
    assert RL.status(root)["physical_holds"] == []


def test_side_timeout_holds_gpu_until_reconciled(env, monkeypatch):
    s, wo, _ = env
    monkeypatch.setattr(ST, "_accounting", lambda s_: (s_, True))
    sid = ST.ask(s, wo, "Explain the risk", intent_id="hold1")["job_id"]

    def timed_out(s_, out_dir, pkt, model_id, op_key):   # what source_call(hold_until_completion=True) books and returns after a timeout
        l = RL.reserve(s_, op_key, 100, 100, 100, fixture=True, hold_model=model_id)
        RL.settle(s_, l["rid"], 100, 100, 100, "unknown")
        return {"content": "", "usage": {}, "status": "transport_failure", "finish": None, "lease": l["rid"], "active_s": 100.0, "outcome": "unknown",
                "transport_status": "timeout", "http_status": None, "requested_model": model_id, "response_model": None, "timing": {}}
    monkeypatch.setattr(ST, "_call", timed_out)
    with register(s):
        ST.drain(s, boundary="idle")
        assert ST.drain(s, boundary="idle") is None                               # never re-dispatched
    c = s.get(W.JOB + sid)
    inv = c["invocations"][-1]
    assert c["state"] == "UNKNOWN" and inv["cause"]["transport_status"] == "timeout" and inv["lease_rid"].startswith("rf-")
    assert c["usage"]["model_calls"] is None and c["usage"]["input_tokens"] is None and inv["usage"]["coverage"] == "unknown"
    assert c["blocker"]["lease_rid"] == inv["lease_rid"] and inv["resource_hold"] == ST.HOLD_LABEL
    assert RL.status(s, fixture=True)["physical_holds"] == [inv["lease_rid"]]
    assert not RL.eligible(s, 10, 10, 10, fixture=True)[0]                         # ordinary admission is blocked
    monkeypatch.setattr(RL, "_lms_resident_rows", lambda lms: BUSY)
    with pytest.raises(RL.Refused):
        ST.reconcile_hold(s, sid, authority="operator")
    assert s.get(W.JOB + sid)["state"] == "UNKNOWN" and RL.status(s, fixture=True)["physical_holds"] == [inv["lease_rid"]]
    monkeypatch.setattr(RL, "_lms_resident_rows", lambda lms: IDLE)
    with pytest.raises(RL.Refused, match="invocation-bound"):
        ST.reconcile_hold(s, sid, authority="operator")
    RL.settle(s, inv["lease_rid"], 50, 8, 101, "ok")  # original caller supplies its late positive response
    out = ST.reconcile_hold(s, sid, authority="operator")
    assert out["state"] == "FAILED" and out["result"] is None and out["usage"]["input_tokens"] is None
    assert out["invocations"][-1]["reconciled"]["kind"] == "lease_settled"
    assert RL.status(s, fixture=True)["physical_holds"] == [] and RL.eligible(s, 10, 10, 10, fixture=True)[0]


def test_dead_side_caller_lease_stays_held_until_reconciled(env, monkeypatch):
    s, wo, calls = env
    monkeypatch.setattr(ST, "_accounting", lambda s_: (s_, True))
    sid = ST.ask(s, wo, "Explain the risk", intent_id="hold2")["job_id"]
    op_key = sid + ":answer:1"
    l = RL.reserve(s, op_key, 100, 100, 100, fixture=True, hold_model="base")   # reserved by the gateway, request in flight ...
    dead_dispatch(s, sid, op_key)
    _edit(s.root, l["rid"], token="1")                                             # ... then the supervisor died
    with register(s):
        assert ST.drain(s, boundary="idle")["state"] == "UNKNOWN" and not calls
    assert s.get(W.JOB + sid)["usage"]["input_tokens"] is None
    assert RL.status(s, fixture=True)["physical_holds"] == [l["rid"]]
    with pytest.raises(RL.Refused, match="only its owner"):
        RL.settle(s, l["rid"], 1, 1, 1, "ok")
    monkeypatch.setattr(RL, "_lms_resident_rows", lambda lms: IDLE)
    with pytest.raises(RL.Refused, match="invocation-bound"):
        ST.reconcile_hold(s, sid, authority="operator")
    assert s.get(W.JOB + sid)["state"] == "UNKNOWN"
    assert RL.status(s, fixture=True)["physical_holds"] == [l["rid"]]
