import json, subprocess, sys
from hive import local_profile as LP
from hive import source_workflow as SW
from hive import supervisor as SV
from hive.storage import Store


def hive(store, *a):
    r = subprocess.run([sys.executable, "-m", "hive", "--store", str(store), *a], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-400:]
    return json.loads(r.stdout)


def test_work_cli_documented_operations_on_a_scratch_store(tmp_path):
    st = tmp_path / "s"
    res = hive(st, "work", "resources")
    assert res["amendment"]["id"] == "A1-resource-leases" and res["ceilings"]["active_s"] == 900 and res["live_leases"] == []
    assert hive(st, "work", "status")["jobs"] == []
    assert hive(st, "work", "pause")["control"]["pause"] is True and hive(st, "work", "resume")["control"]["pause"] is False
    idle = hive(st, "work", "idle")                                    # empty queue: one maintenance cycle runs through the same gate, no inference
    if LP.obs_running():                                              # a child process: the real PC decides, and background work yields to OBS
        assert idle["ran"] is False and "OBS" in idle["why"]
    else:
        assert idle["ran"] is True and idle["maintenance"]["state"] in ("COMPLETE", "YIELDED", "FAILED")
    g = hive(st, "work", "grant", "--active-s", "60", "--authority", "test")
    assert g["ceilings"]["active_s"] == 960 and g["grants"][0]["authority"] == "test"


def test_supervisor_step_drives_runnable_source_jobs_and_skips_waiting_ones(tmp_path, monkeypatch):
    contract = {"schema": SW.SCHEMA, "objective": "o", "source_group": "g", "repository": {"path": str(tmp_path), "revision": "x"}, "allowed_files": ["a.txt"], "regions": [{"file": "a.txt", "start": 1, "end": 1}],
                "checks": [{"name": "c", "argv": ["x"], "timeout_s": 1}]}
    store = tmp_path / "st"
    j = SW.submit(store, contract)
    ran = []
    monkeypatch.setattr(SW, "run_job", lambda s, jid, **kw: ran.append(jid) or {"state": "DELIVERED"})
    sv = SV.Supervisor(store, clock=lambda: 1e9)
    try:
        assert sv.step() == "ran" and ran == [j["job_id"]]
        s = Store(store); jj = s.get(SW.JOB + j["job_id"]); jj["state"] = "BLOCKED"; s.set(SW.JOB + j["job_id"], jj); s.close()
        ran.clear(); assert sv.step() != "ran" and ran == []             # a blocked job is never auto-looped
    finally: sv.close()
