"""Registered supervisor boundaries for the operational learning loop.

These are isolated Store fixtures; the source body is substituted, not natural
task evidence. Queueing, hypothesis transitions and supervisor control are real.
"""
import hashlib

import pytest

from hive import operational_learning as OL
from hive import resource_leases as RL
from hive import source_workflow as SW
from hive import supervisor as SV
from hive.storage import Store


@pytest.fixture
def case(tmp_path, monkeypatch):
    root = tmp_path / "store"
    contract = {"schema": SW.SCHEMA, "objective": "observe preparation defect",
                "source_group": "fixture", "repository": {"path": str(tmp_path / "repo"), "revision": "abc1234"},
                "allowed_files": ["src/a.py"], "regions": [{"discover": True, "max_windows": 1, "max_lines": 10}],
                "checks": [{"name": "unit", "argv": ["python", "-V"], "timeout_s": 30}]}
    jid = SW.submit(root, contract)["job_id"]
    s = Store(root)
    SW._mut(s, jid, lambda j: j.update(state="FAILED", outcome="FAILED",
            blocker={"kind": "failed", "reason": "FileNotFoundError: path too long", "items": []},
            steps={"prepare": {"state": "FAILED", "error": "FileNotFoundError: path too long"}}))
    s.close()
    checker = tmp_path / "independent.py"
    checker.write_text("def check(value): return value\n")
    h = OL.register(root, family="path", defect="preparation fails", evidence={"job_id": jid, "expect": {"state": "FAILED", "attempts": 0}},
            contract={**contract, "objective": "repair preparation defect"},
            acceptance={"evaluator_identity": "independent", "evaluator_path": str(checker),
                        "evaluator_sha256": hashlib.sha256(checker.read_bytes()).hexdigest(),
                        "requirement": {"id": "path", "revision": "1"}},
            expected_effect={"statement": "preparation works", "measure": "whole result"}, author="author")["hid"]
    monkeypatch.setattr(RL, "ensure_amendment", lambda s: None)
    sv = SV.Supervisor(root)
    SV.control_flags(sv.s, maintenance_hold=True)
    monkeypatch.setattr(sv, "maintenance_due", lambda: pytest.fail("ordinary maintenance reached under hold"))
    yield root, sv, h
    sv.close()


def test_real_submit_dispatch_watch_then_quiescent(case, monkeypatch):
    root, sv, hid = case
    assert sv.step() == "maintenance"
    state = sv.s.get(OL.STATE + hid)
    assert state["state"] == "SUBMITTED"
    jid = state["job_id"]
    assert sv.s.get(SW.JOB + jid)["background"] is True
    assert sv.s.get("supervisor/operational-last")["owner"] == sv.owner
    assert not sv.s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (OL.OBS + "%",)).fetchall()
    def body(store, job_id):
        assert job_id == jid
        SW._mut(store, job_id, lambda j: j.update(state="FAILED", outcome="FAILED",
                blocker={"kind": "failed", "reason": "RuntimeError: retained candidate failure", "items": []}))
    monkeypatch.setattr(SW, "run_job", body)
    assert sv.step() == "ran"
    assert sv.step() == "maintenance"
    assert sv.s.get(OL.STATE + hid)["state"] == "CANDIDATE_FAILED"
    before = sv.s.get("supervisor/operational-last")
    assert sv.step() == "idle"
    assert sv.step() == "idle"
    assert sv.s.get("supervisor/operational-last") == before


def test_paused_and_foreground_work_precede_learning(case, monkeypatch):
    root, sv, hid = case
    SV.control_flags(sv.s, pause=True)
    assert sv.step() == "paused"
    assert sv.s.get(OL.STATE + hid)["state"] == "REGISTERED"
    SV.control_flags(sv.s, pause=False)
    monkeypatch.setattr(sv, "run_source_job", lambda: True)
    assert sv.step() == "ran"
    assert sv.s.get(OL.STATE + hid)["state"] == "REGISTERED"


def test_actionable_is_safe_in_caller_transaction(case):
    root, sv, hid = case
    sv.s.db.execute("BEGIN IMMEDIATE")
    try:
        assert OL.actionable(sv.s) == [hid]
        assert sv.s.db.in_transaction
    finally:
        sv.s.db.rollback()


def test_fault_does_not_kill_supervisor_or_repeat_error_record(case, monkeypatch):
    root, sv, hid = case
    def broken(*a, **k):
        raise ValueError("malformed unit")
    monkeypatch.setattr(OL, "tick", broken)
    assert sv.step() == "idle"
    key, = sv.s.db.execute("SELECT key FROM kv WHERE key LIKE 'supervisor/operational-errors/%'").fetchone()
    saved = sv.s.get(key)
    assert sv.step() == "idle"
    assert sv.s.get(key) == saved
    assert len(sv.s.db.execute("SELECT key FROM kv WHERE key LIKE 'supervisor/operational-errors/%'").fetchall()) == 1


def test_yield_does_not_spin_and_hold_can_be_cleared(case, monkeypatch):
    root, sv, hid = case
    monkeypatch.setattr(OL, "tick", lambda *a, **k: {"did_work": False, "yielded": True})
    assert sv.step() == "idle"
    SV.control_flags(sv.s, maintenance_hold=False)
    monkeypatch.setattr(sv, "maintenance_due", lambda: True)
    called = []
    monkeypatch.setattr(sv, "maintenance", lambda: called.append("ordinary"))
    assert sv.step() == "maintenance"
    assert called == ["ordinary"]


def test_fast_path_does_not_evaluate_another_hypothesis(case, monkeypatch):
    root, sv, hid = case
    other = "ol-0000000000000000"
    sv.s.set(OL.IDX, [other, hid])
    sv.s.set(OL.STATE + other, {"state": "AWAITING_EVALUATION", "comparison": "comparison", "history": []})
    monkeypatch.setattr(OL, "_eval_key", lambda *a: "new-outcomes")
    monkeypatch.setattr(OL, "_do_evaluate", lambda *a: pytest.fail("fast path evaluated another hypothesis"))
    assert sv.step() == "maintenance"
    assert sv.s.get(OL.STATE + hid)["state"] == "SUBMITTED"
    assert sv.s.get(OL.STATE + other)["state"] == "AWAITING_EVALUATION"


def test_error_logging_failure_does_not_end_the_supervisor(case, monkeypatch):
    root, sv, hid = case
    monkeypatch.setattr(OL, "tick", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad unit")))
    monkeypatch.setattr(sv, "_inst_set", lambda *a, **k: (_ for _ in ()).throw(SV.Stale("owner changed")))
    assert sv.step() == "idle"
