"""Shared helpers for the B2 evidence tests: seed the source-workflow records (job, episode, delivery evidence) the learning lane is supposed to trust, and a fake central gateway."""
from hive import resource_leases as RL
from hive.storage import Store


def seed_job(root, job_id="sj-1", state="DELIVERED", outcome="VERIFIED", check_pass=True, behavior_pass=True, visual_required=False, visual=None,
             objective="repair broken reference resolver in site tool", files=("tools/resolve.py",), group="g1", repo="C:/r/site", diag_kind=None, episode=True):
    s = Store(root)
    try:
        c = {"schema": "hive-source-contract-v1", "objective": objective, "source_group": group, "repository": {"path": repo, "revision": "abc"}, "allowed_files": list(files),
             "regions": [{"file": files[0], "start": 1, "end": 5}], "behavior": [{"id": "b", "kind": "regex", "file": files[0], "pattern": "x"}],
             "checks": [{"name": "unit", "argv": ["python", "-m", "unittest"], "timeout_s": 60}], "limits": {"in": 4096, "out": 2048}}
        if visual_required:
            c["artifacts"] = {"visual": "REQUIRED: emulator screenshot of the changed screen"}
        cref = s.put_artifact(c)
        ev = s.put_artifact({"kind": "source_evidence", "job_id": job_id})
        chk = {"passed": check_pass, "checks": [{"name": "unit", "status": "PASS" if check_pass else "FAIL"}]}
        if not check_pass:
            chk["diagnostic"] = {"kind": diag_kind or "TEST_FAILURE", "summary": "unit failed"}
        steps = {"prepare": {"state": "DONE", "receipt": {}}, "behavior": {"state": "DONE", "receipt": {"passed": behavior_pass, "assertions": []}},
                 "check#1": {"state": "DONE", "receipt": chk}, "deliver": {"state": "DONE", "receipt": {"evidence_ref": ev}}}
        job = {"job_id": job_id, "state": state, "outcome": outcome, "contract_ref": cref, "steps": steps, "artifact_refs": {"evidence_ref": ev}, "skills": {"retrieved": [], "invoked": None}}
        if visual is not None:
            job["visual"] = visual
        s.set("source/job/" + job_id, job)
        s.set("source/jobs", s.get("source/jobs", []) + [job_id])
        if episode:
            s.set("source/episode/" + job_id, {"job_id": job_id, "campaign_id": "c5d-test", "source_group": group, "objective": objective, "source_revision": "abc", "repository": repo,
                                               "allowed_files": list(files), "checks": [{"name": "unit", "status": "PASS" if check_pass else "FAIL"}], "artifact_refs": {"evidence_ref": ev},
                                               "outcome": "VERIFIED" if outcome == "VERIFIED" else "FAILED", "provenance": {"workflow": "source_workflow", "contract_ref": cref}, "resource_usage": {}})
        return cref
    finally:
        s.close()


def fake_gateway(calls, text="{}", pin=300, pout=40, raise_after_reserve=None):
    """A stand-in for m2_model.source_call that behaves like it for accounting: reserve, then settle (or fail the way the real one can). Records every call."""
    def f(store_root, out_dir, messages, op_key, seed, in_limit=4096, out_limit=2048, timeout_s=240, stub_endpoint=None, backend=None):
        calls.append({"op_key": op_key, "in_limit": in_limit, "out_limit": out_limit, "timeout_s": timeout_s, "messages": messages, "stub": stub_endpoint})
        lease = RL.reserve(store_root, op_key, 100, out_limit, timeout_s)
        if raise_after_reserve:
            raise raise_after_reserve  # the gateway died after reserving and did not settle
        RL.settle(store_root, lease["rid"], pin, pout, 0.25, "ok")
        return {"content": text, "usage": {"prompt_tokens": pin, "completion_tokens": pout}, "status": "ok", "finish": "stop", "lease": lease["rid"], "active_s": 0.25, "outcome": "ok", "est_in": 100}
    return f
