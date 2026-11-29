"""Learning lane x runtime lane: a real source-workflow job (real git repo, real check command, loopback model stub) is captured into a skill, then a SECOND job in a fresh Python process
retrieves and invokes the retained procedure through the same executor. Failure path: a failing invoked skill queues one bounded improvement."""
import json
import subprocess
import sys
from pathlib import Path

import pytest


from hive import executable_skills as ES
from hive import maintenance as MT
from hive import resource_leases as RL
from hive import source_workflow as SW
from hive.storage import Store
from test_source_workflow import Stub, edit, make

ROOT = Path(__file__).resolve().parents[1]

FRESH = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hive import executable_skills as E
store, c = sys.argv[2], json.loads(sys.argv[3])
ready = E.retrieve_skills(store, c, limit=3)
out = E.execute_skill(store, ready[0]["skill_id"], dict(c, _stub_endpoint=sys.argv[4]))
print(json.dumps({"retrieved": [r["skill_id"] for r in ready], "state": out["state"], "job": out.get("job_id"), "skill": out["skill_id"]}))
"""


def second_contract(tmp_path, base):
    (tmp_path / "b").mkdir()
    _, c2, _ = make(tmp_path / "b")
    c2 = dict(c2, objective="Rename the title to Newer", source_group="test-layout-2")
    c2["checks"] = base["checks"][:0] + [dict(k, argv=[sys.executable, "-c", "import sys;sys.exit(0 if 'title = Newer' in open('app.txt').read().splitlines() else 1)"]) for k in base["checks"]]
    c2["behavior"] = [{"id": "renamed", "kind": "regex", "file": "app.txt", "pattern": "title = Newer"}]
    return c2


def test_capture_from_a_real_job_then_a_fresh_process_invokes_the_retained_procedure(tmp_path):
    store, c1, _ = make(tmp_path)
    ES.mark_fixture_store(store, "integration test: loopback stub model")  # a direct run_job stub run is otherwise indistinguishable from real work
    stub = Stub([edit("title = Old", "title = New"), edit("title = Old", "title = Newer")])
    try:
        j1 = SW.submit(store, c1)
        j1 = SW.run_job(store, j1["job_id"], stub_endpoint=stub.url)
        assert j1["state"] == "DELIVERED" and j1["outcome"] == "VERIFIED" and j1["capture"]["state"] == "CAPTURED"
        sid = j1["capture"]["skill_id"]
        doc, rec = ES.get_skill(store, sid)
        assert doc["check_specs"] and doc["check_specs"][0]["name"] == "assert-title" and doc["worked_example"]["behavior_ids"] == ["renamed", "old-gone"] and rec["stats"]["verified"] == 1
        assert not any("title = New" in json.dumps(v) for v in (doc["applicability"], doc["entrypoint"], doc["check_specs"][0]["argv"][:1]))  # the patch is not retained as the procedure
        c2 = second_contract(tmp_path, c1)
        p = subprocess.run([sys.executable, "-I", "-c", FRESH, str(ROOT / "src"), str(store), json.dumps(c2), stub.url], capture_output=True, text=True, cwd=ROOT, timeout=170)
        assert p.returncode == 0, p.stderr[-1500:]
        out = json.loads(p.stdout.strip().splitlines()[-1])
        assert out["retrieved"] == [sid] and out["state"] == "VERIFIED" and out["skill"] == sid
        j2 = SW.get_job(store, out["job"])
        assert j2["outcome"] == "VERIFIED" and j2["skills"]["invoked"] == sid and sid in j2["skills"]["retrieved"]
        assert j2["skills"]["invoked"] and j2["job_id"] != j1["job_id"]
        _, rec2 = ES.get_skill(store, sid)
        assert rec2["stats"]["verified"] == 2 and len(rec2["evidence"]) == 2 and rec2["evidence"][-1]["via_skill"] is True
        s = Store(store)
        try:
            inv = [s.get(r[0]) for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (ES.K_INV + "%",)).fetchall()]
        finally:
            s.close()
        assert len(inv) == 1 and inv[0]["state"] == "VERIFIED" and inv[0]["grounded"] and inv[0]["job_id"] == j2["job_id"] and inv[0]["data_kind"] == "stub"  # grounded in the real job record, labelled stub
    finally:
        stub.close()


def test_a_failing_invoked_skill_queues_one_bounded_improvement_and_infra_does_not(tmp_path):
    store, c1, _ = make(tmp_path)
    ES.mark_fixture_store(store, "integration test: loopback stub model")
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j1 = SW.run_job(store, SW.submit(store, c1)["job_id"], stub_endpoint=stub.url)
        sid = j1["capture"]["skill_id"]
        c2 = second_contract(tmp_path, c1)
        c2["limits"] = dict(c2["limits"], max_repairs=0)
        stub.replies[:] = [edit("title = Old", "title = Wrong")]  # applies cleanly but the project check fails
        out = ES.execute_skill(store, sid, dict(c2, _stub_endpoint=stub.url))
        assert out["state"] == "FAILED" and out["failure_class"] == "CHECK_FAILED" and out["capture"]["state"] == "IMPROVEMENT_QUEUED"
        imps = ES.improvements(store)
        assert len(imps) == 1 and imps[0]["failure_class"] == "CHECK_FAILED" and imps[0]["parent_version"] == 1 and imps[0]["remaining_failures"]
        assert "CHECK_FAILED" in str(imps[0]["diagnostics"])
        done = ES.run_improvement(store, imps[0]["imp_id"], propose=lambda m, t: ('{"ops":[{"op":"keyword.add","value":"newer"}]}', {"in": 400, "out": 30}))
        assert done["status"] == "CANDIDATE" and done["resource_delta"] == {"in_tokens": 400, "out_tokens": 30}
        assert RL.status(store)["settled"]["calls"] >= 1
        assert ES.get_skill(store, sid)[1]["active_version"] == 1  # the candidate never replaced the qualified version
    finally:
        stub.close()
