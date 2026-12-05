"""Disk-aware admission (hive.disk_admission) beside the GPU/RAM lease gate. Tiny temp data only; fixture accounting on temp stores (one test uses a temp CANONICAL store). Free space
and volume identity are substituted where a test needs a deterministic low/other volume; one test measures the real temp volume. Source-job tests drive the ACTUAL
source_workflow.run_job / next_runnable gate with a loopback stub model."""
import json, os, re, subprocess, sys, time
import pytest
from hive import disk_admission as DA
from hive import resource_leases as RL
from hive import source_workflow as SW
from hive.storage import Store, _start_token
from test_source_workflow import Stub, edit, make

MIB = 1 << 20


class Vols:
    """Two fake volumes: paths under `b` are volume B, everything else volume A. free[...] is mutable; sizes in bytes."""
    def __init__(self, mp, b, a_free=1000, b_free=1000):
        self.b, self.free = str(b).lower(), {"A": a_free, "B": b_free}
        mp.setattr(DA, "volume_id", self.vol); mp.setattr(DA, "free_bytes", lambda p: self.free[self.vol(p)])

    def vol(self, p): return "B" if os.path.abspath(str(p)).lower().startswith(self.b) else "A"


@pytest.fixture
def root(tmp_path): return tmp_path / "st"


@pytest.fixture
def vols(monkeypatch, tmp_path): return Vols(monkeypatch, tmp_path / "volB")


def dem(path, n, kind="output"): return [{"path": str(path), "bytes": n, "kind": kind}]


# ---------------------------------------------------------------- measurement, no side effects
def test_real_volume_measurement_tiny_reservation_and_exact_refusal(root, tmp_path):
    real = DA.free_bytes(tmp_path)
    assert real == __import__("shutil").disk_usage(tmp_path).free and DA.volume_id(tmp_path / "not" / "yet") == DA.volume_id(tmp_path)   # a missing path is measured on its nearest existing parent
    keep = tmp_path / "user.txt"; keep.write_text("keep")
    l = DA.reserve(root, "tiny", dem(tmp_path / "new-output", 1024))
    assert l["rid"].startswith("df-") and not (tmp_path / "new-output").exists() and keep.read_text() == "keep"      # admission creates, moves and deletes nothing
    with pytest.raises(DA.DiskRefused) as e:
        DA.reserve(root, "huge", dem(tmp_path / "out", 1 << 50))
    msg = str(e.value)
    assert f"need {1 << 50} bytes" in msg and re.search(r"free \d+, held by 1 other reservation\(s\) 1024 \['tiny'\]", msg) and "shortfall" in msg and "wake when" in msg and "reserve" in msg
    assert e.value.wake["need_free_bytes"] > 1 << 50 and abs(e.value.wake["free_bytes"] - real) < 256 * MIB   # real volume, measured twice a moment apart
    assert isinstance(e.value, RL.Refused)                                                        # existing handlers of the resource gate still catch it


def test_reserve_validates_demands(root, tmp_path):
    for bad in ([], [{"path": str(tmp_path), "bytes": -1}], [{"path": str(tmp_path), "bytes": True}], [{"path": str(tmp_path), "bytes": 1, "kind": "video"}], [{"bytes": 1}]):
        with pytest.raises(ValueError): DA.reserve(root, "bad", bad)


# ---------------------------------------------------------------- concurrent reservations share one headroom
def test_concurrent_reservations_count_against_each_other(root, vols, tmp_path):
    vols.free["A"] = 1000
    a = DA.reserve(root, "op1", dem(tmp_path / "o1", 500), reserve_bytes=100)
    with pytest.raises(DA.DiskRefused) as e:                                                      # 1000 free - 500 held - 100 reserve = 400 < 500
        DA.reserve(root, "op2", dem(tmp_path / "o2", 500), reserve_bytes=100)
    assert "held by 1 other reservation(s) 500 ['op1']" in str(e.value) and "shortfall 100" in str(e.value)
    assert e.value.wake["need_free_bytes"] == 1100 and e.value.wake["free_bytes"] == 1000
    assert not DA.wake_ready(e.value.wake)
    assert DA.reserve(root, "op2", dem(tmp_path / "o2", 400), reserve_bytes=100)["state"] == "RESERVED"   # exactly what is left fits
    assert DA.reserve(root, "op1", dem(tmp_path / "o1", 500), reserve_bytes=100)["rid"] == a["rid"] and DA.reserve(root, "op1", dem(tmp_path / "o1", 500), reserve_bytes=100)["reused"]


def test_refusal_is_per_operation_not_global(root, vols, tmp_path):
    DA.reserve(root, "big", dem(tmp_path / "big", 900), reserve_bytes=50)
    with pytest.raises(DA.DiskRefused): DA.reserve(root, "second", dem(tmp_path / "s", 200), reserve_bytes=50)
    assert DA.reserve(root, "small", dem(tmp_path / "t", 40), reserve_bytes=50)["state"] == "RESERVED"   # a smaller operation still runs
    assert DA.reserve(root, "zero", dem(tmp_path / "z", 0), reserve_bytes=50)["state"] == "RESERVED"


# ---------------------------------------------------------------- distinct volumes
def test_volumes_are_accounted_separately(root, vols, tmp_path):
    vols.free.update(A=300, B=5000)
    on_b = tmp_path / "volB" / "out"
    DA.reserve(root, "b1", dem(on_b, 4000), reserve_bytes=100)
    DA.reserve(root, "b2", dem(on_b.parent / "out2", 800), reserve_bytes=100)
    with pytest.raises(DA.DiskRefused, match="volume"):
        DA.reserve(root, "a1", dem(tmp_path / "a-out", 250), reserve_bytes=100)                  # A only has 300 - 100
    assert DA.reserve(root, "a2", dem(tmp_path / "a-out", 150), reserve_bytes=100)["state"] == "RESERVED"
    with pytest.raises(DA.DiskRefused) as e:                                                      # a two-volume operation needs BOTH; B has 100 left
        DA.reserve(root, "both", dem(tmp_path / "a-new", 10) + dem(on_b.parent / "new", 500), reserve_bytes=100)
    assert e.value.wake["need_free_bytes"] == 500 + 4800 + 100
    assert DA.reserve(root, "both", dem(tmp_path / "a-new", 10) + dem(on_b.parent / "new", 100), reserve_bytes=100)["state"] == "RESERVED"


# ---------------------------------------------------------------- observed growth is not charged twice
def test_growth_is_observed_without_spending_unproven_capacity(root, vols, tmp_path):
    out = tmp_path / "work"; out.mkdir()
    (out / "pre-existing.bin").write_bytes(b"x" * 50)                                           # older content is the baseline, not growth
    DA.reserve(root, "writer", dem(out, 600), reserve_bytes=0)
    with pytest.raises(DA.DiskRefused): DA.reserve(root, "peer", dem(tmp_path / "p", 500), reserve_bytes=0)    # 1000 - 600 held < 500? no: 400 < 500 -> refused
    (out / "a.bin").write_bytes(b"y" * 400); vols.free["A"] = 600                                  # the writer wrote 400: free fell by exactly that
    s = Store(root)
    try:
        held = DA._held(s, time.time())
    finally: s.close()
    assert held[vols.vol(out)]["bytes"] == 600
    with pytest.raises(DA.DiskRefused):
        DA.reserve(root, "peer", dem(tmp_path / "p", 400), reserve_bytes=0)
    (out / "b.bin").write_bytes(b"z" * 900)                                                       # grew past its reservation: hold floors at 0, never negative
    s = Store(root)
    try: assert DA._held(s, time.time())[vols.vol(out)]["bytes"] == 600
    finally: s.close()
    rec = DA.release(root, DA.reserve(root, "writer", dem(out, 600), reserve_bytes=0)["rid"], "ok")
    assert rec["state"] == "RELEASED" and rec["observed_growth"][os.path.normcase(str(out))] == 1300
    assert DA.reserve(root, "peer", dem(tmp_path / "p", 400), reserve_bytes=0)["state"] == "RESERVED"


# ---------------------------------------------------------------- release, uncertain ownership, confirmed release
def test_release_frees_headroom_and_is_idempotent(root, vols, tmp_path):
    a = DA.reserve(root, "op", dem(tmp_path / "o", 900), reserve_bytes=50)
    with pytest.raises(DA.DiskRefused): DA.reserve(root, "next", dem(tmp_path / "n", 500), reserve_bytes=50)
    assert DA.release(root, a["rid"], "ok")["state"] == "RELEASED" and DA.release(root, a["rid"], "ok")["state"] == "RELEASED"
    assert DA.reserve(root, "next", dem(tmp_path / "n", 500), reserve_bytes=50)["state"] == "RESERVED"
    with pytest.raises(ValueError): DA.release(root, a["rid"], "whatever")
    with pytest.raises(KeyError): DA.release(root, "df-nope", "ok")


def test_unknown_outcome_holds_until_confirmed(root, vols, tmp_path):
    a = DA.reserve(root, "op", dem(tmp_path / "o", 900), reserve_bytes=50)
    assert DA.release(root, a["rid"], "unknown")["state"] == "UNCERTAIN"
    with pytest.raises(DA.DiskRefused): DA.reserve(root, "other", dem(tmp_path / "x", 500), reserve_bytes=50)                    # still held
    with pytest.raises(DA.DiskRefused, match="confirm_released"): DA.reserve(root, "op", dem(tmp_path / "o", 10), reserve_bytes=50)   # the operation cannot just resume
    with pytest.raises(ValueError): DA.confirm_released(root, a["rid"], "", "")
    done = DA.confirm_released(root, a["rid"], "overseer", "process tree verified stopped")
    assert done["state"] == "RELEASED" and done["confirmation"]["authority"] == "overseer"
    assert DA.reserve(root, "other", dem(tmp_path / "x", 500), reserve_bytes=50)["state"] == "RESERVED"


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait(); return p.pid


def _set_owner(root, rid, pid, token):
    s = Store(root)
    try:
        l = s.get(DA.REC + rid); l.update(pid=pid, token=token); s.set(DA.REC + rid, l)
    finally: s.close()


def test_dead_owner_stays_held_until_explicit_writer_confirmation(root, vols, tmp_path):
    a = DA.reserve(root, "job", dem(tmp_path / "j", 900), reserve_bytes=50)
    _set_owner(root, a["rid"], _dead_pid(), None)
    s = Store(root)
    try: assert [r["state"] for r in RL.status(s)["disk"]["active"]] == ["UNCERTAIN"]          # reported as uncertain, not released
    finally: s.close()
    with pytest.raises(DA.DiskRefused): DA.reserve(root, "other", dem(tmp_path / "x", 500), reserve_bytes=50)    # a dead owner proves nothing about a child still writing
    with pytest.raises(RL.Refused, match="owned by pid"): DA.release(root, a["rid"], "ok")      # only the owner releases; an operator confirms instead
    with pytest.raises(DA.DiskRefused, match="uncertain"):
        DA.reserve(root, "job", dem(tmp_path / "j", 300), reserve_bytes=50)
    DA.confirm_released(root, a["rid"], "test operator", "the test owns no child writers")
    b = DA.reserve(root, "job", dem(tmp_path / "j", 300), reserve_bytes=50)
    assert b["rid"] != a["rid"] and DA.reserve(root, "other", dem(tmp_path / "x", 500), reserve_bytes=50)["state"] == "RESERVED"
    s = Store(root)
    try: assert s.get(DA.REC + a["rid"])["outcome"] == "confirmed"
    finally: s.close()


def test_a_live_other_owner_is_never_taken_over(root, vols, tmp_path):
    a = DA.reserve(root, "job", dem(tmp_path / "j", 10), reserve_bytes=0)
    other = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"])
    try:
        time.sleep(0.3); _set_owner(root, a["rid"], other.pid, _start_token(other.pid))
        with pytest.raises(DA.DiskRefused, match="live disk reservation"): DA.reserve(root, "job", dem(tmp_path / "j", 10), reserve_bytes=0)
        with pytest.raises(RL.Refused, match="live"): DA.confirm_released(root, a["rid"], "x", "y")
    finally: other.kill(); other.wait()


# ---------------------------------------------------------------- the canonical accounting store (temp) is the one owner
def test_live_reservations_book_in_the_one_canonical_store(tmp_path, monkeypatch, vols):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    c = tmp_path / "canon"; Store(c).close()
    camp = tmp_path / "camp.json"; camp.write_text(json.dumps({"limits": {"processed_input_tokens": 100000, "output_tokens": 20000}, "operating_window": {"end": "2999-01-01T00:00:00Z"}}))
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8")); cfg["accounting"]["canonical_store"] = str(c).replace("\\", "/")
    cf = tmp_path / "cfg.json"; cf.write_text(json.dumps(cfg)); monkeypatch.setattr(RL, "AMEND_FILE", cf)
    assert RL.migrate(campaign_file=camp)["amendment"] == "created"
    a = DA.reserve(tmp_path / "callerA", "x", dem(tmp_path / "o", 900), reserve_bytes=50)
    assert a["rid"].startswith("dk-") and not (tmp_path / "callerA" / "hive.sqlite3").exists()      # no second database in a caller's store
    with pytest.raises(DA.DiskRefused, match="held by 1"): DA.reserve(tmp_path / "callerB", "y", dem(tmp_path / "o2", 500), reserve_bytes=50)   # another caller store sees the hold
    assert RL.status(tmp_path / "callerB")["disk"]["active"][0]["op_key"] == "x"
    DA.release(tmp_path / "callerB", a["rid"], "ok")                                              # routed by id: any store can release only if it is the owner process (it is)
    assert DA.reserve(tmp_path / "callerB", "y", dem(tmp_path / "o2", 500), reserve_bytes=50)["state"] == "RESERVED"


# ---------------------------------------------------------------- the REAL dispatch gate: source_workflow.run_job / next_runnable
def _job(tmp_path, workdir=True):
    store, contract, tmp = make(tmp_path)
    if not workdir: contract.pop("workdir_root")
    return store, contract, SW.submit(store, contract)["job_id"]


def test_source_job_is_blocked_by_disk_with_exact_reason_then_woken_and_released(tmp_path, vols):
    store, contract, jid = _job(tmp_path)
    vols.free["A"] = 100 * MIB                                                                     # below the 512 MiB reserve + the job's 64 MiB margin
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "disk" and stub.calls == 0     # nothing dispatched to the model, nothing written
        assert "disk admission refused on volume" in j["blocker"]["reason"] and "shortfall" in j["blocker"]["reason"] and j["disk_wake"]["need_free_bytes"] > 100 * MIB
        assert not (tmp_path / "jobs" / jid).exists()
        assert SW.next_runnable(store) is None                                                     # still short: no spin
        vols.free["A"] = 4000 * MIB
        assert SW.next_runnable(store) == jid                                                      # wake condition met: only this job is re-admitted
        j = SW.run_job(store, jid, stub_endpoint=stub.url)
    finally: stub.close()
    assert j["state"] == "DELIVERED" and j["disk_wake"] is None
    assert RL.status(store)["disk"]["active"] == []                                                # confirmed release at the end of the run
    s = Store(store)
    try: assert s.get(DA.REC + j["disk_lease"])["state"] == "RELEASED"
    finally: s.close()


def test_another_operations_reservation_blocks_the_job_on_the_same_volume(tmp_path, vols):
    store, contract, jid = _job(tmp_path)
    vols.free["A"] = 2000 * MIB
    lease = DA.reserve(store, "dataset-build", dem(tmp_path / "ds", 1450 * MIB, "dataset"))
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert j["state"] == "BLOCKED" and "['dataset-build']" in j["blocker"]["reason"] and stub.calls == 0
        DA.release(store, lease["rid"], "ok")
        assert SW.next_runnable(store) == jid
        assert SW.run_job(store, jid, stub_endpoint=stub.url)["state"] == "DELIVERED"
    finally: stub.close()


def test_new_job_is_redirected_to_an_alternate_volume_only_when_configured(tmp_path, monkeypatch, vols):
    monkeypatch.delenv("HIVE_SOURCE_ROOT", raising=False)
    alt = tmp_path / "volB" / "jobs"
    store, contract, jid = _job(tmp_path, workdir=False)
    vols.free.update(A=540 * MIB, B=4000 * MIB)  # Store floor + metadata fits; job build does not
    stub = Stub([edit("title = Old", "title = New")])
    try:
        assert SW.run_job(store, jid, stub_endpoint=stub.url)["state"] == "BLOCKED"                # no alternate configured: blocked, never moved
        monkeypatch.setenv(DA.ENV_ALT, str(alt))
        assert SW.next_runnable(store) is None                                                     # the refused default volume is still short: wake is per refused volume, so run explicitly
        j = SW.run_job(store, jid, stub_endpoint=stub.url)
    finally: stub.close()
    assert j["state"] == "DELIVERED" and j["placement"]["base"] == str(alt) and (alt / jid / "deliver" / "change.patch").is_file()
    assert not (store / "source" / jid / "work").exists()                                          # nothing landed on the short volume
    assert SW.inspect(store, jid)["jobdir"] == str(alt / jid)                                       # the placement survives a restart


def test_contract_fixed_workdir_is_never_redirected(tmp_path, monkeypatch, vols):
    monkeypatch.setenv(DA.ENV_ALT, str(tmp_path / "volB" / "jobs"))
    store, contract, jid = _job(tmp_path, workdir=True)
    vols.free.update(A=100 * MIB, B=4000 * MIB)
    stub = Stub([])
    try: j = SW.run_job(store, jid, stub_endpoint=stub.url)
    finally: stub.close()
    assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "disk" and "placement" not in j and not (tmp_path / "volB").exists()


def test_job_disk_limit_in_contract_and_validation(tmp_path):
    store, contract, tmp = make(tmp_path)
    contract["limits"]["disk_bytes"] = -5
    assert any("disk_bytes" in b for b in SW.contract_problems(contract))
    contract["limits"]["disk_bytes"] = 1234
    assert sum(d["bytes"] for d in SW._disk_demand(contract, tmp_path / "jd")) >= SW.SOURCE_DISK_MARGIN
    contract["limits"]["disk_bytes"] = 500 << 20
    assert sum(d["bytes"] for d in SW._disk_demand(contract, tmp_path / "jd")) == 500 << 20
    del contract["limits"]["disk_bytes"]
    fresh = SW._disk_demand(contract, tmp_path / "jd")
    assert fresh[0]["bytes"] == SW.SOURCE_DISK_MARGIN and [d["kind"] for d in fresh] == ["build", "temp", "build"] and fresh[2]["bytes"] > fresh[1]["bytes"] > 0
    (tmp_path / "jd").mkdir(); (tmp_path / "jd" / "baseline.json").write_text("{}")
    assert len(SW._disk_demand(contract, tmp_path / "jd")) == 3  # baseline without work still re-archives
    (tmp_path / "jd" / "work").mkdir()
    assert [d["kind"] for d in SW._disk_demand(contract, tmp_path / "jd")] == ["build"]            # a prepared job only needs its build/output scratch


def test_crashed_job_owner_requires_confirmation_before_next_run(tmp_path, vols):
    store, contract, jid = _job(tmp_path)
    vols.free["A"] = 4000 * MIB
    dead = DA.reserve(store, f"{jid}:disk", dem(tmp_path / "jobs" / jid, 3000 * MIB))               # a previous run reserved, then died without release
    _set_owner(store, dead["rid"], _dead_pid(), None)
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert j["state"] == "BLOCKED" and stub.calls == 0
        DA.confirm_released(store, dead["rid"], "fixture operator", "fixture had no native children")
        assert SW.next_runnable(store) == jid
        j = SW.run_job(store, jid, stub_endpoint=stub.url)
    finally: stub.close()
    assert j["state"] == "DELIVERED" and j["disk_lease"] != dead["rid"] and RL.status(store)["disk"]["active"] == []
