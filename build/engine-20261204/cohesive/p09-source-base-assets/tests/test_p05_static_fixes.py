"""P05 independent static review findings 01-05 on REAL source jobs / work orders (git repo, Store, steps, bridge, fixture accounting).
T3 host callbacks are supplied as data. No T3, model, network or canonical Store."""
import argparse
import json
from pathlib import Path

import pytest

from hive import harness_adapter as HA
from hive import harness_bridge as B
from hive import side_tasks as ST
from hive import source_workflow as SW
from hive import task_cli
from hive import task_context as TC
from hive import task_control
from hive.storage import Store
from test_harness_controls import Job, _fence_reset  # noqa: F401  (autouse fence reset)
from test_p05_dispatch import TOOLS_RULE_1, pending_one, receipts, setup, w


def supply(J, p, text, thread):
    out = B.supply_host_result(J.store, p["invocation_id"], receipts(p["native_request_digest"], "codex", "gpt-6.1-sol", text, thread))
    assert out["accepted"], out
    return out


def workspace(J, p):
    s = Store(J.store)
    try: return Path(s.read_artifact(p["request_ref"])["source_request"]["base"]["workspace"])
    finally: s.close()


def ns(store, **kw):
    base = dict(value=None, file=None, expected_context_revision=None, expected_revision=None, intent_id=None, after=0, through=None, summary_file=None, seq=None)
    return argparse.Namespace(store=str(store), **dict(base, **kw))


# ---------------------------------------------------------------- 01: a saved DONE proposal is revalidated before its effects
def paused_after_propose(tmp_path, monkeypatch, text="title = Partial\nline2\nline3\n"):
    J, repo = setup(tmp_path, monkeypatch)
    J.run(); p1 = pending_one(J.store); work = workspace(J, p1)
    supply(J, p1, text, "th-1")
    j = J.run(until="apply#1")
    assert j["state"] == "PAUSED" and j["steps"]["propose#1"]["state"] == "DONE" and "apply#1" not in j["steps"]
    return J, repo, work, j["steps"]["propose#1"]["operation_id"], p1["invocation_id"], (work / "app.txt").read_bytes()


def test_steer_after_propose_supersedes_the_saved_proposal_instead_of_applying_it(tmp_path, monkeypatch):
    J, repo, work, op1, inv1, before = paused_after_propose(tmp_path, monkeypatch)
    ST.steer(J.store, J.jid, "Late correction: the title must be exactly 'title = New'.", expected_revision=1, intent_id="late-1")
    j = J.run()
    assert j["state"] == "PAUSED" and "apply#1" not in j["steps"] and (work / "app.txt").read_bytes() == before   # the r1 proposal never reached apply
    sup = {x["name"]: x for x in j["superseded_steps"]}
    assert sup["propose#1"]["step"]["operation_id"] == op1 and [i["invocation_id"] for i in sup["propose#1"]["step"]["invocations"]] == [inv1]
    assert sup["propose#1"]["reason"]["before"] == "apply#1" and "dispatch basis moved" in sup["propose#1"]["reason"]["problems"][0]
    assert B.status(J.store, inv1)["state"] == "RESULT_RECORDED"           # the completed host result is kept, never replayed
    j = J.run(); assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "host"
    p2 = pending_one(J.store)
    assert p2["operation_id"].endswith("/r2/propose#1") and p2["invocation_id"] != inv1 and "Late correction" in p2["host_request"]["brief"]
    supply(J, p2, "title = New\nline2\nline3\n", "th-2")
    j = J.run()
    assert j["state"] == "DELIVERED", j.get("blocker")
    assert j["steps"]["check#1"]["receipt"]["passed"] and j["steps"]["propose#1"]["operation_id"] == p2["operation_id"]
    # Rebuilding a proposal cannot erase the first native call from task cost.
    work_measure = TC.context_work(J.store, J.jid)
    assert work_measure["harness_invocations_with_observations"] == 2
    assert work_measure["invocations_without_observations"] == []
    assert len(work_measure["usage"]["native"]["counted"]) == 2


def test_same_revision_instruction_edit_after_propose_rebuilds_under_a_new_operation(tmp_path, monkeypatch):
    J, repo, work, op1, inv1, before = paused_after_propose(tmp_path, monkeypatch, "title = New\nline2\nline3\n")
    w(repo / "tools" / "AGENTS.md", TOOLS_RULE_1)                           # requirement revision unchanged
    j = J.run()
    assert j["state"] == "PAUSED" and j["requirement_revision"] == 1 and "apply#1" not in j["steps"] and (work / "app.txt").read_bytes() == before
    reason = {x["name"]: x for x in j["superseded_steps"]}["propose#1"]["reason"]
    assert any("instruction_fingerprint moved" in p for p in reason["problems"])
    j = J.run(); p2 = pending_one(J.store)
    assert p2["operation_id"].endswith("/r1.2/propose#1") and p2["operation_id"] != op1 and TOOLS_RULE_1 in p2["host_request"]["brief"]
    assert j["steps"]["propose#1"]["op_key"].endswith(":2")                # never the superseded op key
    supply(J, p2, "title = New\nline2\nline3\n", "th-2")
    assert J.run()["state"] == "DELIVERED"
    w(repo / "AGENTS.md", "# Root rules changed after delivery\n")
    s = Store(J.store)
    try:
        assert SW._attempt_stale(s, s.get(SW.JOB + J.jid), 1)                 # the delivered attempt's basis is now stale ...
        SW._mut(s, J.jid, lambda x: x.update(redelivery="repackage"))
        assert SW._guard_reuse(s, J.jid, 1, "deliver") is None              # ... yet repackaging it (redeliver) is not a new effect
        assert SW.producing_attempt(s.get(SW.JOB + J.jid)) == 1
    finally: s.close()


def test_applied_attempt_that_goes_stale_keeps_its_effect_and_is_never_checked_or_delivered(tmp_path, monkeypatch):
    J, repo = setup(tmp_path, monkeypatch)
    J.run(); p1 = pending_one(J.store); work = workspace(J, p1)
    supply(J, p1, "title = New\nline2\nline3\n", "th-1")
    j = J.run(until="check#1")
    assert j["steps"]["apply#1"]["state"] == "DONE" and "check#1" not in j["steps"]
    w(repo / "tools" / "AGENTS.md", TOOLS_RULE_1)
    j = J.run()
    assert j["state"] == "PAUSED" and "check#1" not in j["steps"] and j["steps"]["apply#1"]["stale"]["problems"]
    assert b"title = New" in (work / "app.txt").read_bytes()                # completed effect preserved, not replayed or undone
    j = J.run(); p2 = pending_one(J.store)
    assert p2["operation_id"].endswith("/r1/propose#2") and "STALE_BASIS" in p2["host_request"]["brief"] and TOOLS_RULE_1 in p2["host_request"]["brief"]
    assert "check#1" not in j["steps"] and "deliver" not in j["steps"]
    assert "STALE before" in TC.show(J.store, J.jid)["text"]


# ---------------------------------------------------------------- 04: installed compaction binds packet freshness; in-flight install refused
def test_compaction_installed_after_packet_rebuilds_it_and_audit_events_do_not(tmp_path, monkeypatch):
    J, repo = setup(tmp_path, monkeypatch)
    j = J.run(until="propose#1"); ref0 = j["steps"]["packet#1"]["receipt"]["packet_ref"]
    cand = TC.prepare_compaction(J.store, J.jid, summary_text="SUMMARY-X of the prefix")   # appends an evidence-only audit event
    j = J.run(until="propose#1")
    assert j["steps"]["packet#1"]["receipt"]["packet_ref"] == ref0 and not j.get("superseded_steps")   # no audit-event churn
    TC.install_compaction(J.store, J.jid, cand["candidate_ref"], intent_id="cmp-1")
    j = J.run(until="propose#1")
    assert TC.revision(j) == 1                                                # no operator context revision bump
    assert j["steps"]["packet#1"]["receipt"]["packet_ref"] != ref0 and [x["name"] for x in j["superseded_steps"]] == ["packet#1"]
    assert j["steps"]["packet#1"]["receipt"]["compaction"] == TC.compaction_identity(j) == {"candidate_ref": cand["candidate_ref"], "through_seq": cand["through_seq"]}
    j = J.run(); assert j["state"] == "BLOCKED" and "SUMMARY-X of the prefix" in pending_one(J.store)["host_request"]["brief"]
    late = TC.prepare_compaction(J.store, J.jid, summary_text="during the request")
    with pytest.raises(TC.Stale, match="request is in flight .*HOST_PENDING"):
        TC.install_compaction(J.store, J.jid, late["candidate_ref"], intent_id="cmp-2")
    s = Store(J.store)
    try:
        assert TC.in_flight(s, {"steps": {"propose#1": {"state": "STARTED"}}}) == ["propose#1 STARTED"]
        assert TC.compaction_identity(s.get(ST.parent_key(J.jid)))["candidate_ref"] == cand["candidate_ref"]
    finally: s.close()


# ---------------------------------------------------------------- 02: post-summary suffix keeps digest-bound payload refs; facade resolves them
def test_evidence_only_event_after_the_summary_is_retrievable_through_the_facade(tmp_path, monkeypatch):
    J, repo = setup(tmp_path, monkeypatch)
    cand = TC.prepare_compaction(J.store, J.jid, summary_text="prefix")
    TC.install_compaction(J.store, J.jid, cand["candidate_ref"], intent_id="cmp-1")
    s = Store(J.store)
    try: seq = s.record_evidence(J.jid, "task.new_observation", {"observation": "critical new detail 7f3a"}, event_id="obs-1")
    finally: s.close()
    shown = TC.show(J.store, J.jid)
    ev, = [e for e in shown["portable"]["compaction"]["suffix"] if e["seq"] == seq]
    assert ev["evidence_only"] and ev["event_id"] == "obs-1" and ev["refs"]["evidence_ref"] in shown["text"]
    out = task_cli.dispatch(ns(J.store, task_command="context", action="payload", task=J.jid, seq=seq))   # CLI facade, fresh Store
    assert out["payload"] == {"observation": "critical new detail 7f3a"} and out["role"] == "evidence_ref" and out["sha256"] == ev["refs"]["evidence_ref"][10:74]
    assert task_control.context_payload(J.store, J.jid, seq)["payload"]["observation"] == "critical new detail 7f3a"
    with pytest.raises(ValueError, match="names no ref"):
        task_control.context_payload(J.store, J.jid, seq, cand["candidate_ref"])   # only refs the event names
    assert any("context payload" in r for r in shown["portable"]["retrieval"])


# ---------------------------------------------------------------- 03: native counters: absent / partial / explicit zero / invalid survive to observations
def native_obs(lines):
    ev = HA.parse_events("\n".join(json.dumps(x) for x in lines))
    usage = HA.native_usage(ev, {"in": 20, "out": 4, "coverage": "complete"})
    gw, nat = TC.usage_observations({"invocation_id": "inv-1", "route": "opencode-local", "ha_result": {"usage": usage}})
    assert nat["added_to_gateway"] is False and gw["fields"]["input_total"] == 20   # native never added to gateway
    return ev, usage, nat


def step(**tokens): return {"type": "step_finish", "sessionID": "ses_1", "part": {"tokens": tokens}}


def test_native_counter_presence_is_preserved_from_parser_to_observation():
    ev, usage, nat = native_obs([step(input=10, output=2)])                                   # absent cache/reasoning
    assert ev["native_tokens"] == {"in": 10, "out": 2, "reasoning": None, "cache_read": None, "cache_write": None}
    assert nat["fields"]["fresh_input"] == 10 and {nat["presence"][f] for f in ("cache_read", "cache_write", "reasoning")} == {"absent"}
    assert usage["native_vs_gateway"]["in_delta"] is None and usage["harness_native"]["coverage"]["cache_read"] == "absent"
    ev, usage, nat = native_obs([step(input=5, output=1), step(output=1)])                    # input missing from one step
    assert ev["native_tokens"]["in"] is None and ev["native_coverage"]["in"] == "partial" and nat["fields"]["fresh_input"] is None and ev["native_tokens"]["out"] == 2
    ev, usage, nat = native_obs([step(input=7, output=0, reasoning=0, cache={"read": 0, "write": 0})])   # explicit zero is a measurement
    assert nat["fields"]["cache_read"] == 0 and nat["presence"]["cache_read"] == "reported" and nat["fields"]["reasoning"] == 0 and usage["native_vs_gateway"]["in_delta"] == -13
    ev, usage, nat = native_obs([step(input=-3, output="two", cache={"read": 1.5})])            # invalid never coerced
    assert ev["native_coverage"]["in"] == ev["native_coverage"]["out"] == ev["native_coverage"]["cache_read"] == "invalid"
    assert nat["presence"]["fresh_input"] == "invalid" and nat["fields"]["fresh_input"] is None and nat["fields"]["output"] is None
    assert ev["native_steps"] == [{"input": -3, "output": "two", "cache": {"read": 1.5}}]
    ev, usage, nat = native_obs([])                                                           # no step at all
    assert set(ev["native_tokens"].values()) == {None} and nat["fields"]["output"] is None


# ---------------------------------------------------------------- 05: delivery and list-shaped work-order provenance after Store reopen, via the public facade
def test_delivery_artifact_resolves_its_producing_attempt_after_reopen(tmp_path, monkeypatch):
    J = Job(tmp_path, monkeypatch)
    j = J.run(); assert j["state"] == "DELIVERED", j.get("blocker")
    d = j["steps"]["deliver"]["receipt"]
    assert d["attempt"] == 1
    s = Store(J.store)
    try: files = s.read_artifact(d["manifest_ref"])["files"]
    finally: s.close()
    for ref in (d["manifest_ref"], d["evidence_ref"], files["change.patch"]):
        prov = task_cli.dispatch(ns(J.store, task_command="provenance", task=J.jid, artifact=ref))   # reopened Store, CLI facade
        p, = prov["artifact"]["producers"]
        assert p["step"] == "deliver" and p["attempt"] == 1 and p["input_packet_ref"] == j["steps"]["packet#1"]["receipt"]["packet_ref"]
        assert p["proposal_reply_ref"] == j["steps"]["propose#1"]["receipt"]["reply_ref"] and p["check_receipt"]["passed"] is True
        assert p["proposal_operation_id"] == j["steps"]["propose#1"]["operation_id"] and p["proposal_invocations"] == J.invs() and p["apply_receipt"]["rejected"] is False
        assert p["route"]["observed"]["provider"] == "lmstudio"


def test_work_order_artifact_resolves_attempt_request_check_and_route_after_reopen(tmp_path, monkeypatch):
    from hive import disk_admission as disk
    from hive import work_orders as W
    from test_work_orders import order, site
    monkeypatch.setattr(disk, "free_bytes", lambda path: 8 << 30)
    root, source = tmp_path / "state", site(tmp_path / "input")
    jid = W.submit(root, order(source))["job_id"]
    done = W.run_job(root, jid); assert done["state"] == "VERIFIED", done.get("blocker")
    st = done["steps"][1]; att = st["attempts"][-1]
    zp = Path(st["accepted"])
    surface = task_cli.Surface(root)                                         # public surface over a freshly opened Store
    for ref in (zp.as_posix(), st["output_manifest"][zp.name], att["request_ref"]):
        prov = surface.provenance(jid, ref)
        p, = prov["artifact"]["producers"]
        assert p["step"] == "step-2" and p["attempt"] == len(st["attempts"]) and p["accepted"] and p["operation_id"] == att["operation_id"] and p["invocation_id"] == att["invocation_id"]
        assert p["request_ref"] == att["request_ref"] and p["input_digest"] == att["input_digest"] and p["input_digest_verified"] is True
        assert p["input_root"] == str(source) and p["definition_ref"] == done["definition_ref"] and p["compiled_dispatch"]["task_id"] == jid and p["gate"]["eligible"] is True
        assert p["check"]["ok"] is True and p["check"]["observation_ref"] == att["observation_ref"] and p["route"]["action"] == att["action"] and p["output_manifest"] == st["output_manifest"]
    assert len(prov["dispatches"]) == sum(len(x["attempts"]) for x in done["steps"]) and all(x["input_digest_verified"] for x in prov["dispatches"])
    assert task_control.provenance(root, jid, "f" * 64)["artifact"]["found"] is False
