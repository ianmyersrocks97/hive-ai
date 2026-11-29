"""B3/B5 focused checks: capture -> retrieve -> execute (fresh process) -> failure -> bounded improvement -> verify -> promote. Fakes only stand in for the source executor and the lease."""
import json
import subprocess
import sys
from pathlib import Path

import pytest


from hive import executable_skills as ES
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]


def ep(job="j1", obj="repair broken reference resolver in site tool", files=("tools/resolve.py", "tests/test_resolve.py"), outcome="VERIFIED", **kw):
    d = {"job_id": job, "campaign_id": "c5d-test", "source_group": "g1", "objective": obj, "source_revision": "abc123", "repository": "C:/repos/site", "allowed_files": list(files),
         "checks": ["python -m unittest tests.test_resolve"], "artifact_refs": ["artifacts/" + "a" * 64 + ".json"], "outcome": outcome,
         "provenance": {"executor": "source_workflow", "data_kind": "synthetic"}, "resource_usage": {"in_tokens": 1000, "out_tokens": 200}}
    d.update(kw)
    return d


def contract(**kw):
    c = {"objective": "repair the reference resolver tool for site links", "repository": "C:/repos/site", "allowed_files": ["tools/links.py"], "source_revision": "def456", "source_group": "g2"}
    c.update(kw)
    return c


class Lease:
    def __init__(self, fail=False): self.calls, self.fail = [], fail

    def reserve(self, root, key, i, o, t, category="local_inference"):
        if self.fail:
            raise RuntimeError("LOCAL_RESOURCE_LIMIT: envelope exhausted")
        self.calls.append(("reserve", key, i, o))
        return {"rid": "r1"}

    def settle(self, root, rid, i, o, secs, outcome): self.calls.append(("settle", rid, i, o, outcome))


def fake_ok(store_root, spec):
    return "job-x", {"state": "DELIVERED", "outcome": "VERIFIED", "episode": ep(job="j-skill-run", obj=spec["objective"], files=spec["allowed_files"], source_revision=spec["repository"]["revision"],
                                                                         provenance={"invoked_skill": spec["invoked_skill_id"], "executor": "source_workflow", "data_kind": "synthetic"})}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.storage")  # a dispatcher is injected; the real module's presence is checked in the integration run
    return str(tmp_path / "store")


def test_capture_refuses_unverified_unchecked_and_bootstrap(root):
    assert ES.capture_episode(root, ep(outcome="FAILED"))["state"] == "REFUSED"
    assert ES.capture_episode(root, ep(checks=[]))["state"] == "REFUSED"
    assert ES.capture_episode(root, ep(provenance={"bootstrap": True}))["state"] == "REFUSED"
    assert ES.list_skills(root) == []


def test_capture_generalises_not_replays_and_is_idempotent(root):
    r = ES.capture_episode(root, ep())
    assert r["state"] == "CAPTURED" and r["version"] == 1
    doc, rec = ES.get_skill(root, r["skill_id"])
    assert doc["entrypoint"]["kind"] == "source_job" and "patch" not in json.dumps(doc).lower()
    assert doc["required_versions"]["python"] and doc["rollback"] == {"to_version": None} and doc["provenance"]["episode_job_id"] == "j1"
    assert ES.capture_episode(root, ep())["state"] == "ALREADY_CAPTURED"
    assert ES.capture_episode(root, ep(job="j2"))["state"] == "EVIDENCE_ADDED"


def test_retrieve_caps_three_and_declines_route_to_normal_executor(root):
    for i, obj in enumerate(["repair broken reference resolver", "render gallery thumbnails images", "sync calendar feeds parser", "migrate database schema tables", "compress audio waveform files"]):
        ES.capture_episode(root, ep(job=f"j{i}", obj=obj, files=("a/x.py",)))
    out = ES.retrieve_report(root, contract(), limit=10)
    assert len(out["candidates"]) <= 3 and out["considered"] == 5
    ready = ES.retrieve_skills(root, contract(), limit=10)
    assert isinstance(ready, list) and 1 <= len(ready) <= 3 and all(r["ready"] and r["skill_id"] for r in ready)  # the list form the source workflow consumes
    top = out["candidates"][0]
    assert top["applicable"] and len(top["prerequisites"]) <= 3
    far = ES.retrieve_report(root, contract(objective="paint murals on walls", allowed_files=["a/x.rs"]))
    assert far["state"] == "DECLINED" and far["route"] == "normal_executor" and ES.retrieve_skills(root, contract(objective="paint murals on walls", allowed_files=["a/x.rs"])) == []
    assert ES.retrieve_report(root, {"objective": ""})["state"] == "INVALID_CONTRACT"
    a_form = {"schema": "hive-source-contract-v1", "objective": "repair reference resolver", "source_group": "g", "repository": {"path": "C:/repos/site", "revision": "r1"}, "allowed_files": ["a/x.py"]}
    assert ES.retrieve_skills(root, a_form)  # the source-workflow contract shape is accepted as is


def test_execute_dispatches_generalised_job_with_current_contract_and_captures(root):
    s = Store(root)
    cref = s.put_artifact({"checks": [{"name": "unit", "argv": ["python", "-m", "unittest"], "timeout_s": 60}], "limits": {"in": 4096, "out": 2048}, "behavior": [{"id": "first-patch-only", "pattern": "x"}]})
    s.close()
    sid = ES.capture_episode(root, ep(checks=[{"name": "unit", "status": "PASS"}], provenance={"executor": "source_workflow", "contract_ref": cref, "data_kind": "synthetic"}))["skill_id"]
    doc, _ = ES.get_skill(root, sid)
    assert doc["check_specs"][0]["argv"][0] == "python" and doc["limits"]["in"] == 4096 and doc["worked_example"]["behavior_ids"] == ["first-patch-only"] and doc["checks"] == ["unit"]
    seen = {}

    def disp(r, spec):
        seen.update(spec)
        return fake_ok(r, spec)
    out = ES.execute_skill(root, sid, contract(), dispatch=disp)
    assert out["state"] == "VERIFIED" and out["capture"]["state"] == "EVIDENCE_ADDED"
    assert seen["objective"] == contract()["objective"] and seen["allowed_files"] == ["tools/links.py"] and seen["repository"]["revision"] == "def456" and seen["invoked_skill_id"] == sid
    assert seen["checks"] == doc["check_specs"] and seen["behavior"] == []  # the retained procedure's checks, never the first patch or its behaviour assertions
    s = Store(root)
    inv = s.get(ES.K_INV + out["inv_id"])
    s.close()
    assert inv["state"] == "VERIFIED" and inv["data_kind"] == "synthetic" and inv["grounded"] is False  # a dispatcher dict is never grounding
    assert ES.execute_skill(root, sid, contract(operation_key=out["inv_id"]), dispatch=disp)["replay"] is True
    nr = ES.execute_skill(root, sid, contract(operation_key="needs-regions"))  # no dispatcher: the real source contract needs regions
    assert nr["state"] == "NEEDS_INPUT" and "regions" in nr["reason"] and nr["route"] == "normal_executor"


def test_execute_decline_and_unavailable_executor_never_blame_the_skill(root):
    sid = ES.capture_episode(root, ep())["skill_id"]
    d = ES.execute_skill(root, sid, contract(objective="paint murals", allowed_files=["x.rs"]), dispatch=fake_ok)
    assert d["state"] == "DECLINED" and d["route"] == "normal_executor"

    def boom(r, s): raise ES.ExecutorUnavailable("no workflow")
    u = ES.execute_skill(root, sid, contract(), dispatch=boom)
    assert u["state"] == "EXECUTOR_UNAVAILABLE" and u["failure_class"] == "TOOL" and u["route"] == "normal_executor"
    assert ES.improvements(root) == []


FRESH = r"""
import json, sys
sys.path.insert(0, sys.argv[2])
from hive import executable_skills as E
E.EXECUTOR_MODULE = 'hive.storage'
c = json.loads(sys.argv[3])
r = E.retrieve_report(sys.argv[1], c)
def disp(root, spec):
    return 'job-f', {'state': 'DELIVERED', 'outcome': 'VERIFIED', 'episode': {'job_id': 'jf', 'objective': spec['objective'], 'repository': spec['repository']['path'], 'allowed_files': spec['allowed_files'],
                     'outcome': 'VERIFIED', 'checks': [{'name': 'unit', 'status': 'PASS'}], 'source_revision': 'r', 'provenance': {'g': 1, 'data_kind': 'synthetic', 'invoked_skill': spec['invoked_skill_id']}, 'artifact_refs': {}}}
o = E.execute_skill(sys.argv[1], r['candidates'][0]['skill_id'], c, dispatch=disp)
print(json.dumps([r['state'], o['state'], o['skill_id']]))
"""


def test_fresh_process_retrieves_and_executes_retained_skill(root):
    sid = ES.capture_episode(root, ep())["skill_id"]
    p = subprocess.run([sys.executable, "-I", "-c", FRESH, root, str(ROOT / "src"), json.dumps(contract())], capture_output=True, text=True, cwd=ROOT)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["CANDIDATES", "VERIFIED", sid]


def failing(sid, cls="CHECK_FAILED", **kw):
    return ep(job="jf1", outcome="FAILED", failure_class=cls, provenance={"skill_id": sid, "data_kind": "synthetic"}, diagnostics={"contract_features": {"keywords": ["links"], "extensions": [".py"]}},
              remaining_failures=["links with fragments"], achieved="plain links resolve", **kw)


def test_infrastructure_failures_are_not_skill_improvements(root):
    sid = ES.capture_episode(root, ep())["skill_id"]
    for cls in ("TIMEOUT", "PREPARATION", "CHECKER", "TOOL"):
        r = ES.record_failure(root, failing(sid, cls))
        assert r["state"] == "INFRASTRUCTURE_FAILURE" and r["improvement"] is None
    assert ES.improvements(root) == []


def test_failure_queues_one_bounded_job_candidate_stays_separate_and_no_auto_promote(root):
    sid = ES.capture_episode(root, ep())["skill_id"]
    r = ES.record_failure(root, failing(sid))
    assert r["state"] == "IMPROVEMENT_QUEUED"
    assert ES.record_failure(root, failing(sid))["improvement_id"] == r["improvement_id"] and len(ES.improvements(root)) == 1  # one job per episode
    imp = ES.improvements(root)[0]
    assert imp["bounds"]["max_ops"] == ES.MAX_DELTA_OPS and imp["remaining_failures"] == ["links with fragments"] and imp["parent_version"] == 1
    # lease refusal leaves the job resumable and spends nothing
    blocked = ES.run_improvement(root, r["improvement_id"], lease=(Lease(True).reserve, Lease().settle), propose=lambda m, t: ("{}", {"in": 0, "out": 0}))
    assert blocked["status"] == "RETRY_READY" and blocked["continuation"]["blocked_on"] == "resource_lease"
    lease = Lease()
    big = '{"ops":[' + ",".join(['{"op":"keyword.add","value":"k%d"}' % i for i in range(9)]) + "]}"
    done = ES.run_improvement(root, r["improvement_id"], lease=(lease.reserve, lease.settle), propose=lambda m, t: (big, {"in": 900, "out": 80}))
    assert done["status"] == "CANDIDATE" and len(done["delta"]["ops"]) == ES.MAX_DELTA_OPS and done["delta"]["generator"] == ES.LOCAL_MODEL
    assert lease.calls[0][0] == "reserve" and lease.calls[1][:4] == ("settle", "r1", 900, 80)
    doc, rec = ES.get_skill(root, sid)
    assert rec["active_version"] == 1 and rec["candidates"][0]["version"] == 2 and doc["version"] == 1  # active untouched
    with pytest.raises(ES.SkillRefused):
        ES.promote_candidate(root, r["improvement_id"])
    s = Store(root)
    assert s.get_job(done["job_id"])["state"] == "BLOCKED"
    s.close()


def test_diagnostic_fallback_delta_then_verified_promotion_and_rollback(root):
    sid = ES.capture_episode(root, ep())["skill_id"]
    ES.capture_episode(root, ep(job="j9", obj="repair reference resolver tool", files=("tools/other.py",)))
    imp_id = ES.record_failure(root, failing(sid))["improvement_id"]
    lease = Lease()

    def dead(m, t): raise OSError("model down")
    done = ES.run_improvement(root, imp_id, lease=(lease.reserve, lease.settle), propose=dead)
    assert done["status"] == "CANDIDATE" and done["delta"]["generator"] == "deterministic_diagnostic" and done["delta"]["ops"][0]["op"] == "decline.add"
    res = ES.verify_candidate(root, imp_id, dispatch=fake_ok)
    assert res["status"] == "VERIFIED", res
    with pytest.raises(ES.SkillRefused):  # a verification that rested on a caller-supplied dispatcher is not grounded: no promotion without the explicit test flag
        ES.promote_candidate(root, imp_id)
    out = ES.promote_candidate(root, imp_id, allow_synthetic=True)
    assert out == {"skill_id": sid, "active_version": 2, "rollback_to": 1}
    assert next(c for c in ES.retrieve_report(root, contract())["candidates"] if c["skill_id"] == sid)["decline"] == done["delta"]["ops"][0]["id"]  # the learned decline is live
    assert ES.rollback_skill(root, sid)["active_version"] == 1


def test_checker_change_is_never_promoted_here(root):
    sid = ES.capture_episode(root, ep())["skill_id"]
    imp_id = ES.record_failure(root, failing(sid))["improvement_id"]
    ES.run_improvement(root, imp_id, lease=(Lease().reserve, Lease().settle), propose=lambda m, t: ('{"ops":[{"op":"keyword.add","value":"z"}]}', {"in": 1, "out": 1}))
    s = Store(root)
    rec = s.get(ES.K_REC + sid)
    c = rec["candidates"][0]
    doc = s.read_artifact(c["ref"])
    doc["checks"] = doc["checks"] + ["extra check"]
    c["ref"] = s.put_artifact(doc)
    imp = s.get(ES.K_IMP + imp_id)
    imp["candidate"]["ref"] = c["ref"]
    s.set(ES.K_IMP + imp_id, imp)
    s.set(ES.K_REC + sid, rec)
    s.close()
    v = ES.verify_candidate(root, imp_id, dispatch=fake_ok)
    assert v["status"] == "AWAITING_CHECK" and v["checker_changed"]
    with pytest.raises(ES.SkillRefused):
        ES.promote_candidate(root, imp_id)
