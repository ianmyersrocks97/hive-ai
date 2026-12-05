"""Independent reviewer repros for P01 disk admission. Each test asserts the DEFECTIVE behaviour (passes = defect reproduced)."""
import os
from pathlib import Path
import pytest
from hive import disk_admission as DA
from hive import source_workflow as SW
from hive.storage import Store
from test_source_workflow import Stub, edit, make
from test_disk_admission import Vols, dem

MIB = 1 << 20


@pytest.fixture
def vols(monkeypatch, tmp_path): return Vols(monkeypatch, tmp_path / "volB")


def test_R1_wake_starves_after_other_reservation_settles(tmp_path, vols):
    store, contract, _ = make(tmp_path); jid = SW.submit(store, contract)["job_id"]
    vols.free["A"] = 2000 * MIB
    other = DA.reserve(store, "dataset-build", dem(tmp_path / "ds", 1450 * MIB, "dataset"))
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "disk"
        DA.release(store, other["rid"], "ok")              # other op settles having written nothing; free unchanged
        # job is now admissible (2000 - 0 - 512 >= margin) ...
        r = DA.reserve(store, "probe", dem(tmp_path / "probe", 64 * MIB)); DA.release(store, r["rid"], "ok")
        # ... but the supervisor never re-admits it: wake requires free >= need + OLD held + reserve
        assert SW.next_runnable(store) is None
    finally: stub.close()


def test_R2_nested_paths_undercount_hold(tmp_path, vols):
    root = tmp_path / "st"; vols.free["A"] = 1000
    outer = tmp_path / "out"; inner = outer / "a"; inner.mkdir(parents=True)
    DA.reserve(root, "outer", dem(outer, 500), reserve_bytes=0)   # outer writes nothing
    DA.reserve(root, "inner", dem(inner, 400), reserve_bytes=0)
    (inner / "f.bin").write_bytes(b"x" * 400)                    # inner's writes ...
    vols.free["A"] = 600                                         # ... leave the volume
    # true remaining holds: outer 500 + inner 0 = 500 -> available 100. Implementation counts inner's bytes as outer's growth.
    r = DA.reserve(root, "third", dem(tmp_path / "t", 450), reserve_bytes=0)
    assert r["admission"][str(list(r["admission"])[0])]["held"] == 100   # overcommit: 450 admitted with only 100 truly available


def test_R3_rename_into_path_counts_as_growth(tmp_path, vols):
    root = tmp_path / "st"; vols.free["A"] = 1000
    p = tmp_path / "job"; p.mkdir(); src = tmp_path / "elsewhere.bin"; src.write_bytes(b"y" * 500)
    DA.reserve(root, "job", dem(p, 500), reserve_bytes=0)
    os.replace(src, p / "moved.bin")                              # same-volume rename: free space unchanged
    r = DA.reserve(root, "next", dem(tmp_path / "n", 900), reserve_bytes=0)   # 1000 free, true hold 500 -> should refuse
    assert r["state"] == "RESERVED"


def test_R4_empty_path_becomes_cwd(tmp_path, vols):
    r = DA.reserve(tmp_path / "st", "e", [{"path": "", "bytes": 1, "kind": "temp"}], reserve_bytes=0)
    assert r["demands"][0]["path"] == os.path.abspath("")


def test_R5_same_owner_reuse_ignores_changed_demand(tmp_path, vols):
    root = tmp_path / "st"; vols.free["A"] = 1000
    DA.reserve(root, "op", dem(tmp_path / "x", 10), reserve_bytes=0)
    r = DA.reserve(root, "op", dem(tmp_path / "other", 5000), reserve_bytes=0)   # 5000 > 1000 free: should refuse or re-admit
    assert r.get("reused") and r["demands"][0]["bytes"] == 10


def test_R6_exception_after_admission_leaks_reservation_and_claim(tmp_path, vols, monkeypatch):
    store, contract, _ = make(tmp_path); jid = SW.submit(store, contract)["job_id"]
    vols.free["A"] = 4000 * MIB
    real = Path.mkdir
    def boom(self, *a, **k):
        if self.name == jid: raise PermissionError("denied")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "mkdir", boom)
    stub = Stub([edit("title = Old", "title = New")])
    try:
        with pytest.raises(PermissionError): SW.run_job(store, jid, stub_endpoint=stub.url)
    finally: stub.close()
    s = Store(store)
    try:
        j = s.get(SW.JOB + jid); l = s.get(DA.REC + j["disk_lease"])
        assert j["state"] == "RUNNING" and j["lease"]["pid"] == os.getpid()   # left claimed by this live process
        assert l["state"] == "RESERVED"                                       # reservation never released
    finally: s.close()
