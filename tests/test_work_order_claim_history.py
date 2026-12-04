"""Durable claim telemetry belongs only to the transaction that wins ownership."""
from datetime import datetime, timezone
import os

import pytest

from hive import work_orders as W
from hive.storage import Store, _start_token


def submit(tmp_path, steps=1):
    source = tmp_path / "source"
    source.mkdir()
    (source / "index.html").write_text("<html>public fixture</html>", encoding="utf-8")
    return W.submit(tmp_path / "state", {"goal": "audit public fixture", "input": str(source),
                    "steps": [{"capability": "site.audit"}] + ([{"capability": "site.preview"}] if steps == 2 else [])})


def claims(job):
    return [row for row in job["history"] if row["state"] == "RUNNING"]


def test_claim_committed_before_tool_and_retained_after_terminal_lease_clear(tmp_path, monkeypatch):
    job = submit(tmp_path)
    root = tmp_path / "state"
    original = W._pins
    observed = []
    def before_tool(registry):
        # A separate connection observes the canonical committed claim before
        # the first tool can run, then the real deterministic tool path runs.
        stored = W.inspect(root, job["job_id"])
        assert stored["state"] == "RUNNING" and len(claims(stored)) == 1
        assert claims(stored)[0]["lease"] == stored["lease"]
        observed.append(claims(stored)[0])
        return original(registry)
    monkeypatch.setattr(W, "_pins", before_tool)
    terminal = W.run_job(root, job["job_id"])
    assert terminal["state"] == "VERIFIED" and terminal["lease"] is None
    stored = W.inspect(root, job["job_id"])
    row = claims(stored)[0]
    assert observed and claims(stored) == [row] and all(value == row for value in observed)
    assert row["reason"] == "execution claimed from QUEUED"
    assert datetime.fromisoformat(row["at"]).utcoffset() == timezone.utc.utcoffset(None)
    assert row["lease"]["pid"] == os.getpid() and row["lease"]["token"] == _start_token(os.getpid())
    assert row["lease"]["owner"] and isinstance(row["lease"]["at"], float)
    assert W.run_job(root, job["job_id"])["history"] == stored["history"]


def test_resume_records_each_winning_claim_and_keeps_first_timestamp(tmp_path):
    job = submit(tmp_path, steps=2)
    root = tmp_path / "state"
    paused = W.run_job(root, job["job_id"], max_steps=1)
    first = claims(paused)[0]
    assert paused["state"] == "PAUSED" and len(claims(paused)) == 1
    completed = W.run_job(root, job["job_id"])
    rows = claims(W.inspect(root, job["job_id"]))
    assert completed["state"] == "VERIFIED" and len(rows) == 2 and rows[0] == first
    assert rows[1]["reason"] == "execution claimed from PAUSED"
    assert rows[1]["lease"]["owner"] != first["lease"]["owner"]


def test_live_and_paused_noops_do_not_claim_and_dead_owner_recovery_does(tmp_path, monkeypatch):
    job = submit(tmp_path)
    root = tmp_path / "state"
    (root / "STOP").touch()
    assert W.run_job(root, job["job_id"])["history"] == []
    (root / "STOP").unlink()
    with monkeypatch.context() as patch:
        patch.setattr(W, "_pins", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("after claim")))
        with pytest.raises(KeyboardInterrupt):
            W.run_job(root, job["job_id"])
    running = W.inspect(root, job["job_id"])
    assert running["state"] == "RUNNING" and len(claims(running)) == 1
    assert W.run_job(root, job["job_id"])["history"] == running["history"]
    store = Store(root)
    try:
        record = store.get(W.JOB + job["job_id"])
        record["lease"]["token"] = "different-owner-start-token"
        store.set(W.JOB + job["job_id"], record)
    finally: store.close()
    completed = W.run_job(root, job["job_id"])
    rows = claims(completed)
    assert completed["state"] == "VERIFIED" and len(rows) == 2
    assert rows[0] == claims(running)[0] and rows[1]["reason"] == "execution claimed from RUNNING"


@pytest.mark.parametrize("winner_finishes", [False, True])
def test_losing_claim_race_cannot_append_another_running_event(tmp_path, monkeypatch, winner_finishes):
    job = submit(tmp_path)
    root = tmp_path / "state"
    original = W._mut
    raced = False
    winner = None
    def race(store, jid, owner, fn):
        nonlocal raced, winner
        if owner is None and not raced:
            raced = True
            if winner_finishes:
                winner = W.run_job(root, jid)
            else:
                with monkeypatch.context() as patch:
                    patch.setattr(W, "_pins", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("winner holds lease")))
                    with pytest.raises(KeyboardInterrupt): W.run_job(root, jid)
                winner = W.inspect(root, jid)
        return original(store, jid, owner, fn)
    monkeypatch.setattr(W, "_mut", race)
    loser = W.run_job(root, job["job_id"])
    assert len(claims(loser)) == 1 and loser["history"] == winner["history"]
    assert loser["state"] == ("VERIFIED" if winner_finishes else "RUNNING")


def test_failed_claim_commit_cannot_leave_history_without_ownership(tmp_path, monkeypatch):
    job = submit(tmp_path)
    root = tmp_path / "state"
    original = Store.set
    def fail(store, key, value):
        if key == W.JOB + job["job_id"] and value["state"] == "RUNNING":
            raise OSError("injected claim commit failure")
        return original(store, key, value)
    monkeypatch.setattr(Store, "set", fail)
    with pytest.raises(OSError, match="claim commit failure"):
        W.run_job(root, job["job_id"])
    persisted = W.inspect(root, job["job_id"])
    assert persisted["state"] == "QUEUED" and persisted["lease"] is None and persisted["history"] == []
