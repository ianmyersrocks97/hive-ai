"""Accounting/recovery counterexamples from the independent P01 review."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest
from hive import disk_admission as D, resource_leases as R, source_workflow as S
from hive.storage import Store
from test_source_workflow import make


def demand(path, n=100, **extra):
    return [{"path": str(path), "bytes": n, **extra}]


def test_nested_ownership_and_same_volume_move_never_create_capacity(tmp_path, monkeypatch):
    root, out = tmp_path / "store", tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(D, "free_bytes", lambda p: 1000)
    lease = D.reserve(root, "a", demand(out, 600), reserve_bytes=0)
    with pytest.raises(D.DiskRefused, match="overlaps"):
        D.reserve(root, "nested", demand(out / "nested", 100), reserve_bytes=0)
    existing = tmp_path / "pre-existing"
    existing.write_bytes(b"x" * 500)
    existing.rename(out / "moved")  # no physical allocation growth
    with pytest.raises(D.DiskRefused, match="shortfall"):
        D.reserve(root, "other", demand(tmp_path / "other", 500), reserve_bytes=0)
    assert D.release(root, lease["rid"])["observed_growth"][os.path.normcase(str(out))] == 500


def test_idempotency_requires_identical_demands_and_valid_names(tmp_path, monkeypatch):
    root = tmp_path / "store"
    monkeypatch.setattr(D, "free_bytes", lambda p: 1000)
    D.reserve(root, "same", demand(tmp_path / "a", 10), reserve_bytes=0)
    with pytest.raises(D.DiskRefused, match="demand changed"):
        D.reserve(root, "same", demand(tmp_path / "b", 5000), reserve_bytes=0)
    for op, ds in [("", demand(tmp_path)), (None, demand(tmp_path)), ("a", [{"path": "", "bytes": 1}]), ("a", [None])]:
        with pytest.raises(ValueError): D.reserve(root, op, ds)


def test_current_hold_release_wakes_without_free_increase(tmp_path, monkeypatch):
    root = tmp_path / "store"
    monkeypatch.setattr(D, "free_bytes", lambda p: 1000)
    a = D.reserve(root, "a", demand(tmp_path / "a", 600), reserve_bytes=0)
    with pytest.raises(D.DiskRefused) as e:
        D.reserve(root, "b", demand(tmp_path / "b", 500), reserve_bytes=0)
    assert not D.wake_ready(e.value.wake)
    D.release(root, a["rid"])
    assert D.wake_ready(e.value.wake)


def test_unknown_writer_confirmation_wakes_same_operation(tmp_path, monkeypatch):
    root = tmp_path / "store"
    monkeypatch.setattr(D, "free_bytes", lambda p: 1000)
    a = D.reserve(root, "a", demand(tmp_path / "a", 100), reserve_bytes=0)
    D.release(root, a["rid"], "unknown")
    with pytest.raises(D.DiskRefused) as e:
        D.reserve(root, "a", demand(tmp_path / "a", 100), reserve_bytes=0)
    assert not D.wake_ready(e.value.wake)
    D.confirm_released(root, a["rid"], "fixture operator", "test operation has no native writer")
    assert D.wake_ready(e.value.wake)


def test_growth_walk_never_holds_store_write_lock_and_partial_is_unknown(tmp_path, monkeypatch):
    s = Store(tmp_path / "store")
    try:
        def unavailable(path):
            assert not s.db.in_transaction
            raise OSError("access denied")
        monkeypatch.setattr(D, "tree_bytes", unavailable)
        lease = D.reserve(s, "a", demand(tmp_path / "a"))
        assert lease["demands"][0]["baseline"] is None
        assert D.release(s, lease["rid"])["observed_growth"][os.path.normcase(str(tmp_path / "a"))] is None
    finally:
        s.close()


@pytest.mark.parametrize("failure", ["mkdir", "record"])
def test_source_failure_after_reservation_releases_and_clears_claim(tmp_path, monkeypatch, failure):
    store, contract, _ = make(tmp_path)
    jid = S.submit(store, contract)["job_id"]
    if failure == "mkdir":
        mkdir = Path.mkdir
        def fail(path, *args, **kwargs):
            if path.name == jid: raise PermissionError("fixture denied folder")
            return mkdir(path, *args, **kwargs)
        monkeypatch.setattr(Path, "mkdir", fail)
    else:
        mutate, failed = S._mut, []
        def fail(s, job, fn):
            probe = s.get(S.JOB + job)
            fn(probe)
            if probe.get("disk_lease") and not failed:
                failed.append(True)
                raise OSError("fixture failed one record")
            return mutate(s, job, fn)
        monkeypatch.setattr(S, "_mut", fail)
    result = S.run_job(store, jid, stub_endpoint="http://127.0.0.1:1")
    assert result["state"] == "FAILED" and not result["lease"]["owner"]
    s = Store(store)
    try:
        assert all(s.get(D.REC + rid)["state"] == "RELEASED" for rid in s.get(D.IDX))
    finally: s.close()


def test_source_interrupt_keeps_unknown_writer_held(tmp_path, monkeypatch):
    store, contract, _ = make(tmp_path)
    jid = S.submit(store, contract)["job_id"]
    def stop(*args): raise KeyboardInterrupt()
    monkeypatch.setattr(S, "_drive", stop)
    with pytest.raises(KeyboardInterrupt): S.run_job(store, jid, stub_endpoint="http://127.0.0.1:1")
    s = Store(store)
    try:
        assert s.get(D.REC + s.get(D.IDX)[0])["state"] == "UNCERTAIN"
    finally: s.close()


def test_training_demand_measures_the_actual_store_volume(tmp_path):
    from hive import skill_specialist as SS
    root = tmp_path / "actual-store"
    lease = SS.admit_store_disk(root, "training-path", dataset=100)
    try:
        assert Path(lease["demands"][0]["path"]) == root / "artifacts"
    finally: D.release(root, lease["rid"])


def test_two_real_processes_cannot_spend_same_headroom(tmp_path):
    root = tmp_path / "store"
    R.ensure_amendment(root, fixture=True)
    script = """
import json,sys,time
from pathlib import Path
from hive import disk_admission as D
root, name = Path(sys.argv[1]), sys.argv[2]
D.free_bytes=lambda p:1000
(root / ('ready-' + name)).touch()
while not (root / 'go').exists(): time.sleep(.01)
try:
    r=D.reserve(root,name,[{'path':str(root.parent/name),'bytes':700}],reserve_bytes=0)
    print(json.dumps({'admitted':True,'rid':r['rid']}))
except D.DiskRefused:
    print(json.dumps({'admitted':False}))
"""
    procs = [subprocess.Popen([sys.executable, "-c", script, str(root), name], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for name in ("a", "b")]
    try:
        end = time.monotonic() + 15
        while not all((root / ("ready-" + x)).exists() for x in ("a", "b")) and time.monotonic() < end:
            time.sleep(.02)
        assert all((root / ("ready-" + x)).exists() for x in ("a", "b"))
        (root / "go").touch()
        results = []
        for proc in procs:
            out, err = proc.communicate(timeout=15)
            assert proc.returncode == 0, err
            results.append(json.loads(out))
        assert sum(r["admitted"] for r in results) == 1
    finally:
        for proc in procs:
            if proc.poll() is None: proc.kill(); proc.wait()
