"""Training/export disk admission (Prompt 01): bytes are reserved BEFORE the ranker trains or the adapter plan persists, refusals train/write nothing and settle every lease/reservation.
Fixture stores only (tmp_path); disk free is mocked, never the real canonical Store."""
import pytest

from hive import adapter_learning as AL, disk_admission as DA, skill_specialist as SS
from hive.storage import Store, _json
from test_skill_specialist import Lease, fill, inv, root  # noqa: F401  (root = fixture-marked tmp store)


@pytest.fixture
def free(monkeypatch):
    box = [10 << 30]
    monkeypatch.setattr(DA, "free_bytes", lambda path: box[0])
    monkeypatch.setattr(DA, "default_reserve", lambda: 0)
    return box


def records(root):
    s = Store(root)
    try:
        return [s.get(DA.REC + rid) for rid in s.get(DA.IDX, [])]
    finally:
        s.close()


def artifacts(root):
    return sorted(p.name for p in (Store(root).artifacts).iterdir())


def no_training(monkeypatch):
    def boom(*a, **k): raise AssertionError("trainer must not run when disk admission is refused")
    monkeypatch.setattr(SS, "_train_locked", boom)


def test_success_reserves_before_work_and_releases_ok(root, free):
    fill(root)
    lease = Lease()
    out = SS.train(root, lease=(lease.reserve, lease.settle))
    assert out["status"] == "TRAINED" and lease.calls[-1][2] == "ok"
    (rec,) = records(root)
    assert rec["state"] == "RELEASED" and rec["outcome"] == "ok" and out["disk_reservation"] == rec["rid"]
    assert {d["kind"] for d in rec["demands"]} == {"dataset", "checkpoint"}
    assert all(d["path"].endswith("artifacts") for d in rec["demands"])
    ds = SS.export_dataset(root)
    dataset = next(d for d in rec["demands"] if d["kind"] == "dataset")["bytes"]
    assert dataset >= len(_json(ds).encode()) * 5 // 4          # the estimate never undercuts the serialized data
    assert next(d for d in rec["demands"] if d["kind"] == "checkpoint")["bytes"] == SS.CHECKPOINT_MARGIN


def test_low_disk_refuses_with_wake_and_trains_nothing(root, free, monkeypatch):
    fill(root)
    no_training(monkeypatch)
    before = artifacts(root)
    free[0] = 1024
    lease = Lease()
    out = SS.train(root, lease=(lease.reserve, lease.settle))
    assert out["status"] == "LOCAL_RESOURCE_LIMIT" and "disk admission refused" in out["reason"]
    assert out["checkpoint_persisted"] is False and out["parameter_updates"] == 0
    assert out["disk_wake"]["need_free_bytes"] > free[0] and out["disk_wake"]["free_bytes"] == free[0]
    assert lease.calls[-1] == ("settle", "r1", "cancelled")   # the local_training lease is not leaked
    assert artifacts(root) == before and SS.load_ranker(root) == (None, None) and records(root) == []


def test_wake_condition_lets_the_same_training_run(root, free):
    fill(root)
    free[0] = 1024
    lease = Lease()
    out = SS.train(root, lease=(lease.reserve, lease.settle))
    assert out["status"] == "LOCAL_RESOURCE_LIMIT" and not DA.wake_ready(out["disk_wake"])
    free[0] = out["disk_wake"]["need_free_bytes"]
    assert DA.wake_ready(out["disk_wake"])
    assert SS.train(root, lease=(lease.reserve, lease.settle))["status"] == "TRAINED"


def test_collecting_data_reserves_nothing(root, free):
    out = SS.train(root, lease=(Lease().reserve, Lease().settle))
    assert out["status"] == "COLLECTING_DATA" and records(root) == []


def test_lease_refusal_holds_no_disk(root, free):
    fill(root)
    def no(*a, **k): raise RuntimeError("local_training: envelope exhausted")
    assert SS.train(root, lease=(no, Lease().settle))["status"] == "LOCAL_RESOURCE_LIMIT" and records(root) == []


def test_in_process_error_releases_error_and_settles_lease(root, free, monkeypatch):
    fill(root)
    lease = Lease()
    monkeypatch.setattr(SS, "_train_locked", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("fit exploded")))
    with pytest.raises(RuntimeError):
        SS.train(root, lease=(lease.reserve, lease.settle))
    assert lease.calls[-1][2] == "error"
    (rec,) = records(root)
    assert rec["state"] == "RELEASED" and rec["outcome"] == "error"


def test_interrupt_keeps_disk_uncertain_but_settles_lease(root, free, monkeypatch):
    fill(root)
    lease = Lease()
    monkeypatch.setattr(SS, "_train_locked", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        SS.train(root, lease=(lease.reserve, lease.settle))
    assert lease.calls[-1][2] == "error"
    (rec,) = records(root)
    assert rec["state"] == "UNCERTAIN" and rec["outcome"] == "unknown"   # a reload child may still be writing


def test_timeout_releases_timeout(root, free, monkeypatch):
    fill(root)
    monkeypatch.setattr(SS, "_train_locked", lambda *a, **k: (_ for _ in ()).throw(SS.DeadlineExceeded("slow")))
    lease = Lease()
    assert SS.train(root, lease=(lease.reserve, lease.settle))["status"] == "TIMEOUT"
    (rec,) = records(root)
    assert rec["state"] == "RELEASED" and rec["outcome"] == "timeout" and lease.calls[-1][2] == "timeout"


def test_adapter_plan_refused_persists_nothing_then_succeeds(root, free):
    before = artifacts(root)
    free[0] = 1024
    out = AL.plan(root)
    assert out["status"] == "BLOCKED" and out["failure_class"] == "LOCAL_RESOURCE_LIMIT" and out["dataset_ref"] is None
    assert out["disk_wake"]["need_free_bytes"] > free[0] and out["training_executed"] is False and out["parameter_updates"] == 0
    s = Store(root)
    try:
        assert s.get(AL.C.PREFIX + "adapter_task") is None
    finally:
        s.close()
    assert artifacts(root) == before and records(root) == []
    free[0] = 10 << 30
    ok = AL.plan(root)
    assert ok["status"] == "BLOCKED" and ok["dataset_ref"] and "failure_class" not in ok
    (rec,) = [r for r in records(root) if r["state"] == "RELEASED"]
    assert rec["outcome"] == "ok" and {d["kind"] for d in rec["demands"]} == {"dataset", "export"}
    s = Store(root)
    try:
        assert s.get(AL.C.PREFIX + "adapter_task")["dataset_ref"] == ok["dataset_ref"]
    finally:
        s.close()


def test_adapter_plan_persist_error_releases_error(root, free, monkeypatch):
    monkeypatch.setattr(AL, "_persist", lambda *a, **k: (_ for _ in ()).throw(OSError("disk write failed")))
    with pytest.raises(OSError):
        AL.plan(root)
    (rec,) = records(root)
    assert rec["state"] == "RELEASED" and rec["outcome"] == "error"
