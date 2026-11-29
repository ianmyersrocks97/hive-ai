"""B6 checks: priority order, one unit per cycle, lease-gated work with real settle receipts, deterministic status codes, safe cleanup with a receipt."""
import os
import random
import time

import pytest


from hive import executable_skills as ES
from hive import maintenance as MT
from hive import resource_leases as RL
from hive import skill_specialist as SS
from b2_support import fake_gateway
from hive.storage import Store


def ep(job="j1", outcome="VERIFIED", **kw):
    d = {"job_id": job, "source_group": "g1", "objective": "repair broken reference resolver in site tool", "source_revision": "abc", "repository": "C:/r/site", "allowed_files": ["tools/resolve.py"],
         "checks": ["python -m unittest"], "artifact_refs": ["artifacts/" + "a" * 64 + ".json"], "outcome": outcome, "provenance": {"executor": "source_workflow", "data_kind": "synthetic"}}
    d.update(kw)
    return d


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.storage")
    return str(tmp_path / "store")


def ctx(root, waiting=False, **kw):
    return dict({"episodes": [], "queue_waiting": lambda: waiting, "now": time.time(), "source_episodes": []}, **kw)


def failing(sid, job="jf"):
    return ep(job=job, outcome="FAILED", failure_class="CHECK_FAILED", provenance={"skill_id": sid, "data_kind": "synthetic"}, diagnostics={"contract_features": {"keywords": ["links"], "extensions": [".py"]}}, remaining_failures=["x"])


def test_status_codes_are_deterministic_and_concrete(root, monkeypatch):
    assert MT.learning_status(root, ctx(root))["status"] == "NO_NEW_EVIDENCE"
    assert MT.learning_status(root, ctx(root, waiting=True))["status"] == "ACTIVE"
    sid = ES.capture_episode(root, ep())["skill_id"]
    assert MT.learning_status(root, ctx(root))["status"] == "NEEDS_INPUT"  # a skill exists but the ranker has no labelled data
    ES.record_failure(root, failing(sid))
    st = MT.learning_status(root, ctx(root))
    assert st["status"] == "READY" and st["next_action"].startswith("run_improvement") and st["units"][0]["tier"] == 1
    monkeypatch.setattr(MT.RL, "eligible", lambda *a, **k: (False, "in remaining 5 is below the 12000 this work reserves"))
    assert MT.learning_status(root, ctx(root))["status"] == "LOCAL_RESOURCE_LIMIT"
    monkeypatch.setattr(MT.RL, "eligible", lambda *a, **k: (False, "paid dispatch blocked: protected reserve"))
    assert MT.learning_status(root, ctx(root))["status"] == "PAID_RESERVE_PROTECTED"


def test_awaiting_check_when_a_candidate_cannot_be_verified(root, monkeypatch):
    sid = ES.capture_episode(root, ep())["skill_id"]
    iid = ES.record_failure(root, failing(sid))["improvement_id"]
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway([], '{"ops":[{"op":"keyword.add","value":"q"}]}', 100, 20))
    assert ES.run_improvement(root, iid)["status"] == "CANDIDATE"
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.no_such_executor")
    assert MT.learning_status(root, ctx(root))["status"] == "AWAITING_CHECK"
    u = MT.learning_unit(root, ctx(root))
    assert u["status"] == "AWAITING_CHECK" and not u["did_work"]


def test_cycle_does_one_priority_ordered_unit_with_a_real_lease_receipt_then_yields(root, monkeypatch):
    sid = ES.capture_episode(root, ep())["skill_id"]
    ES.record_failure(root, failing(sid))
    gw = []
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway(gw, '{"ops":[{"op":"keyword.add","value":"fragment"}]}', 321, 45))
    before = RL.status(root)["settled"]
    new_ep = ep(job="j-new", objective="repair another reference tool")
    out = MT.run_cycle(root, ctx(root, source_episodes=[new_ep]))
    assert out["unit"]["kind"] == "run_improvement" and out["unit"]["did_work"] and out["unit"]["outcome"] == "CANDIDATE"  # tier 1 (blocked learning) before tier 2 (new episode)
    after = RL.status(root)["settled"]
    assert after["calls"] == before["calls"] + 1 and after["in"] == before["in"] + 321 and after["out"] == before["out"] + 45  # measured usage settled on the ONE gateway lease
    assert len(gw) == 1 and (gw[0]["in_limit"], gw[0]["out_limit"]) == (3072, 1024)
    assert ES.list_skills(root) == [sid]  # the tier-2 episode waits for the next cycle: one unit per cycle
    assert out["learning_status"]["status"] in ("AWAITING_CHECK", "READY")
    out2 = MT.run_cycle(root, ctx(root, source_episodes=[new_ep]))
    assert out2["unit"]["kind"] == "consolidate_episode" and out2["unit"]["did_work"] and out2["unit"]["outcome"] == "CAPTURED"  # verify_candidate is AWAITING_CHECK (no executor): it does not starve the next unit
    assert len(ES.list_skills(root)) == 2
    s = Store(root)
    try:
        assert s.get(MT.LEARN_LAST)["did_work"] is True
    finally:
        s.close()


def test_a_queued_job_beats_every_learning_unit(root):
    sid = ES.capture_episode(root, ep())["skill_id"]
    ES.record_failure(root, failing(sid))
    out = MT.run_cycle(root, ctx(root, waiting=True))
    assert out["yielded"] and out["status"] == "ACTIVE" and ES.improvements(root)[0]["status"] == "QUEUED"


def test_lease_refusal_leaves_the_unit_untouched(root, monkeypatch):
    sid = ES.capture_episode(root, ep())["skill_id"]
    ES.record_failure(root, failing(sid))
    monkeypatch.setattr(MT.RL, "eligible", lambda *a, **k: (False, "in remaining 0 is below the 12000 this work reserves"))
    out = MT.run_cycle(root, ctx(root))
    assert out["unit"]["status"] == "LOCAL_RESOURCE_LIMIT" and not out["unit"]["did_work"] and ES.improvements(root)[0]["status"] == "QUEUED"


def test_a_ready_ranker_is_trained_in_the_idle_cycle(root):
    rnd = random.Random(3)
    ES.mark_fixture_store(root, "idle-cycle training demonstration")
    s = Store(root)
    for k in range(16):
        pos = k % 2 == 0
        s.set(ES.K_INV + f"i{k}", {"inv_id": f"i{k}", "skill_id": "sk-1", "version": 1, "state": "VERIFIED" if pos else "FAILED", "failure_class": None if pos else "CHECK_FAILED", "grounded": True,
                                   "source_group": f"g{k % 4}", "prereq_ok": True, "stats": {"verified": 1}, "features": {"prior_score": rnd.uniform(0.6, 0.9) if pos else rnd.uniform(0.1, 0.5), "kw_overlap": 0.5, "ext_match": 1.0, "repo_match": 0.0, "n_files": 1, "n_checks": 1}})
    s.close()
    ES.capture_episode(root, ep())
    out = MT.run_cycle(root, ctx(root))
    u = out["unit"]
    assert u["kind"] == "train_ranker" and u["did_work"] and u["outcome"] == "TRAINED" and u["detail"]["reload"]["match"] and u["detail"]["loss_after"] < u["detail"]["loss_before"]
    assert SS.status(root)["state"] == "TRAINED" and RL.status(root)["settled"]["calls"] >= 1


def test_cleanup_quarantines_only_unreferenced_old_material_and_writes_a_receipt(root):
    s = Store(root)
    kept = s.put_artifact({"x": "referenced"})
    s.set("some/record", {"ref": kept})
    chained = s.put_artifact({"x": "reachable only through another artifact"})
    s.set("some/chain", {"ref": s.put_artifact({"next": chained})})
    orphan = s.put_artifact({"x": "orphan"})
    young = s.put_artifact({"x": "young orphan"})
    s.close()
    img = os.path.join(root, "acquisition", "images")
    os.makedirs(img)
    open(os.path.join(img, "aaaaaaaaaaaaaaaa.tar"), "wb").write(b"1" * 10)
    open(os.path.join(img, "bbbbbbbbbbbbbbbb.tar"), "wb").write(b"2" * 10)
    s = Store(root)
    s.set("operator/env", {"id": "sha256:bbbbbbbbbbbbbbbb0000"})  # names the second image: an active dependency
    s.close()
    tmp = os.path.join(root, "artifacts", "stale.tmp")
    open(tmp, "w").write("x")
    old = time.time() - 10 * 86400
    for p in (os.path.join(root, kept), os.path.join(root, chained), os.path.join(root, orphan), tmp, os.path.join(img, "aaaaaaaaaaaaaaaa.tar"), os.path.join(img, "bbbbbbbbbbbbbbbb.tar")):
        os.utime(p, (old, old))
    dry = MT.cleanup_dev(root, apply=False)
    assert dry["dry_run"] and dry["quarantined"] == [] and {w["path"] for w in dry["would_quarantine"]} == {orphan, "artifacts/stale.tmp", "acquisition/images/aaaaaaaaaaaaaaaa.tar"}
    assert os.path.exists(os.path.join(root, orphan))  # a dry run touched nothing
    done = MT.cleanup_dev(root, apply=True)
    assert not done["dry_run"] and len(done["quarantined"]) == 3 and done["candidate_bytes"] > 0 and done["quarantine_dir"]
    for gone in (orphan, "artifacts/stale.tmp", "acquisition/images/aaaaaaaaaaaaaaaa.tar"):
        assert not os.path.exists(os.path.join(root, gone)) and os.path.exists(os.path.join(root, done["quarantine_dir"], gone))  # reversible
    for keep in (kept, chained, young, "acquisition/images/bbbbbbbbbbbbbbbb.tar"):
        assert os.path.exists(os.path.join(root, keep))
    s = Store(root)
    assert s.read_artifact(done["receipt_ref"])["quarantined"] == done["quarantined"] and s.get("maintenance/cleanup/last")["candidates"] == 3
    s.close()
    again = MT.cleanup_dev(root, apply=True)
    assert again["quarantined"] == []  # idempotent


BASE = "def run(env):\n    a = env['a']\n    b = env['b']\n    c = env['c']\n    d = env['d']\n    return a + b + c + d\n"
CAND = "def run(env):\n    a = env['a'] or 0\n    b = env['b']\n    c = env['c']\n    d = env.get('d', 1)\n    return a + b + c + d\n"


def seed_cap_experiment(root, tamper=False):
    from hive import discovery as D
    import hashlib
    sha = lambda x: hashlib.sha256(x.encode()).hexdigest()
    s = Store(root)
    s.set(D.KEY + "d-x", {"exp_id": "d-x", "gap_key": "g", "opened_at": "2026-11-28T14:20:47+00:00", "state": "BUDGET_EXHAUSTED", "reason": "out_tokens exhausted (need 256, 0 left)", "ledger": {"calls": 3, "in_tokens": 22000, "out_tokens": 6000},
                          "frozen": {"improve": {"cap_id": "site.ref-extract", "base_version": 1, "base_body": BASE, "base_impl_sha256": sha(BASE)}},
                          "best": {"body": CAND, "sha256": "0" * 64 if tamper else sha(CAND), "dev_pass": 9},
                          "qualification_eval": {"attempts": [{"previous_pass": 47, "candidate_pass": 54, "gained": 9, "regressed": 2, "n": 62, "met": False}]}})
    s.set(MT.IMPR + "d-x", {"exp_id": "d-x", "admission_receipt": {"state": "REJECTED", "reason": "out_tokens exhausted (need 256, 0 left)"},
                            "qualification_evidence": {"previous_pass": 47, "candidate_pass": 54, "gained": 9, "regressed": 2, "n": 62, "met": False}, "motivating_episode_ids": ["episode:j1"]})
    s.close()


def test_capability_candidate_is_kept_narrowed_to_hunks_and_never_promoted(root, monkeypatch):
    seed_cap_experiment(root)
    monkeypatch.setattr("hive.m2_model.source_call", fake_gateway([], '{"suspect_order":[1,0]}', 700, 20))
    before = RL.status(root)["settled"]["calls"]
    out = MT.run_cycle(root, ctx(root))
    u = out["unit"]
    assert u["kind"] == "cap_continuation" and u["did_work"] and u["status"] == "AWAITING_CHECK" and u["detail"]["variants"] == 2 and u["detail"]["ranked_by"] == ES.LOCAL_MODEL
    rec = ES.improvements(root)[0]
    assert rec["parent_version"] == 1 and rec["candidate"]["qualified"] is False and rec["not_promoted"] is True
    assert rec["achieved_behavior"]["qualification"]["gained"] == 9 and {r["kind"]: r["n"] for r in rec["remaining_failures"]} == {"regressed_vs_parent": 2, "still_failing": 8}
    assert "budget" in rec["diagnostics"]["reading"] and rec["delta"]["suspect_order"][:2] == [1, 0]
    s = Store(root)
    try:
        v0 = s.read_artifact(rec["delta"]["variants"][0]["ref"])["body"]
        assert v0 != CAND and v0.splitlines()[1] == "    a = env['a']" and v0.splitlines()[4] == "    d = env.get('d', 1)"  # hunk 0 reverted, hunk 1 kept
        assert s.get_job(rec["job_id"])["state"] == "BLOCKED" and all(v["compiles"] for v in rec["delta"]["variants"])
    finally:
        s.close()
    assert RL.status(root)["settled"]["calls"] == before + 1
    assert MT.learning_status(root, ctx(root))["status"] == "AWAITING_CHECK"
    assert ES.open_capability_continuation(root, "d-x")["imp_id"] == rec["imp_id"]  # idempotent: no second job, no second model call
    assert RL.status(root)["settled"]["calls"] == before + 1


def test_a_candidate_that_does_not_match_its_recorded_hash_is_refused(root):
    seed_cap_experiment(root, tamper=True)
    with pytest.raises(ES.SkillRefused):
        ES.open_capability_continuation(root, "d-x")
