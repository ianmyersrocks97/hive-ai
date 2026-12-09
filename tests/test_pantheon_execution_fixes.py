"""Shared-boundary regressions. Disposable Stores, deterministic tools, no models/network."""
import os
from pathlib import Path
import sqlite3
import subprocess
import threading

import pytest

from hive import pantheon_runtime as R
from hive import selection_pipeline as SP
from hive import work_orders as W
from hive.storage import Store
from test_pantheon_execution_review import case, submit, snapshot


def test_interrupted_binding_is_not_runnable_and_replays_once(case, monkeypatch):
    real = R._bind
    def interrupt(*args):
        raise RuntimeError("simulated crash before binding")
    monkeypatch.setattr(R, "_bind", interrupt)
    with pytest.raises(RuntimeError, match="simulated crash"):
        submit(case)
    with_store = Store(case["root"])
    try:
        jobs = with_store.get(W.INDEX)
        assert len(jobs) == 1
        jid = jobs[0]
        assert W.next_runnable(with_store) is None
        assert W.run_job(with_store, jid)["steps"] == []
    finally:
        with_store.close()
    monkeypatch.setattr(R, "_bind", real)
    assert submit(case) == jid
    assert R.run(case["root"], jid)["canonical"]["state"] == "VERIFIED"


def test_amending_pending_submission_cannot_bind_old_contract_to_new_revision(case, monkeypatch):
    real = R._bind
    def amend_before_binding(s, iid, digest, jid, task, recipe):
        W.amend(s, jid, "new requirements before binding", "regression")
        return real(s, iid, digest, jid, task, recipe)
    monkeypatch.setattr(R, "_bind", amend_before_binding)
    with pytest.raises(R.Refused, match="changed before binding"):
        submit(case)
    s = Store(case["root"])
    try:
        jid = s.get(W.INDEX)[0]
        assert not s.get(R.BIND + jid)
        assert W.next_runnable(s) is None and W.run_job(s, jid)["cursor"] == 0
    finally: s.close()


@pytest.mark.parametrize("attack", ["edit_binding", "delete_binding", "replace_definition"])
def test_mutable_binding_cannot_erase_or_upgrade_immutable_contract(case, attack):
    jid = submit(case)
    s = Store(case["root"])
    try:
        if attack == "edit_binding":
            row = s.get(R.BIND + jid)
            row["requirement_revision"] = 2
            s.set(R.BIND + jid, row)
        else:
            s.db.execute("DELETE FROM kv WHERE key=?", (R.BIND + jid,))
            if attack == "replace_definition":
                row = s.get(W.JOB + jid)
                definition = s.read_artifact(row["definition_ref"])
                definition.pop("pantheon_submission_ref")
                row["definition_ref"] = s.put_artifact(definition)
                s.set(W.JOB + jid, row)
        assert W.next_runnable(s) is None
        assert W.run_job(s, jid)["cursor"] == 0
        assert not (case["root"] / "output").exists()
    finally:
        s.close()


def test_source_drift_withholds_all_obs_and_reports_evidence_problem(case):
    jid = submit(case)
    assert R.run(case["root"], jid)["markers"]["issued"] == ["OBS"]
    (case["site"] / "index.html").write_text("changed source", encoding="utf-8")
    view = R.inspect_bound(case["root"], jid)
    assert not view["claims"] and not view["markers"]["issued"]
    assert any("source/input drift" in p for p in view["problems"])


@pytest.mark.parametrize("phase", ["before_dispatch", "after_dispatch"])
def test_amendment_at_actual_dispatch_boundary_prevents_tool_effect(case, monkeypatch, phase):
    jid = submit(case)
    real, amended = W._mut, []
    def mutate(s, job_id, owner, fn):
        dispatch = getattr(fn, "event_type", None) == "workorder.dispatch_prepared" and not amended
        if dispatch and phase == "before_dispatch":
            amended.append(True)
            W.amend(s, jid, "changed at dispatch boundary", "regression")
        result = real(s, job_id, owner, fn)
        if dispatch and phase == "after_dispatch":
            amended.append(True)
            W.amend(s, jid, "changed after dispatch commit", "regression")
        return result
    monkeypatch.setattr(W, "_mut", mutate)
    out = R.run(case["root"], jid)
    assert amended and out["canonical"]["cursor"] == 0
    assert out["stale"] and not out["claims"]
    assert not list((case["root"] / "output").rglob("audit.*"))


def test_cross_step_observer_reference_cannot_issue_obs(case):
    jid = submit(case)
    R.run(case["root"], jid)
    s = Store(case["root"])
    try:
        row = s.get(W.JOB + jid)
        first, second = (st["attempts"][-1] for st in row["steps"])
        first["observation_ref"] = second["observation_ref"]
        first["observation"] = second["observation"]
        s.set(W.JOB + jid, row)
    finally:
        s.close()
    view = R.inspect_bound(case["root"], jid)
    assert not view["claims"]
    assert any("observer evidence refused" in p for p in view["problems"])


@pytest.mark.parametrize("attack", ["context", "run", "outputs", "inputs", "config", "settings"])
def test_unimplemented_recipe_semantics_are_refused_before_store_creation(case, attack):
    recipe = case["recipe"]
    node = recipe["nodes"][0]
    if attack == "context": recipe["context_policy"] = {"retrieve": "all"}
    if attack == "run": recipe["run"] = "sequential_if_needed"
    if attack == "outputs": node["outputs"] = {"other": "schema:site-audit-report@v1"}
    if attack == "inputs": node["inputs"] = {"other": "schema:site-dir@v1"}
    if attack == "config": node["member_config"] = {"decode_preset": "ignored"}
    if attack == "settings": node["settings"]["parameters"] = {"ignored": True}
    assert not R.support(case["task"], recipe, case["order"])["executable"]
    with pytest.raises(R.Refused): submit(case)
    assert not case["root"].exists()


def test_shared_executor_rechecks_junction_at_native_effect(case, tmp_path, monkeypatch):
    jid = submit(case)
    outside = tmp_path / "outside"
    outside.mkdir()
    real = W._invoke
    redirected = []
    def invoke(s, name, packet, reg, spec, verify=False):
        if not redirected:
            parent = Path(packet["artifact"]).parent
            parent.rmdir()  # empty, disposable candidate folder only
            if os.name == "nt":
                p = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(parent), str(outside)],
                                   cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
                assert p.returncode == 0, p.stderr
            else:
                parent.symlink_to(outside, target_is_directory=True)
            redirected.append(parent)
        return real(s, name, packet, reg, spec, verify=verify)
    monkeypatch.setattr(W, "_invoke", invoke)
    out = R.run(case["root"], jid)
    assert out["canonical"]["cursor"] == 0
    assert not list(outside.iterdir())
    assert not out["claims"]


def test_readonly_snapshot_sees_committed_wal_without_touching_source(tmp_path):
    root = tmp_path / "state"
    s = Store(root)
    try:
        s.db.execute("PRAGMA wal_autocheckpoint=0")
        s.set("committed-in-wal", {"value": 42})
        assert (root / "hive.sqlite3-wal").stat().st_size > 0
        before = snapshot(root)
        ro = SP.open_readonly(root)
        try:
            assert ro.get("committed-in-wal") == {"value": 42}
            with pytest.raises(sqlite3.OperationalError): ro.set("no", 1)
            s.set("committed-in-wal", {"value": 43})
            assert ro.get("committed-in-wal") == {"value": 42}  # frozen query
        finally:
            ro.close()
        # Source mutation above was exclusively the explicitly retained writer.
        after_writer = snapshot(root)
        ro = SP.open_readonly(root)
        try: assert ro.get("committed-in-wal") == {"value": 43}
        finally: ro.close()
        assert snapshot(root) == after_writer
        assert before.keys() == after_writer.keys()
    finally:
        s.close()


def test_readonly_snapshot_preserves_concurrent_writer_transactions(tmp_path):
    root = tmp_path / "state"
    initial = Store(root)
    initial.set("pair", [0, 0])
    initial.close()
    started, stop = threading.Event(), threading.Event()
    errors = []
    def write():
        writer = Store(root)
        try:
            for n in range(200):
                writer.db.execute("BEGIN IMMEDIATE")
                writer.set("left", n)
                writer.set("right", n)
                writer.db.execute("COMMIT")
                started.set()
                if stop.wait(0.001): break
        except BaseException as exc:
            errors.append(exc)
        finally: writer.close()
    thread = threading.Thread(target=write)
    thread.start()
    assert started.wait(5)
    accepted = 0
    try:
        for _ in range(12):
            try: ro = SP.open_readonly(root)
            except ValueError as exc:
                assert "changed during" in str(exc)
                continue
            try:
                assert ro.get("left") == ro.get("right")
                assert ro.db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                accepted += 1
            finally: ro.close()
    finally:
        stop.set()
        thread.join(5)
    assert not thread.is_alive() and not errors and accepted
