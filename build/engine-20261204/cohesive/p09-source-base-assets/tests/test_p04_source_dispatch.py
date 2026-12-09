"""P04: final-boundary evidence and atomic dispatch context, without live inference."""
import json

import pytest

import test_source_workflow as T
from hive import source_workflow as SW, side_tasks as ST, task_cli, work_orders as W
from hive.storage import Store


def promote_status(s, jid, suffix):
    child = ST.ask(s, jid, "Current status?", mode="status", intent_id="ask-" + suffix)
    result = child["result"]
    ST.promote(s, side_id=child["job_id"], task_id=jid, expected_revision=1,
               result={"ref": result["answer_ref"], "sha256": result["answer_sha256"]},
               intent_id="promote-" + suffix)
    return result["answer_ref"]


def test_final_source_boundary_promoted_evidence_rebuilds_packet(tmp_path, monkeypatch):
    root, contract, _ = T.make(tmp_path)
    job = SW.submit(root, contract)
    promoted = []

    def drain(s, **kw):
        rec = s.get(SW.JOB + job["job_id"])
        if "packet#1" in rec["steps"] and "propose#1" not in rec["steps"] and not promoted:
            promoted.append(promote_status(s, job["job_id"], "boundary"))

    monkeypatch.setattr(ST, "drain", drain)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try:
        result = SW.run_job(root, job["job_id"], stub_endpoint=stub.url, until="apply#1")
    finally:
        stub.close()
    assert result["state"] == "PAUSED" and stub.calls == 1
    assert len(result["superseded_steps"]) == 1
    receipt = result["steps"]["packet#1"]["receipt"]
    assert receipt["basis"] == {"requirement_revision": 1, "attached": 1}
    s = Store(root)
    try:
        assert promoted[0] in json.dumps(s.read_artifact(receipt["packet_ref"]))
        assert result["steps"]["propose#1"]["invocations"][-1]["dispatch_basis"] == receipt["basis"]
    finally:
        s.close()


def test_promotion_between_packet_read_and_dispatch_commit_prevents_send(tmp_path, monkeypatch):
    root, contract, _ = T.make(tmp_path)
    jid = SW.submit(root, contract)["job_id"]
    original = SW._mut
    seen = []

    def race(s, task, fn):
        if getattr(fn, "event_type", None) == "source.step_started" and not seen:
            other = Store(root)
            try:
                seen.append(promote_status(other, jid, "atomic"))
            finally:
                other.close()
        return original(s, task, fn)

    monkeypatch.setattr(SW, "_mut", race)
    s = Store(root)
    try:
        with pytest.raises(SW.Refence, match="context changed"):
            SW._step(s, jid, "propose#1", lambda op: pytest.fail("stale packet was sent"),
                     dispatch_basis={"requirement_revision": 1, "attached": 0})
        assert "propose#1" not in s.get(SW.JOB + jid)["steps"]
    finally:
        s.close()


def test_canonical_controls_do_not_replace_zero_revision(tmp_path):
    root, contract, _ = T.make(tmp_path)
    source = SW.submit(root, contract)
    work = W.submit(root, {"goal": "Audit", "input": contract["repository"]["path"],
                           "steps": [{"capability": "site.audit"}]})
    for module, jid in ((SW, source["job_id"]), (W, work["job_id"])):
        with pytest.raises(ValueError, match="stale|target moved"):
            module.control(root, jid, "pause", intent_id="zero", requirement_revision=0)
    with pytest.raises(ValueError, match="positive"):
        task_cli.check_request({"kind": "pause", "task_id": work["job_id"],
                                   "expected_revision": 0, "intent_id": "zero"})
