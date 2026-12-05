"""P01 independent-checker counterexamples, inverted to require useful progress."""
import json
import os
from pathlib import Path
import subprocess

import pytest
from hive import disk_admission as D, m2_model as M, resource_leases as R
from hive import source_workflow as S, work_orders as W
from hive.storage import Store
from test_source_workflow import make, Stub, edit
from test_work_orders import order, site


def flaky_registry(tmp_path, failure="exit"):
    script = """import json,sys
from pathlib import Path
p=json.load(sys.stdin)
out=Path(p['artifact'])
if sys.argv[1]=='body':
    if FAILURE=='exit' and p['attempt']==1: sys.exit(1)
    out.write_text('ready')
else:
    if FAILURE=='verifier' and p['attempt']==1:
        print(json.dumps({'incomplete':'verifier result'}))
    else:
        good=out.is_file() and out.read_text()=='ready'
        print(json.dumps({'ok':good,'discrepancy':'' if good else 'not ready','facts':{}}))
""".replace("FAILURE", repr(failure))
    (tmp_path / "tool.py").write_text(script, encoding="utf-8")
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"capabilities": {"handoff": {"file": "handoff.txt", "expect": "ready",
        "actions": {"write": ["{python}", "tool.py", "body"]}, "verify": ["{python}", "tool.py", "verify"],
        "can_revise": True, "repeat_safe": True}}}), encoding="utf-8")
    return reg


@pytest.mark.parametrize("failure", ["exit", "verifier"])
def test_confirmed_adapter_failure_preserves_repair_loop(tmp_path, failure):
    root = tmp_path / "state"
    c = order(site(tmp_path / "input")); c["steps"] = [{"capability": "handoff"}]
    j = W.submit(root, c, flaky_registry(tmp_path, failure))
    result = W.run_job(root, j["job_id"])
    assert result["state"] == "VERIFIED", result["blocker"]
    assert [a["state"] for a in result["steps"][0]["attempts"]] == ["REJECTED", "ACCEPTED"]
    s = Store(root)
    try: assert s.get(D.REC + result["disk_lease"])["state"] == "RELEASED"
    finally: s.close()


def test_source_model_lease_wait_can_resume_without_manual_disk_release(tmp_path, monkeypatch):
    root, c, _ = make(tmp_path)
    jid = S.submit(root, c)["job_id"]
    original = M.source_call
    def busy(*args, **kwargs): raise R.Refused("another inference owns capacity")
    monkeypatch.setattr(M, "source_call", busy)
    stub = Stub([edit("title = Old", "title = New")])
    try:
        blocked = S.run_job(root, jid, stub_endpoint=stub.url)
        assert blocked["state"] == "BLOCKED" and blocked["blocker"]["kind"] == "resource"
        assert stub.calls == 0
        s = Store(root)
        try: assert s.get(D.REC + blocked["disk_lease"])["state"] == "RELEASED"
        finally: s.close()
        monkeypatch.setattr(M, "source_call", original)
        assert S.run_job(root, jid, stub_endpoint=stub.url)["state"] == "DELIVERED"
        assert stub.calls == 1
    finally: stub.close()


def test_hidden_repository_metadata_is_not_in_work_order_demand(tmp_path):
    root = tmp_path / "state"
    src = site(tmp_path / "input")
    hidden = src / ".git" / "objects"; hidden.mkdir(parents=True)
    for i in range(10001): (hidden / str(i)).touch()
    j = W.submit(root, order(src))
    result = W.run_job(root, j["job_id"])
    assert result["state"] == "VERIFIED", result["blocker"]


def test_reused_workflow_keeps_larger_declared_disk_requirement(tmp_path, monkeypatch):
    root = tmp_path / "state"
    monkeypatch.setattr(D, "default_reserve", lambda: 0)
    monkeypatch.setattr(D, "free_bytes", lambda p: 200 << 20)
    c = order(site(tmp_path / "input")); c.update(disk_bytes=64 << 20, save_as="roomy")
    j = W.submit(root, c)
    assert W.run_job(root, j["job_id"])["state"] == "VERIFIED"
    again = W.reuse(root, "roomy", str(site(tmp_path / "next-input")))
    monkeypatch.setattr(D, "free_bytes", lambda p: 50 << 20)
    result = W.run_job(root, again["job_id"])
    assert result["state"] == "BLOCKED" and "need 67108864 bytes" in result["blocker"]


@pytest.mark.parametrize("failure", ["guard", "exit_confirmation"])
def test_unconfirmed_process_cleanup_still_blocks_and_holds(tmp_path, monkeypatch, failure):
    if failure == "guard" and os.name != "nt": pytest.skip("Windows job-object attachment")
    root = tmp_path / "state"
    c = order(site(tmp_path / "input")); c["steps"] = [{"capability": "handoff"}]
    j = W.submit(root, c, flaky_registry(tmp_path, "none"))
    if failure == "guard":
        from hive import experiment_compare as E
        monkeypatch.setattr(E, "_new_job", lambda: (lambda p: False, lambda: 1))
    else:
        launch = subprocess.Popen
        def unconfirmed(*args, **kwargs):
            p = launch(*args, **kwargs)
            wait = p.wait
            def lost_ack(*a, **kw):
                wait(*a, **kw)  # own test child actually exits; simulate missing confirmation
                raise subprocess.TimeoutExpired(p.args, 5)
            p.wait = lost_ack
            return p
        monkeypatch.setattr(subprocess, "Popen", unconfirmed)
    result = W.run_job(root, j["job_id"])
    assert result["state"] == "BLOCKED" and len(result["steps"][0]["attempts"]) == 1
    assert result["steps"][0]["attempts"][0]["state"] == "INTERRUPTED"
    s = Store(root)
    try: assert s.get(D.REC + result["disk_lease"])["state"] == "UNCERTAIN"
    finally: s.close()
