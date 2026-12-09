"""Side questions on the existing work-order record: snapshot, deterministic route, drain only under the registered
supervisor, child-only cancel with late result, promotion once. The model gateway, admission precheck and disk
admission are seams here (no LM Studio, no canonical accounting)."""
import os
from pathlib import Path

import pytest

from hive import side_tasks as ST
from hive import work_orders as W
from hive import disk_admission as DA
from hive import operator_runtime as O
from hive.storage import Store


def site(root):
    root.mkdir()
    (root / "index.html").write_text('<link rel="stylesheet" href="style.css">')
    (root / "style.css").write_text("body{}")
    return root


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "state"
    j = W.submit(root, {"goal": "Audit a site", "input": str(site(tmp_path / "in")), "steps": [{"capability": "site.audit"}]})
    s = Store(root)
    calls = []
    monkeypatch.setattr(ST, "_eligible", lambda s_, i, o, t: (True, None))
    monkeypatch.setattr(ST, "routes", lambda: [
        {"route_id": "resident:base", "kind": "resident_local", "model_id": "base", "capabilities": ["interpret", "read_only"], "category": "local_inference", "hosted": False, "qualified": True, "loads_model": False},
        {"route_id": "backend:hosted", "kind": "hosted", "model_id": "h", "capabilities": ["interpret", "read_only"], "category": "local_inference", "hosted": True, "qualified": False, "loads_model": True},
        {"route_id": "harness:coding", "kind": "coding_harness", "model_id": None, "capabilities": ["edit"], "category": "coding_harness", "hosted": False, "qualified": False, "loads_model": False}])
    monkeypatch.setattr(DA, "reserve", lambda s_, key, demands, **k: {"rid": "dk-test-" + key})
    monkeypatch.setattr(DA, "release", lambda s_, rid, outcome="ok", **k: None)

    def fake(s_, out_dir, pkt, model_id, op_key):
        calls.append({"op_key": op_key, "messages": pkt["messages"], "model_id": model_id})
        return {"content": "SIDETEXT answer", "usage": {"prompt_tokens": 10, "completion_tokens": 3}, "status": "ok", "finish": "stop", "lease": "rl-1",
                "active_s": 0.1, "outcome": "ok", "requested_model": model_id, "response_model": model_id, "provider_request_id": "p1", "timing": {}}
    monkeypatch.setattr(ST, "_call", fake)
    monkeypatch.setattr(ST, "ADVISOR", None)
    monkeypatch.delenv("HIVE_LAYA_ROUTE_URL", raising=False)
    yield s, j["job_id"], calls
    s.close()


def register(s, owner="sup-test"):
    with O._txn(s):
        s.set("supervisor/instance", {"owner": owner, "pid": os.getpid(), "token": None, "heartbeat_at": 0})
    return ST.supervising(owner)


def test_route_persisted_before_generation_and_laya_fallback(env):
    s, wo, calls = env
    c = ST.ask(s, wo, "Why might the audit find problems?", intent_id="a1")
    assert c["state"] == "QUEUED" and not calls                                   # routed, nothing generated yet
    r = c["route"]
    assert r["route_id"] == "resident:base" and r["selected_by"] == "fallback:qualified_resident_base"
    assert r["advisor"]["status"] == "unavailable" and {x["route_id"] for x in r["refused"]} == {"backend:hosted", "harness:coding"}
    assert c["parent"]["requirement_revision"] == 1 and c["parent"]["event_cursor"] == s.get(W.JOB + wo)["event_cursor"]
    pkt = s.read_artifact(c["packet_ref"])
    assert "Why might the audit" in pkt["messages"][1]["content"] and "SIDE CONTEXT" in pkt["messages"][1]["content"]


def test_advisor_ranks_only_eligible_routes(env, monkeypatch):
    s, wo, _ = env
    monkeypatch.setattr(ST, "ADVISOR", lambda eligible, meta: ["backend:hosted", "resident:base"])
    r = ST.ask(s, wo, "Should we worry?", intent_id="a2")["route"]
    assert r["selected_by"] == "advisor" and r["advisor"]["ignored"] == ["backend:hosted"]


def test_status_question_is_deterministic(env):
    s, wo, calls = env
    c = ST.ask(s, wo, "What is the status and which step?", intent_id="d1")
    assert c["state"] == "ANSWERED" and c["route"]["inference"] is False and c["usage"]["model_calls"] == 0 and not calls
    assert s.read_artifact(c["result"]["answer_ref"])["facts"]["state"]["state"] == "QUEUED"


def test_drain_only_inside_registered_supervisor_and_no_parent_contamination(env):
    s, wo, calls = env
    ST.ask(s, wo, "Explain the risk here", intent_id="r1")
    assert ST.drain(s, boundary="idle") is None and not calls                    # not the registered supervisor
    with register(s):
        out = ST.drain(s, boundary="work_step")
        assert out["ran"] and out["state"] == "ANSWERED" and len(calls) == 1
        assert ST.drain(s, boundary="work_step", budget_s=1) is None             # nothing pending / budget too small
    inv = out["invocations"][0]
    assert inv["state"] == "COMPLETED" and inv["response_model"] == "base" and inv["usage"]["input_tokens"] == 10
    parent = s.get(W.JOB + wo)
    assert "SIDETEXT" not in str(ST.dispatch_inputs(s, parent)) and "SIDETEXT" not in str(parent)


def test_global_hold_and_recursion_block_drain(env):
    s, wo, calls = env
    ST.ask(s, wo, "Explain this", intent_id="h1")
    with register(s):
        (s.root / "STOP").write_text("x")
        assert ST.drain(s, boundary="idle") is None
        (s.root / "STOP").unlink()
        tok = ST._DRAINING.set(True)
        try:
            assert ST.drain(s, boundary="body_wait") is None
        finally:
            ST._DRAINING.reset(tok)
    assert not calls


def test_child_cancel_in_flight_keeps_late_result_as_evidence_and_parent_intact(env, monkeypatch):
    s, wo, calls = env
    sid = ST.ask(s, wo, "Explain the risk", intent_id="c1")["job_id"]
    before = s.get(W.JOB + wo)

    def cancelling(s_, out_dir, pkt, model_id, op_key):
        other = Store(s_.root)
        try:
            ST.cancel(other, sid, intent_id="cx")
            assert other.get(W.JOB + sid)["state"] == "CANCEL_REQUESTED"
        finally:
            other.close()
        return {"content": "late", "usage": {}, "status": "ok", "finish": "stop", "lease": "rl-2", "active_s": 0.1, "outcome": "ok", "requested_model": model_id, "response_model": model_id}
    monkeypatch.setattr(ST, "_call", cancelling)
    with register(s):
        ST.drain(s, boundary="idle")
    c = s.get(W.JOB + sid)
    assert c["state"] == "CANCELLED" and c["result"] is None and c["invocations"][-1]["late"] is True
    assert c["cancel"]["mode"] == "boundary_emulated" and c["cancel"]["remote_abort"] == "unsupported"
    assert s.read_artifact(c["invocations"][-1]["late_result_ref"])["answer"] == "late"
    assert s.get(W.JOB + wo) == before


def test_queued_cancel_and_unknown_hold(env, monkeypatch):
    s, wo, _ = env
    q = ST.ask(s, wo, "Explain one", intent_id="q1")["job_id"]
    assert ST.cancel(s, q, intent_id="qx")["cancel"]["mode"] == "before_dispatch"
    u = ST.ask(s, wo, "Explain two", intent_id="u1")["job_id"]
    monkeypatch.setattr(ST, "_call", lambda *a: (_ for _ in ()).throw(RuntimeError("socket closed after send")))
    with register(s):
        ST.drain(s, boundary="idle")
        assert s.get(W.JOB + u)["state"] == "UNKNOWN"
        assert ST.drain(s, boundary="idle") is None                              # never re-dispatched
    assert {p["task_id"] for p in ST.pending(s)} == {u}


def test_resource_wait_is_explicit(env, monkeypatch):
    s, wo, calls = env
    sid = ST.ask(s, wo, "Explain", intent_id="w1")["job_id"]
    monkeypatch.setattr(ST, "_eligible", lambda *a: (False, "another lease is live (parent): local workload slots occupied"))
    with register(s):
        assert ST.drain(s, boundary="idle") is None
    c = s.get(W.JOB + sid)
    assert c["state"] == "WAITING_RESOURCE" and "slots occupied" in c["blocker"]["reason"] and not calls


def test_evidence_scope_refuses_unowned_and_changed(env):
    s, wo, _ = env
    foreign = s.put_artifact({"private": "evaluator"})
    with pytest.raises(ValueError, match="cannot inject"):
        ST.ask(s, wo, "Explain", evidence=[{"ref": foreign, "sha256": foreign[10:74]}], intent_id="e1")
    ref = s.get(W.JOB + wo)["binding_ref"] or W.inspect(s, wo)["definition_ref"]
    if s.get(W.JOB + wo)["binding_ref"] is None:   # definition refs are never selectable
        with pytest.raises(ValueError):
            ST.ask(s, wo, "Explain", evidence=[{"ref": ref, "sha256": ref[10:74]}], intent_id="e2")


def test_control_text_cannot_grant_access_to_an_unrelated_artifact(env):
    s, wo, _ = env
    foreign = s.put_artifact({"private_input": "not selected evidence"})
    W.control(s, wo, "pause", intent_id="scope-hold", reason="A pasted reference " + foreign)
    assert foreign not in ST.owned_refs(s.get(W.JOB + wo))
    with pytest.raises(ValueError):
        ST.ask(s, wo, "Explain", evidence=[{"ref": foreign, "sha256": foreign[10:74]}], intent_id="unrelated")


def test_promotion_once_dedup_and_stale(env):
    s, wo, _ = env
    with register(s):
        ST.ask(s, wo, "Explain the evidence", intent_id="p1")
        c = ST.drain(s, boundary="idle")
    res = {"ref": c["result"]["answer_ref"], "sha256": c["result"]["answer_sha256"]}
    with pytest.raises(ST.Stale):
        ST.promote(s, side_id=c["job_id"], task_id=wo, expected_revision=9, result=res, intent_id="px")
    out = ST.promote(s, side_id=c["job_id"], task_id=wo, expected_revision=1, result=res, intent_id="pa")
    assert out["requirement_revision"] == 1                                       # attach_evidence leaves the revision alone
    again = ST.promote(s, side_id=c["job_id"], task_id=wo, expected_revision=1, result=res, intent_id="pa")
    assert again["duplicate"] and again["promotion_ref"] == out["promotion_ref"]
    with pytest.raises(ValueError, match="different payload"):
        ST.promote(s, side_id=c["job_id"], task_id=wo, expected_revision=1, result=res, intent_id="pa", note="changed")
    with pytest.raises(ValueError, match="merges once"):
        ST.promote(s, side_id=c["job_id"], task_id=wo, expected_revision=1, result=res, intent_id="pb", mode="steer")
    parent = s.get(W.JOB + wo)
    assert [e["ref"] for e in parent["attached_evidence"]] == [res["ref"]]
    assert ST.dispatch_inputs(s, parent)["attached_evidence"][0]["ref"] == res["ref"]
    types = [e["event_type"] for e in s.events_after(wo)] + [e["event_type"] for e in s.events_after(c["job_id"])]
    assert types.count("task.promoted.attach_evidence") == 1 and types.count("side.promoted") == 1


def test_steer_reaches_dispatch_and_moved_parent_needs_reconcile(env):
    s, wo, _ = env
    with register(s):
        ST.ask(s, wo, "Explain the gap", intent_id="s1")
        c = ST.drain(s, boundary="idle")
    out = ST.steer(s, wo, "Keep qualification limits explicit", expected_revision=1, intent_id="st1")
    assert out["requirement_revision"] == 2
    parent = s.get(W.JOB + wo)
    note_ref = parent["amendments"][-1]["note_ref"]                               # the immutable amendment artifact the packet names
    assert ST.dispatch_inputs(s, parent)["amendments"] == [{"revision": 2, "note_ref": note_ref, "note": "Keep qualification limits explicit"}]
    assert s.read_artifact(note_ref) == {"note": "Keep qualification limits explicit", "by": "operator"}
    with pytest.raises(ST.Stale):
        ST.steer(s, wo, "late", expected_revision=1, intent_id="st2")
    res = {"ref": c["result"]["answer_ref"], "sha256": c["result"]["answer_sha256"]}
    with pytest.raises(ST.Stale, match="reconcile"):
        ST.promote(s, side_id=c["job_id"], task_id=wo, expected_revision=2, result=res, intent_id="pr1")
    out = ST.promote(s, side_id=c["job_id"], task_id=wo, expected_revision=2, result=res, intent_id="pr2", mode="steer",
                     reconcile={"against_revision": 2, "note": "steer r2 is compatible with this finding"})
    assert out["requirement_revision"] == 3


def test_work_order_paths_ignore_side_children(env):
    s, wo, _ = env
    sid = ST.ask(s, wo, "Explain", intent_id="x1")["job_id"]
    assert W.next_runnable(s) == wo
    with pytest.raises(ValueError):
        W.run_job(s, sid)
    assert "sq-" not in str(W.metrics(s))


def dead_dispatch(s, sid, op_key):
    """The committed outbox of a supervisor that dispatched and then died (dead pid start token, stale heartbeat)."""
    def f(r):
        r["generation"] = 1
        r["lease"] = {"owner": "side-dead", "pid": os.getpid(), "token": "1", "at": 0, "generation": 1}
        r["state"] = "RUNNING"
        r["invocations"].append({"invocation_id": "inv-dead", "operation_id": r["operation_id"], "op_key": op_key, "state": "DISPATCHED", "boundary": "idle",
                                 "route_id": r["route"]["route_id"], "model_id": r["route"]["model_id"], "route_ref": r["route"]["route_ref"],
                                 "packet_ref": r["packet_ref"], "dispatched_unix": 0, "generation": 1})
    ST._commit(s, W.JOB + sid, "side.dispatched", f)


def test_repeated_cancel_while_in_flight_keeps_lease_and_late_completion(env, monkeypatch):
    s, wo, _ = env
    sid = ST.ask(s, wo, "Explain the risk", intent_id="rc1")["job_id"]
    seen = {}

    def cancelling_twice(s_, out_dir, pkt, model_id, op_key):
        other = Store(s_.root)
        try:
            ST.cancel(other, sid, intent_id="cx1")
            held = other.get(W.JOB + sid)["lease"]
            ST.cancel(other, sid, intent_id="cx2")                                # a second, distinct cancel while the request is held
            r = other.get(W.JOB + sid)
            seen.update(state=r["state"], lease=r["lease"], held=held, cancel=r["cancel"], controls=[c["status"] for c in r["controls"]])
        finally:
            other.close()
        return {"content": "late", "usage": {"prompt_tokens": 7, "completion_tokens": 2}, "status": "ok", "finish": "stop", "lease": "rl-3", "active_s": 0.1,
                "outcome": "ok", "requested_model": model_id, "response_model": model_id}
    monkeypatch.setattr(ST, "_call", cancelling_twice)
    with register(s):
        ST.drain(s, boundary="idle")
    assert seen["state"] == "CANCEL_REQUESTED" and seen["held"] is not None and seen["lease"] == seen["held"]
    assert seen["cancel"]["intent_id"] == "cx1" and [x["intent_id"] for x in seen["cancel"]["repeated"]] == ["cx2"]
    assert seen["controls"] == ["CANCEL_REQUESTED", "CANCEL_REQUESTED"]
    c = s.get(W.JOB + sid)
    inv = c["invocations"][-1]
    assert c["state"] == "CANCELLED" and c["result"] is None and inv["late"] is True              # the legitimate completion was not fenced
    assert inv["lease_rid"] == "rl-3" and c["usage"]["model_calls"] == 1 and c["usage"]["input_tokens"] == 7
    assert s.read_artifact(inv["late_result_ref"])["answer"] == "late"


def test_dead_owner_recovery_marks_usage_unknown_and_keeps_resource_identity(env, monkeypatch):
    s, wo, calls = env
    sid = ST.ask(s, wo, "Explain the risk", intent_id="dead1")["job_id"]
    dead_dispatch(s, sid, sid + ":answer:1")
    with register(s):
        assert ST.drain(s, boundary="idle")["state"] == "UNKNOWN"
        assert ST.drain(s, boundary="idle") is None and not calls                 # never re-dispatched
    c = s.get(W.JOB + sid)
    inv = c["invocations"][-1]
    assert {k: c["usage"][k] for k in ("model_calls", "input_tokens", "output_tokens", "cached_tokens")} == dict.fromkeys(("model_calls", "input_tokens", "output_tokens", "cached_tokens"))
    assert inv["state"] == "UNKNOWN" and inv["op_key"] == sid + ":answer:1" and inv["usage"]["coverage"] == "unknown"
    assert c["blocker"]["op_key"] == inv["op_key"] and c["blocker"]["dead_owner"]["owner"] == "side-dead" and c["blocker"]["resource_hold"] == ST.HOLD_LABEL
    assert ST.cancel(s, sid, intent_id="dx")["state"] == "UNKNOWN"              # cancel on a held child is recorded; nothing is released
    # No lease exists for the op_key in the gateway's accounting store: the gateway reserves before any request, so nothing was sent.
    monkeypatch.setattr(ST, "_accounting", lambda s_: (s_, True))
    out = ST.reconcile_hold(s, sid, authority="operator")
    assert out["state"] == "CANCELLED" and out["result"] is None and out["usage"]["input_tokens"] is None
    assert out["invocations"][-1]["reconciled"]["kind"] == "no_reservation"
