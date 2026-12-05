"""Final P01 recheck repros. Each test ASSERTS THE SUSPECTED DEFECT; after a fix it should fail/invert."""
import json
from pathlib import Path

from hive import disk_admission as DA, source_workflow as S, work_orders as W
from hive.storage import Store
from test_source_workflow import make
from test_work_orders import order, site


def _flaky_registry(tmp_path):
    # Ordinary tool failure: first body attempt exits 1 (no writer left: job object / killpg closes the tree), second attempt succeeds.
    (tmp_path / "tool.py").write_text('''import json,sys
from pathlib import Path
p=json.load(sys.stdin)
out=Path(p['artifact'])
if sys.argv[1]=='body':
    if not p['previous_attempt']:
        sys.exit(1)
    out.write_text('ready')
else:
    good=out.is_file() and out.read_text()=='ready'
    print(json.dumps({'ok':good,'discrepancy':'' if good else 'not ready','facts':{}}))
''', encoding="utf-8")
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"capabilities": {"handoff": {"file": "handoff.txt", "expect": "ready", "actions": {"write": ["{python}", "tool.py", "body"]},
                                                            "verify": ["{python}", "tool.py", "verify"], "can_revise": True, "repeat_safe": True}}}))
    return reg


def test_RA_workorder_ordinary_adapter_exit_is_fatal_and_strands_disk(tmp_path):
    root = tmp_path / "state"
    c = order(site(tmp_path / "input")); c["steps"] = [{"capability": "handoff"}]
    j = W.submit(root, c, _flaky_registry(tmp_path))
    r = W.run_job(root, j["job_id"])
    # Defect: the retry loop (3 attempts, previous_attempt/last_observation repair) no longer gets a second attempt.
    assert r["state"] == "BLOCKED" and "adapter exit 1" in r["blocker"]
    assert len(r["steps"][0]["attempts"]) == 1
    s = Store(root)
    try: assert s.get(DA.REC + r["disk_lease"])["state"] == "UNCERTAIN"
    finally: s.close()
    W.retry(root, j["job_id"], "tool fixed")
    again = W.run_job(root, j["job_id"])
    assert again["state"] == "BLOCKED" and "uncertain disk reservation" in again["blocker"]
    assert W.next_runnable(root) is None   # stranded until a manual disk-release


def test_RB_source_model_lease_refusal_strands_disk(tmp_path, monkeypatch):
    store, contract, _ = make(tmp_path)
    jid = S.submit(store, contract)["job_id"]
    def refused(*a, **k):  # exactly what _propose raises on RL.Refused: "nothing was sent to the model"
        raise S.Blocked("resource gate: live lease busy", "wait for the live lease to settle", "resource")
    monkeypatch.setattr(S, "_drive", refused)
    first = S.run_job(store, jid, stub_endpoint="http://127.0.0.1:1")
    assert first["state"] == "BLOCKED" and first["blocker"]["kind"] == "resource"
    monkeypatch.undo()
    again = S.run_job(store, jid, stub_endpoint="http://127.0.0.1:1")
    assert again["state"] == "BLOCKED" and again["blocker"]["kind"] == "disk" and "uncertain disk reservation" in again["blocker"]["reason"]
    assert S.next_runnable(store) is None


def test_RC_workorder_hidden_folder_walk_blocks_non_disk(tmp_path):
    root = tmp_path / "state"
    src = site(tmp_path / "input")
    hidden = src / ".git" / "objects"; hidden.mkdir(parents=True)
    for i in range(10001): (hidden / f"{i}").touch()   # excluded from manifest (hidden), counted by tree_bytes
    j = W.submit(root, order(src))
    r = W.run_job(root, j["job_id"])
    assert r["state"] == "BLOCKED" and "disk observation incomplete" in r["blocker"]
    assert not r.get("disk_wake") and W.next_runnable(root) is None
