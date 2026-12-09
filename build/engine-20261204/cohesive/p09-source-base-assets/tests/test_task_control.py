"""task_control facade: scoped fields, stale revision/turn refusal, once-only intents (incl. PREPARED replay), held
pause across reopen, truthful labels, provenance-only surface binding. No model calls."""
import pytest
from pathlib import Path

from hive import side_tasks as ST
from hive import task_control as TC
from hive import work_orders as W
from hive import operator_runtime as O
from hive.storage import Store


def test_reconcile_read_failure_cannot_erase_a_committed_intent(wo):
    root, jid = wo
    s = Store(root)
    req = {"kind": "pause", "task_id": jid, "expected_revision": 1}
    def committed_then_lost_ack():
        W.control(s, jid, "pause", intent_id="read-failed", control_id="read-failed", requirement_revision=1)
        raise OSError("lost acknowledgement")
    def unreadable():
        raise OSError("temporary read failure")
    try:
        with pytest.raises(OSError, match="read failure"):
            TC._once(s, "read-failed", req, committed_then_lost_ack, unreadable)
        assert s.get(ST.INTENT + "read-failed")["state"] == "PREPARED"
        result = TC._once(s, "read-failed", req, lambda: pytest.fail("repeated effect"),
                          lambda: TC._found_control(s, req, "read-failed"))
        assert result["replayed"] and len(W.inspect(s, jid)["controls"]) == 1
    finally:
        s.close()


def site(root):
    root.mkdir()
    (root / "index.html").write_text('<link rel="stylesheet" href="style.css">')
    (root / "style.css").write_text("body{}")
    return root


@pytest.fixture
def wo(tmp_path, monkeypatch):
    monkeypatch.setattr(ST, "_eligible", lambda *a: (True, None))
    monkeypatch.setattr(ST, "routes", lambda: [{"route_id": "resident:base", "kind": "resident_local", "model_id": "base", "capabilities": ["interpret", "read_only"],
                                               "category": "local_inference", "hosted": False, "qualified": True, "loads_model": False}])
    root = tmp_path / "state"
    j = W.submit(root, {"goal": "Audit a site", "input": str(site(tmp_path / "in")), "steps": [{"capability": "site.audit"}]})
    return root, j["job_id"]


def test_unknown_kind_and_out_of_scope_fields_refuse(wo):
    root, jid = wo
    with pytest.raises(ValueError, match="unknown"):
        TC.intent(root, {"kind": "delete", "task_id": jid})
    with pytest.raises(ValueError, match="not in scope"):
        TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 1, "text": "x"})
    with pytest.raises(ValueError, match="not in scope"):
        TC.intent(root, {"kind": "promote", "task_id": "sq-0", "destination_task_id": jid, "expected_revision": 1, "evidence": [], "turn": 1})
    with pytest.raises(ValueError, match="expected_revision"):
        TC.intent(root, {"kind": "steer", "task_id": jid, "text": "x"})


def test_status_projection_schema_and_labels(wo):
    root, jid = wo
    out = TC.intent(root, {"kind": "status", "task_id": jid})
    p = out["projection"]
    assert out["intent"]["model_calls"] == 0 and p["schema"] == "hive-task-projection-v1"
    assert p["revision"] == p["requirement_revision"] == 1 and p["event_cursor"] and p["kind"] == "work_order"
    assert p["controls"]["pause"]["support"] == "native" and "intercept" in p["interception"]
    assert p["usage"]["coverage"] == "complete" and p["current"]["invocation_id"] is None


def test_stale_revision_and_turn_refuse_unchanged(wo):
    root, jid = wo
    before = W.inspect(root, jid)
    with pytest.raises(ST.Stale):
        TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 1, "turn": 3, "intent_id": "i1"})
    with pytest.raises(ValueError):
        TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 2, "intent_id": "i2"})
    with pytest.raises(ST.Stale):
        TC.intent(root, {"kind": "steer", "task_id": jid, "expected_revision": 1, "invocation_id": "nope", "text": "x", "intent_id": "i3"})
    after = W.inspect(root, jid)
    assert after["controls"] == before["controls"] and after["requirement_revision"] == 1
    s = Store(root)
    try:
        assert s.get(ST.INTENT + "i1") is None and s.get(ST.INTENT + "i2") is None   # refused intents free their id
    finally:
        s.close()


def test_held_pause_survives_reopen_and_needs_matching_resume(wo):
    root, jid = wo
    TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "hp"})
    assert W.next_runnable(root) is None and TC.projection(root, jid)["held_pause"] == "hp"   # fresh Store = reopen
    with pytest.raises(ValueError):
        TC.intent(root, {"kind": "resume", "task_id": jid, "expected_revision": 1, "pause_intent_id": "other", "intent_id": "r0"})
    TC.intent(root, {"kind": "resume", "task_id": jid, "expected_revision": 1, "pause_intent_id": "hp", "intent_id": "r1"})
    assert W.next_runnable(root) == jid


def test_once_only_repeat_changed_payload_and_prepared_replay(wo):
    root, jid = wo
    a = TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "o1", "reason": "hold"})
    b = TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "o1", "reason": "hold"})
    assert b["result"]["duplicate"] and len(W.inspect(root, jid)["controls"]) == 1
    with pytest.raises(ValueError, match="different payload"):
        TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "o1", "reason": "changed"})
    # Crash after the effect but before the DONE receipt: replay reconciles to the exact committed control, no second effect.
    req = {"kind": "resume", "task_id": jid, "expected_revision": 1, "pause_intent_id": "o1", "intent_id": "o2"}
    W.control(root, jid, "resume", intent_id="o1", requirement_revision=1, control_id="o2")
    s = Store(root)
    try:
        with O._txn(s):
            s.set(ST.INTENT + "o2", {"payload_sha256": ST._sha({k: v for k, v in req.items() if k != "intent_id"}), "kind": "resume", "state": "PREPARED", "at": "t"})
    finally:
        s.close()
    out = TC.intent(root, req)
    assert out["result"]["replayed"] and out["result"]["control"]["intent_id"] == "o2"
    assert [c["intent_id"] for c in W.inspect(root, jid)["controls"]] == ["o1", "o2"]


def test_ask_side_cancel_checks_address_and_unsupported_labels(wo):
    root, jid = wo
    out = TC.intent(root, {"kind": "ask", "task_id": jid, "text": "Explain the risk", "context": "operator note", "intent_id": "k1"})
    sid = out["result"]["side_id"]
    assert out["result"]["state"] == "QUEUED" and TC.pending(root)[0]["task_id"] == sid
    with pytest.raises(ST.Unsupported):
        TC.intent(root, {"kind": "pause", "task_id": sid, "expected_revision": 1, "intent_id": "k2"})
    with pytest.raises(ST.Stale):
        TC.intent(root, {"kind": "cancel", "task_id": sid, "expected_revision": 2, "intent_id": "k3"})
    with pytest.raises(ST.Stale):
        TC.intent(root, {"kind": "cancel", "task_id": sid, "expected_revision": 1, "invocation_id": "nope", "intent_id": "k4"})
    done = TC.intent(root, {"kind": "cancel", "task_id": sid, "expected_revision": 1, "intent_id": "k5"})
    assert done["result"]["job"]["state"] == "CANCELLED" and done["intent"]["label"]["support"] == "emulated"
    assert W.inspect(root, jid)["state"] == "QUEUED"                                # parent untouched


def test_bind_surface_is_provenance_only(wo):
    root, jid = wo
    e = TC.bind_surface(root, jid, {"thread_id": "t1", "run_id": "r1"})
    assert e["authority"].startswith("provenance only") and TC.bind_surface(root, jid, {"thread_id": "t1", "run_id": "r1"})["duplicate"]
    p = TC.projection(root, jid)
    assert p["surface_bindings"][0]["proof_sha256"] == e["proof_sha256"] and p["requirement_revision"] == 1


def test_submission_lost_ack_does_not_rebind_changed_input(wo):
    root, jid = wo
    s = Store(root)
    try:
        c = s.read_artifact(s.get(W.JOB + jid)["definition_ref"])["order"]
        c["goal"] = "Separate follow-up acceptance"
        req = {"kind": "new_task", "contract": c, "intent_id": "new-once"}
        first = TC.intent(s, req)["result"]["task_id"]
        count = len(s.get(W.INDEX))
        done = s.get(ST.INTENT + "new-once")
        s.set(ST.INTENT + "new-once", {**done, "state": "PREPARED"})
        (Path(c["input"]) / "index.html").write_text("changed after submission", encoding="utf-8")
        replay = TC.intent(s, req)
        assert replay["result"]["task_id"] == first and len(s.get(W.INDEX)) == count
    finally:
        s.close()


def _two(root):
    return Store(root), Store(root)


def test_expected_revision_must_be_positive_int_everywhere(wo):
    root, jid = wo
    for kind in ("status", "ask", "enqueue", "pause"):
        for bad in (0, -1, True, 1.0, "1"):
            with pytest.raises(ValueError, match="expected_revision"):
                TC.validate({"kind": kind, "task_id": jid, "expected_revision": bad})
    assert TC.validate({"kind": "ask", "task_id": jid, "expected_revision": 1})[0] == "ask"
    with pytest.raises(ValueError, match="expected_revision"):
        TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 0, "intent_id": "z0"})
    assert W.inspect(root, jid)["controls"] == []


def test_concurrent_retry_loser_keeps_committed_claim_and_effect_runs_once(wo):
    root, jid = wo
    req = {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "cc1", "reason": "hold"}
    payload = {k: v for k, v in req.items() if k != "intent_id"}
    a, b = _two(root)
    try:
        seen = {}

        def eff_a():   # original claimant: a retry (b) replays, reconciles to nothing and commits the effect first
            seen["b"] = TC._once(b, "cc1", payload, lambda: TC._control(b, req, "cc1", {}), lambda: TC._found_control(b, req, "cc1"))
            return TC._control(a, req, "cc1", {})   # now loses the control race: "already committed"

        out = TC._once(a, "cc1", payload, eff_a, lambda: TC._found_control(a, req, "cc1"))
        assert out["intent_id"] == "cc1" and out["duplicate"] and seen["b"]["intent_id"] == "cc1"
        rec = a.get(ST.INTENT + "cc1")
        assert rec["state"] == "DONE" and rec["result"]["intent_id"] == "cc1"   # claim never erased
        assert [c["intent_id"] for c in W.inspect(root, jid)["controls"]] == ["cc1"]
        again = TC.intent(root, req)
        assert again["result"]["duplicate"] and len(W.inspect(root, jid)["controls"]) == 1
        with pytest.raises(ValueError, match="different payload"):
            TC.intent(root, dict(req, reason="changed"))
    finally:
        a.close(); b.close()


def test_concurrent_retry_crash_after_effect_is_reconciled_by_original_claimant(wo):
    root, jid = wo
    req = {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "cc2"}
    payload = {k: v for k, v in req.items() if k != "intent_id"}
    a, b = _two(root)
    try:
        def eff_a():
            def dies(): TC._control(b, req, "cc2", {}); raise KeyboardInterrupt()   # retry commits, then dies before DONE
            with pytest.raises(KeyboardInterrupt):
                TC._once(b, "cc2", payload, dies, lambda: None)
            assert a.get(ST.INTENT + "cc2")["state"] == "PREPARED"
            return TC._control(a, req, "cc2", {})
        out = TC._once(a, "cc2", payload, eff_a, lambda: TC._found_control(a, req, "cc2"))
        assert out["replayed"] and a.get(ST.INTENT + "cc2")["state"] == "DONE"
        assert len(W.inspect(root, jid)["controls"]) == 1
    finally:
        a.close(); b.close()


def test_conflict_without_commit_never_erases_claim_and_retry_recovers(wo):
    root, jid = wo
    req = {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "cc3"}
    payload = {k: v for k, v in req.items() if k != "intent_id"}
    a, b = _two(root)
    try:
        def eff_a():
            with pytest.raises(RuntimeError):   # a contending retry fails too; nothing committed anywhere
                TC._once(b, "cc3", payload, lambda: (_ for _ in ()).throw(RuntimeError("boom")), lambda: None)
            raise ST.Stale("conflict")
        with pytest.raises(ST.Stale):
            TC._once(a, "cc3", payload, eff_a, lambda: TC._found_control(a, req, "cc3"))
        held = a.get(ST.INTENT + "cc3")
        assert held["state"] == "PREPARED" and held["replays"] == 1 and W.inspect(root, jid)["controls"] == []
        with pytest.raises(ValueError, match="different payload"):
            TC.intent(root, dict(req, reason="changed"))
        out = TC.intent(root, req)   # recoverable: the retry performs the effect exactly once
        assert out["result"]["intent_id"] == "cc3" and len(W.inspect(root, jid)["controls"]) == 1
        assert TC.intent(root, req)["result"]["duplicate"]
    finally:
        a.close(); b.close()


def test_uncontended_refusal_still_frees_the_id(wo):
    root, jid = wo
    with pytest.raises(ST.Stale):
        TC.intent(root, {"kind": "pause", "task_id": jid, "expected_revision": 1, "turn": 9, "intent_id": "cc4"})
    s = Store(root)
    try:
        assert s.get(ST.INTENT + "cc4") is None
    finally:
        s.close()


def test_two_threads_same_intent_apply_once(wo):
    import threading
    root, jid = wo
    req = {"kind": "pause", "task_id": jid, "expected_revision": 1, "intent_id": "cc5"}
    gate, out, err = threading.Barrier(2), [], []

    def run():
        try:
            gate.wait(10)
            out.append(TC.intent(root, dict(req))["result"])
        except BaseException as e:   # noqa: BLE001 - surfaced by the assertion below
            err.append(e)
    ts = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in ts]; [t.join(60) for t in ts]
    assert not err and len(out) == 2 and all(r["intent_id"] == "cc5" for r in out)
    assert [c["intent_id"] for c in W.inspect(root, jid)["controls"]] == ["cc5"]
    s = Store(root)
    try:
        assert s.get(ST.INTENT + "cc5")["state"] == "DONE"
    finally:
        s.close()
