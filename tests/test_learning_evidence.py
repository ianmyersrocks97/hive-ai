"""B2 corrective checks: every one of these failed (or could not be expressed) against the first B implementation.
1 central gateway + accounting, 2 provenance/grounding/declines/shadow receipts, 3 (demo script lives in test_learning_demo_safety), 4 visual gate + bounded training, 5 safe cleanup."""
import os
import random
import time

import pytest


from b2_support import fake_gateway, seed_job
from hive import executable_skills as ES
from hive import maintenance as MT
from hive import resource_leases as RL
from hive import skill_specialist as SS
from hive.storage import Store

OBJ = "repair broken reference resolver in site tool"
MSG = [{"role": "user", "content": "hi"}]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.storage")
    return str(tmp_path / "store")


def forged(job="sj-forged", **kw):
    d = {"job_id": job, "objective": OBJ, "repository": "C:/r/site", "allowed_files": ["tools/resolve.py"], "outcome": "VERIFIED", "checks": [{"name": "unit", "status": "PASS"}],
         "source_revision": "abc", "artifact_refs": ["a"], "provenance": {"workflow": "source_workflow"}}
    d.update(kw)
    return d


def con(**kw):
    c = {"objective": OBJ, "repository": "C:/r/site", "allowed_files": ["tools/resolve.py"], "source_revision": "abc", "source_group": "g2", "regions": [{"file": "tools/resolve.py", "start": 1, "end": 5}]}
    c.update(kw)
    return c


def settled(root): return RL.status(root)["settled"]["calls"]


def test_compile_failure_is_not_hidden_by_a_required_visual_review(root):
    seed_job(root, "sj-compile", state="FAILED", outcome="FAILED", check_pass=False,
             visual_required=True, episode=False)
    assert ES.grounded_episode(root, "sj-compile")["state"] == "NOT_VERIFIED"
    assert ES.grounded_failure(root, "sj-compile")["ok"]


# ======================================================================= 1. one central path for live inference
def test_no_direct_http_path_remains_in_the_learning_lane():
    for m in (ES, SS):
        assert "urllib" not in open(m.__file__, encoding="utf-8").read()
    assert not hasattr(ES, "LOOPBACK_ENDPOINT")


def test_local_call_goes_through_source_call_with_role_limits_and_no_second_lease(root, monkeypatch):
    calls = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(calls, '{"ops":[]}', 321, 45))
    before = settled(root)
    r = ES.local_call(root, "k1", MSG, "curator", 60)
    assert r["state"] == "DONE" and (calls[0]["in_limit"], calls[0]["out_limit"]) == (3072, 1024) and settled(root) == before + 1  # exactly one lease, owned by the gateway
    s = Store(root)
    assert s.read_artifact(r["messages_ref"])["messages"] == MSG  # the actual assembled messages are stored
    s.close()
    again = ES.local_call(root, "k1", MSG, "curator", 60)
    assert again["reused"] and len(calls) == 1 and settled(root) == before + 1  # a settled operation key is answered from the store, never re-dispatched
    ES.local_call(root, "k2", MSG, "training_planner", 60)
    assert (calls[1]["in_limit"], calls[1]["out_limit"]) == (2048, 1024)
    ES.local_call(root, "k3", MSG, "executor", 60)
    assert (calls[2]["in_limit"], calls[2]["out_limit"]) == (4096, 2048)
    with pytest.raises(ValueError):
        ES.local_call(root, "k4", MSG, "curator", float("nan"))


def test_oversized_prompt_is_refused_before_sending_not_truncated(root, monkeypatch):
    calls = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(calls))
    before = settled(root)
    r = ES.local_call(root, "big", [{"role": "user", "content": "x" * 30000}], "curator", 60)
    assert r["state"] == "TOO_LARGE" and calls == [] and settled(root) == before and "not truncated" in r["why"]


def test_unfinished_operations_are_reconciled_never_redispatched_and_never_booked_as_zero(root, monkeypatch):
    calls = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(calls))
    # owner died after reserving (possible send): charged in full, no second dispatch
    lease = RL.reserve(root, "dead", 100, 1024, 60)
    s = Store(root)
    l = s.get(RL.FX.LEASE + lease["rid"]); l["pid"] = 4000000; l["token"] = None; s.set(RL.FX.LEASE + lease["rid"], l)
    s.close()
    r = ES.local_call(root, "dead", MSG, "curator", 60)
    assert r["state"] == "RECONCILED_NO_RESULT" and calls == [] and r["charged"] == {"in": 100, "out": 1024, "active_s": 60.0}
    assert ES.local_call(root, "dead", MSG, "curator", 60)["reused"] and calls == []
    # settled lease but no stored result (crash between settle and write): reconcile, do not re-send
    half = RL.reserve(root, "half", 10, 10, 10)
    RL.settle(root, half["rid"], 7, 3, 0.1, "ok")
    r = ES.local_call(root, "half", MSG, "curator", 60)
    assert r["state"] == "RECONCILED_NO_RESULT" and calls == [] and r["charged"]["in"] == 7  # already settled once: reported, not re-sent, not charged again
    # a live lease of this operation: reported in flight, not dispatched
    RL.reserve(root, "live", 100, 1024, 60)
    assert ES.local_call(root, "live", MSG, "curator", 60)["state"] == "INFLIGHT" and calls == []


def test_a_gateway_that_dies_after_reserving_is_charged_in_full(root, monkeypatch):
    calls = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(calls, raise_after_reserve=RuntimeError("socket died after send")))
    r = ES.local_call(root, "boom", MSG, "curator", 60)
    assert r["state"] == "FAILED" and "socket died" in r["error"]
    lease = RL.operation(root, "boom")
    assert lease["state"] == "SETTLED" and lease["outcome"] == "unknown" and lease["settled_usage"]["out"] == 1024  # not settled as 0 tokens
    assert ES.local_call(root, "boom", MSG, "curator", 60)["reused"] and len(calls) == 1


def test_gate_refusal_sends_nothing_and_is_not_swallowed(root, monkeypatch):
    def refuse(*a, **k): raise RL.Refused("envelope exhausted")
    monkeypatch.setattr("hive.m2_model.source_call", refuse)
    with pytest.raises(RL.Refused):
        ES.local_call(root, "nope", MSG, "curator", 60)


def make_failed_skill(root):
    sid = ES.capture_episode(root, forged("j-cap", provenance={"data_kind": "synthetic"}))["skill_id"]
    ep = forged("j-bad", outcome="FAILED", failure_class="CHECK_FAILED", provenance={"skill_id": sid, "data_kind": "synthetic"}, diagnostics={"contract_features": {"keywords": ["links"], "extensions": [".py"]}},
                remaining_failures=["x"])
    return sid, ES.record_failure(root, ep)["improvement_id"]


def test_run_improvement_uses_the_gateway_once_with_curator_limits(root, monkeypatch):
    calls = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(calls, '{"ops":[{"op":"keyword.add","value":"fragment"}]}', 321, 45))
    sid, imp_id = make_failed_skill(root)
    before = settled(root)
    done = ES.run_improvement(root, imp_id)
    assert done["status"] == "CANDIDATE" and len(calls) == 1 and (calls[0]["in_limit"], calls[0]["out_limit"]) == (3072, 1024) and settled(root) == before + 1
    assert done["resource_delta"]["in_tokens"] == 321 and done["resource_delta"]["lease"] and done["delta"]["generator"] == ES.LOCAL_MODEL
    assert ES.run_improvement(root, imp_id)["status"] == "CANDIDATE" and len(calls) == 1  # a repeated operation id reconciles, it does not dispatch again


def test_run_improvement_gate_refusal_requeues_and_gateway_failure_falls_back_labelled(root, monkeypatch):
    sid, imp_id = make_failed_skill(root)
    def refuse(*a, **k): raise RL.Refused("envelope exhausted")
    monkeypatch.setattr("hive.m2_model.source_call", refuse)
    assert ES.run_improvement(root, imp_id)["status"] == "RETRY_READY"
    calls = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(calls, raise_after_reserve=RuntimeError("model down")))
    done = ES.run_improvement(root, imp_id)
    assert done["status"] == "CANDIDATE" and done["delta"]["generator"] == "deterministic_diagnostic" and done["resource_delta"]["out_tokens"] == 1024  # charged in full, labelled fallback


def test_settlement_errors_in_the_seam_path_are_not_swallowed(root):
    sid, imp_id = make_failed_skill(root)
    class L:
        def reserve(self, *a, **k): return {"rid": "r1"}
        def settle(self, *a, **k): raise RuntimeError("ledger write failed")
    with pytest.raises(RuntimeError, match="ledger write failed"):
        ES.run_improvement(root, imp_id, propose=lambda m, t: ("{}", {"in": 1, "out": 1}), lease=(L().reserve, L().settle))
    assert ES.improvements(root)[0]["status"] == "NEEDS_RECONCILIATION"


def test_capability_continuation_next_action_is_the_supported_discovery_api(root, monkeypatch):
    from test_learning_maintenance import seed_cap_experiment
    seed_cap_experiment(root)
    calls = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(calls, '{"suspect_order":[1,0]}', 700, 20))
    rec = ES.open_capability_continuation(root, "d-x")
    assert rec["status"] == "AWAITING_CHECK" and rec["not_promoted"] and "open_improvement" in rec["continuation"]["api"] and "UNVERIFIED" in rec["continuation"]["next_action"]
    assert "base_body" in rec["continuation"]["next_action"] and (calls[0]["in_limit"], calls[0]["out_limit"]) == (3072, 1024)
    assert all(v["continuation"] == {"experiment_id": "d-x", "candidate_ref": v["ref"]} for v in rec["delta"]["variants"])
    s = Store(root)  # a record written before the hook existed is refreshed in place, history kept
    r = s.get(ES.K_IMP + "cap-d-x")
    r["continuation"] = {"next_action": "needs discovery.open_improvement to accept a candidate body as its base", "blocked_on": "check"}
    for v in r["delta"]["variants"]: v["continuation"] = None
    s.set(ES.K_IMP + "cap-d-x", r); s.close()
    new = ES.refresh_continuation(root, "d-x")
    assert new["continuation"]["api"] == ES.CAP_CONTINUATION["api"] and new["continuation_history"][0]["continuation"]["next_action"].startswith("needs discovery") and new["status"] == "AWAITING_CHECK"


# ======================================================================= 2. provenance and grounding
def test_capture_trusts_the_stores_job_record_not_the_callers_dict(root):
    assert ES.capture_episode(root, forged())["state"] == "REFUSED"  # a self-declared VERIFIED episode with no source job behind it
    seed_job(root, "sj-1")
    r = ES.capture_episode(root, forged("sj-1", objective="something else entirely"))
    assert r["state"] == "CAPTURED" and r["data_kind"] == "real" and r["grounded"] is True
    doc, _ = ES.get_skill(root, r["skill_id"])
    assert doc["worked_example"]["objective"] == OBJ and doc["provenance"]["grounded"] is True  # built from the stored episode
    seed_job(root, "sj-2", state="FAILED", outcome=None, check_pass=False)
    assert ES.capture_episode(root, forged("sj-2"))["state"] == "REFUSED"  # the caller says VERIFIED, the job says FAILED


def test_fixture_and_synthetic_episodes_are_captured_only_when_explicitly_labelled(root):
    r = ES.capture_episode(root, forged("j-f", provenance={"data_kind": "fixture"}))
    assert r["state"] == "CAPTURED" and r["data_kind"] == "fixture" and r["grounded"] is False
    assert ES.capture_episode(root, forged("j-b", provenance={"data_kind": "bootstrap"}))["state"] == "REFUSED"


def test_visual_required_contract_cannot_learn_from_source_checks_alone(root):
    seed_job(root, "sj-v", visual_required=True)
    r = ES.capture_episode(root, forged("sj-v"))
    assert r["state"] == "REFUSED" and r["grounding"] == "AWAITING_CHECK" and ES.list_skills(root) == []
    seed_job(root, "sj-w", visual_required=True, state="AWAITING_CHECK", outcome="PROVISIONAL", episode=False)
    assert ES.grounded_episode(root, "sj-w")["state"] == "AWAITING_CHECK"
    s = Store(root)
    receipt = s.put_artifact({"kind": "visual_receipt", "passed": True})
    j = s.get("source/job/sj-v"); j["visual"] = {"state": "PASSED", "passed": True, "receipt_ref": receipt, "receipt_sha256": "x"}; s.set("source/job/sj-v", j); s.close()
    assert ES.capture_episode(root, forged("sj-v"))["state"] == "CAPTURED"


def test_execute_skill_never_trusts_a_returned_verified_dict_and_holds_visual_jobs(root, monkeypatch):
    seed_job(root, "sj-1")
    sid = ES.capture_episode(root, forged("sj-1"))["skill_id"]
    out = {}
    monkeypatch.setattr(ES, "_dispatch_source", lambda r, spec: (out["job"], {"state": out.get("rstate", "DELIVERED"), "outcome": "VERIFIED", "episode": forged(out["job"])}))
    out["job"] = "sj-nope"
    r = ES.execute_skill(root, sid, con(operation_key="a"))
    assert r["state"] == "UNVERIFIED" and r["grounded"] is False and ES.get_skill(root, sid)[1]["stats"]["verified"] == 1
    seed_job(root, "sj-aw", visual_required=True)
    out["job"] = "sj-aw"
    r = ES.execute_skill(root, sid, con(operation_key="b"))
    assert r["state"] == "AWAITING_CHECK" and r["capture"]["state"] == "AWAITING_CHECK" and not r["failure_class"] and ES.get_skill(root, sid)[1]["stats"]["verified"] == 1
    seed_job(root, "sj-ok", objective=OBJ + " links")
    out["job"] = "sj-ok"
    r = ES.execute_skill(root, sid, con(operation_key="c"))
    assert r["state"] == "VERIFIED" and r["grounded"] is True and r["episode_ref"] and r["data_kind"] == "real"
    # a failed re-run whose check never produced a verdict (timeout) is not a skill fault
    seed_job(root, "sj-to", state="FAILED", outcome=None, check_pass=False, diag_kind="TIMEOUT")
    out["job"], out["rstate"] = "sj-to", "FAILED"
    r = ES.execute_skill(root, sid, con(operation_key="d"))
    assert r["state"] == "FAILED" and r["failure_class"] not in ES.SKILL_FAULT and ES.improvements(root) == []


def add_inv(root, i, state, group, prior, kind="fixture", fc=None, job_id=None, **kw):
    s = Store(root)
    rec = {"inv_id": i, "skill_id": "sk-1", "version": 1, "state": state, "failure_class": fc, "data_kind": kind, "job_id": job_id, "source_group": group, "prereq_ok": True,
           "features": {"prior_score": prior, "kw_overlap": prior, "ext_match": 1.0, "repo_match": 0.0, "n_files": 2, "n_checks": 1}, "stats": {"verified": 1, "failed": 0}, **kw}
    s.set(ES.K_INV + i, rec); s.close()


def fill_fixture(root, n=16, kind="fixture"):
    rnd = random.Random(7)
    for k in range(n):
        pos = k % 2 == 0
        add_inv(root, f"i{k}", "VERIFIED" if pos else "FAILED", f"g{k % 4}", rnd.uniform(0.6, 0.95) if pos else rnd.uniform(0.15, 0.55), kind=kind, fc=None if pos else "CHECK_FAILED")


class Lease:
    def __init__(self): self.calls = []
    def reserve(self, root, key, i, o, t, category="local_inference"): self.calls.append(("reserve", category, t)); return {"rid": "r1"}
    def settle(self, root, rid, i, o, secs, outcome): self.calls.append(("settle", outcome))


def test_fixture_examples_cannot_qualify_in_a_real_store(root):
    fill_fixture(root)
    ds = SS.export_dataset(root)
    assert {e["provenance"]["data_kind"] for e in ds["examples"]} == {"fixture"}
    out = SS.train(root, lease=(Lease().reserve, Lease().settle))
    assert out["status"] == "COLLECTING_DATA" and out["readiness"]["real"] == 0 and out["readiness"]["excluded_non_real"] == 16 and SS.load_ranker(root) == (None, None)
    assert SS.status(root)["campaign_qualified"] is False


def test_fixture_store_trains_a_demonstration_that_never_claims_campaign_work(root):
    ES.mark_fixture_store(root, "unit test fixture")
    fill_fixture(root)
    lease = Lease()
    out = SS.train(root, lease=(lease.reserve, lease.settle))
    assert out["status"] == "TRAINED" and out["evidence_class"] == "demonstration_only" and out["validation"]["heldout_gain_reportable"] is False and "NOT campaign work" in out["validation"]["note"]
    ck, _ = SS.load_ranker(root)
    st = SS.status(root)
    assert ck["dataset"]["by_kind"] == {"fixture": 16} and st["campaign_qualified"] is False and st["readiness"]["demonstration_only"] is True and lease.calls[-1] == ("settle", "ok")


def test_real_grounded_jobs_train_as_campaign_real(root):
    rnd = random.Random(5)
    for k in range(16):
        pos = k % 2 == 0
        jid = f"sj-r{k}"
        seed_job(root, jid, state="DELIVERED" if pos else "FAILED", outcome="VERIFIED" if pos else None, check_pass=pos, group=f"g{k % 4}")
        add_inv(root, f"r{k}", "VERIFIED" if pos else "FAILED", f"g{k % 4}", rnd.uniform(0.6, 0.95) if pos else rnd.uniform(0.15, 0.55), kind="real", fc=None if pos else "CHECK_FAILED", job_id=jid)
    ds = SS.export_dataset(root)
    assert len(ds["examples"]) == 16 and all(e["provenance"]["grounded"] and e["provenance"]["data_kind"] == "real" for e in ds["examples"])
    out = SS.train(root, lease=(Lease().reserve, Lease().settle))
    assert out["status"] == "TRAINED" and out["evidence_class"] == "campaign_real" and out["validation"]["heldout_gain_reportable"] is True and SS.status(root)["campaign_qualified"]


def test_labels_need_the_stores_receipts_not_a_boolean(root):
    add_inv(root, "forged-ok", "VERIFIED", "g1", 0.9, kind="real", job_id="sj-missing", grounded=True)  # the old format: grounded=True and nothing behind it
    add_inv(root, "no-job", "VERIFIED", "g1", 0.9, kind="real", grounded=True)
    seed_job(root, "sj-to", state="FAILED", outcome=None, check_pass=False, diag_kind="TIMEOUT")
    add_inv(root, "timeout-fault", "FAILED", "g1", 0.5, kind="real", fc="CHECK_FAILED", job_id="sj-to")  # labelled a skill fault, but the check died on a timeout
    seed_job(root, "sj-ok")
    add_inv(root, "good", "VERIFIED", "g1", 0.9, kind="real", job_id="sj-ok")
    ds = SS.export_dataset(root)
    assert [e["id"] for e in ds["examples"]] == ["good"] and ds["excluded_counts"]["not_grounded_in_store_records"] == 3
    add_inv(root, "waiting", "AWAITING_CHECK", "g1", 0.9, kind="real")
    assert SS.export_dataset(root)["excluded_counts"]["awaiting_check"] == 1


def test_pending_invocation_enters_dataset_only_after_grounded_visual_acceptance(root):
    seed_job(root, "sj-later", state="AWAITING_CHECK", outcome="PROVISIONAL", visual_required=True, episode=False)
    add_inv(root, "later", "AWAITING_CHECK", "g1", 0.9, kind="real", job_id="sj-later", grounded=True)
    assert SS.export_dataset(root)["excluded_counts"] == {"awaiting_check": 1}
    # A claimed success without the required receipt still supplies no label.
    seed_job(root, "sj-later", visual_required=True)
    assert SS.export_dataset(root)["excluded_counts"] == {"awaiting_check": 1}
    s = Store(root)
    ref = s.put_artifact({"kind": "visual_receipt", "passed": True})
    j = s.get("source/job/sj-later")
    j["visual"] = {"state": "PASSED", "passed": True, "receipt_ref": ref}
    s.set("source/job/sj-later", j)
    before = s.get(ES.K_INV + "later")
    s.close()
    ds = SS.export_dataset(root)
    assert [(e["id"], e["label"]) for e in ds["examples"]] == [("later", 1)] and ds["excluded_counts"] == {}
    assert ds["examples"][0]["provenance"]["grounded"] is True
    assert ds["examples"][0]["provenance"]["episode_job_id"] == "sj-later"
    assert ds["examples"][0]["provenance"]["episode_ref"]
    s = Store(root)
    assert s.get(ES.K_INV + "later") == before  # keep the original decision and features
    s.close()


def test_pending_visual_failure_needs_the_filed_receipt_to_be_a_negative(root):
    seed_job(root, "sj-vfail", state="FAILED", outcome="FAILED", visual_required=True,
             visual={"state": "FAILED", "passed": False, "receipt_ref": "artifacts/missing.json"})
    add_inv(root, "vfail", "AWAITING_CHECK", "g1", 0.9, kind="real", job_id="sj-vfail")
    assert not ES.grounded_failure(root, "sj-vfail")["ok"]
    assert SS.export_dataset(root)["excluded_counts"] == {"awaiting_check": 1}
    s = Store(root)
    j = s.get("source/job/sj-vfail")
    receipt = {"kind": "visual_receipt", "job_id": "another-job", "result": "fail", "note": "banner still obscured", "checks": [{"id": "visual", "result": "fail"}]}
    j["visual"]["receipt_ref"] = s.put_artifact(receipt)
    s.set("source/job/sj-vfail", j)
    s.close()
    assert not ES.grounded_failure(root, "sj-vfail")["ok"]
    s = Store(root)
    receipt["job_id"] = "sj-vfail"
    ref = s.put_artifact(receipt)
    j["visual"]["receipt_ref"] = ref
    s.set("source/job/sj-vfail", j)
    s.close()
    gf = ES.grounded_failure(root, "sj-vfail")
    assert gf["ok"] and gf["kind"] == "WRONG_OUTPUT" and gf["evidence_ref"] == ref
    ds = SS.export_dataset(root)
    assert [(e["id"], e["label"]) for e in ds["examples"]] == [("vfail", 0)]
    assert ds["examples"][0]["provenance"]["grounded"] and ds["examples"][0]["provenance"]["failure_evidence_ref"] == ref


def test_a_decline_is_negative_only_when_its_reason_is_a_grounded_mismatch(root):
    for i, dec, basis in (("d-ext", "extension_outside_skill", {"contract_extensions": [".md"], "skill_extensions": [".py"]}),
                          ("d-overlap", "extension_outside_skill", {"contract_extensions": [".py"], "skill_extensions": [".py", ".md"]}),
                          ("d-heur", "objective_unrelated", {"contract_extensions": [".md"], "skill_extensions": [".py"]})):
        add_inv(root, i, "DECLINED", "g2", 0.1, kind="fixture", decline=dec, basis=basis)
    seed_job(root, "sj-n")  # the normal executor DID verify this contract...
    normal = forged("sj-n")
    r = {i: SS.record_decline_outcome(root, i, normal) for i in ("d-ext", "d-overlap", "d-heur")}
    assert r["d-ext"]["decline_justified"] is True and "disjoint" in r["d-ext"]["justification"]["text"] and r["d-ext"]["supporting_episode_ref"]
    assert r["d-overlap"]["decline_justified"] is None and r["d-heur"]["decline_justified"] is None  # ...which proves nothing about the skill: unknown stays unknown
    ds = SS.export_dataset(root)
    assert [(e["id"], e["provenance"]["kind"]) for e in ds["examples"]] == [("d-ext", "justified_decline")] and ds["excluded_counts"]["unknown_label"] == 2


def test_post_training_shadow_decisions_leave_receipts_and_stay_non_authoritative(root):
    ES.mark_fixture_store(root, "unit test fixture")
    ES.capture_episode(root, forged("j-cap", provenance={"data_kind": "synthetic"}))
    fill_fixture(root)
    assert SS.train(root, lease=(Lease().reserve, Lease().settle))["status"] == "TRAINED"
    sid = ES.list_skills(root)[0]

    def ok(r, spec): return "job-x", {"state": "DELIVERED", "outcome": "VERIFIED", "episode": forged("j-run", provenance={"data_kind": "synthetic", "invoked_skill": sid})}
    run = ES.execute_skill(root, sid, con(operation_key="s1"), dispatch=ok)
    dec = ES.execute_skill(root, sid, con(operation_key="s2", objective="paint murals", allowed_files=["x.rs"]), dispatch=ok)
    s = Store(root)
    rc = [s.get(ES.K_SHADOW + i) for i in ("s1", "s2")]
    ck = s.get(SS.K_CUR)
    s.close()
    assert all(x and x["checkpoint"] == ck and x["authoritative"] == "deterministic_prior" and x["final"] == x["prior_decision"] for x in rc)
    assert run["state"] == "VERIFIED" and dec["state"] == "DECLINED" and rc[0]["prior_decision"] is True and rc[1]["prior_decision"] is False
    rep = SS.shadow_report(root)
    assert rep["receipts"] == 2 and rep["n"] >= 1 and set(rep["by_data_kind"]) == {"synthetic"} and rep["campaign_evidence"] is False


def test_training_config_must_be_finite_and_bounded_and_training_stops_at_the_timeout(root):
    ES.mark_fixture_store(root, "unit test fixture")
    fill_fixture(root)
    for bad in ({"epochs": float("nan")}, {"epochs": 10 ** 9}, {"lr": float("inf")}, {"l2": -1}, {"max_seconds": 0}, {"max_seconds": 10 ** 6}, {"threshold": 2}, {"min_pos": True}):
        assert SS.train(root, config=bad, lease=(Lease().reserve, Lease().settle))["status"] == "INVALID_CONFIG", bad
    lease = Lease()
    out = SS.train(root, config={"max_seconds": 1e-9}, lease=(lease.reserve, lease.settle))
    assert out["status"] == "TIMEOUT" and SS.load_ranker(root) == (None, None) and lease.calls[-1] == ("settle", "timeout")  # nothing saved, wall time booked as a timeout
    out = SS.train(root, config={"epochs": 5}, lease=(lease.reserve, lease.settle))
    assert out["status"] == "TRAINED"
    class Boom(Lease):
        def settle(self, *a): raise RuntimeError("ledger down")
    with pytest.raises(RuntimeError, match="ledger down"):  # a settlement failure surfaces
        SS.train(root, config={"epochs": 5, "lr": 0.31}, lease=(Boom().reserve, Boom().settle))


# ======================================================================= 5. cleanup
def orphans(root, n=1, age_days=10):
    s = Store(root)
    refs = [s.put_artifact({"orphan": i}) for i in range(n)]
    s.close()
    old = time.time() - age_days * 86400
    for r in refs:
        os.utime(os.path.join(root, r), (old, old))
    return refs


def test_cleanup_refuses_while_work_is_queued_or_leased(root):
    (orphan,) = orphans(root)
    assert MT.cleanup_dev(root, apply=True)["status"] == "APPLIED"
    (orphan,) = orphans(root, 1, 11)
    s = Store(root); s.enqueue_once("busy", {"kind": "skill_improvement"}); s.close()  # a queued supervisor job
    r = MT.cleanup_dev(root, apply=True)
    assert r["status"] == "REFUSED_ACTIVE_WORK" and "supervisor" in r["blocked_by"][0] and r["quarantined"] == [] and os.path.exists(os.path.join(root, orphan))
    assert MT.cleanup_unit(root, {"now": time.time()}) is None
    s = Store(root); s.db.execute("DELETE FROM jobs"); s.db.commit(); s.close()
    seed_job(root, "sj-q", state="QUEUED", outcome=None, episode=False)
    assert "source-workflow" in MT.cleanup_dev(root, apply=True)["blocked_by"][0]
    s = Store(root); j = s.get("source/job/sj-q"); j["state"] = "DELIVERED"; s.set("source/job/sj-q", j); s.close()
    RL.reserve(root, "live-lease", 10, 10, 10)
    assert "lease" in MT.cleanup_dev(root, apply=True)["blocked_by"][0] and os.path.exists(os.path.join(root, orphan))


def test_a_reference_registered_after_the_snapshot_restores_the_file(root, monkeypatch):
    (orphan,) = orphans(root)
    real, n = MT._referenced, {"c": 0}

    def racing(s):
        n["c"] += 1
        if n["c"] == 3:  # after the move: a writer re-registers the (content-addressed, already existing) artifact
            s.set("late/registration", {"ref": orphan})
        return real(s)
    monkeypatch.setattr(MT, "_referenced", racing)
    r = MT.cleanup_dev(root, apply=True)
    assert r["status"] == "APPLIED" and r["quarantined"] == [] and [x["path"] for x in r["restored_after_race"]] == [orphan] and os.path.exists(os.path.join(root, orphan))
    s = Store(root)
    assert s.read_artifact(orphan) == {"orphan": 0}  # the new reference resolves
    s.close()


def test_cleanup_never_follows_symlinks_or_leaves_the_store(root, tmp_path):
    (orphan,) = orphans(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / ("a" * 64 + ".json")
    victim.write_text("{}")
    old = time.time() - 10 * 86400
    os.utime(victim, (old, old))
    link = os.path.join(root, "artifacts", "b" * 64 + ".json")
    try:
        os.symlink(victim, link)
    except OSError:
        pytest.skip("symlinks not permitted here")
    r = MT.cleanup_dev(root, apply=True)
    assert [x["path"] for x in r["quarantined"]] == [orphan] and victim.exists() and os.path.islink(link)
    os.makedirs(os.path.join(root, "quarantine", "20260101T000000", "artifacts"))
    os.symlink(victim, os.path.join(root, "quarantine", "20260101T000000", "artifacts", "link.json"))
    again = MT.cleanup_dev(root, apply=True)
    assert victim.exists() and any("symlink" in str(p.get("skipped")) for p in again["purged_from_quarantine"])


def test_purge_is_by_stamp_and_restores_anything_referenced_again(root):
    s = Store(root)
    ref = s.put_artifact({"x": "referenced again"})
    s.close()
    os.makedirs(os.path.join(root, "quarantine", "20260101T000000", "artifacts"))
    os.makedirs(os.path.join(root, "quarantine", "not-a-stamp"))
    qa = os.path.join(root, "quarantine", "20260101T000000", ref)
    os.replace(os.path.join(root, ref), qa)
    s = Store(root); s.set("someone/now/references", {"ref": ref}); s.close()
    r = MT.cleanup_dev(root, apply=True)
    assert os.path.exists(os.path.join(root, ref)) and not os.path.exists(os.path.join(root, "quarantine", "20260101T000000")) and os.path.isdir(os.path.join(root, "quarantine", "not-a-stamp"))
    assert r["purged_from_quarantine"][0]["dir"] == "20260101T000000"


def test_cleanup_refuses_a_directory_that_resolves_outside_the_store(root, tmp_path):
    import subprocess
    s = Store(root); s.close()
    outside = tmp_path / "outside_artifacts"
    outside.mkdir()
    victim = outside / ("c" * 64 + ".json")
    victim.write_text("{}")
    old = time.time() - 10 * 86400
    os.utime(victim, (old, old))
    art = os.path.join(root, "artifacts")
    os.rmdir(art)
    p = subprocess.run(["cmd", "/c", "mklink", "/J", art, str(outside)], capture_output=True, text=True) if os.name == "nt" else None
    if p is None or p.returncode:
        try:
            os.symlink(outside, art, target_is_directory=True)
        except (OSError, NotImplementedError):
            os.makedirs(art)
            pytest.skip("neither junction nor symlink possible here")
    r = MT.cleanup_dev(root, apply=True)
    assert victim.exists() and r["quarantined"] == []  # a directory that resolves outside the store is never scanned
