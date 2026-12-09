"""PA-02 engineering tests: X2 protocol, X4 manifest/pointer seam, X5 records, X7 eligibility (repaired for PA-09 findings F03-F12).

ALL data here are engineering-synthetic fixtures. They prove the machinery; they are NOT a measured HIVE learning experiment.
Reusable fixture API for other lanes / the independent reviewer: seed_world(store, fault=None), prereg_doc(), write_ep(), world_rows(),
decide_with(), episode(), eligibility_env(), verified_episode(), full_manifest(); module constants VAL/OLD/PROT/FIN/EXPECTED/PASS/COST/SEEDS/SRC/GOAL.
"""
import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest

from hive import learning_manifest as M
from hive import learning_protocol as P
from hive import learning_records as R
from hive.checkpoint_manager import Checkpoints
from hive.storage import Store, _json

LABEL = "synthetic_engineering_fixture"
SHA = lambda s: hashlib.sha256(s.encode()).hexdigest()
art_ref = lambda obj: "artifacts/" + hashlib.sha256(_json(obj).encode()).hexdigest() + ".json"
VAL = [f"t{i}" for i in range(8)]
OLD = [f"o{i}" for i in range(4)]
PROT = [f"p{i}" for i in range(3)]
FIN = [f"f{i}" for i in range(4)]
# frozen metadata: family + module per task (clusters = family/module; 4 validation clusters, 2 old, 2 final)
META = {**{t: (f"fam{i // 2}", f"mod{i // 2}") for i, t in enumerate(VAL)}, **{t: (f"old{i // 2}", f"omod{i // 2}") for i, t in enumerate(OLD)},
        **{t: (f"fin{i // 2}", f"fmod{i // 2}") for i, t in enumerate(FIN)}, **{t: (f"prot{i}", f"pmod{i}") for i, t in enumerate(PROT)}}
FAMS = {t: m[0] for t, m in META.items()}
SEEDS = (11, 12)
EXPECTED = {"validation": VAL, "old": OLD, "protected": PROT, "final": FIN}
SRC_OBJ = {"kind": "synthetic_source", "rev": "s1"}
SRC = art_ref(SRC_OBJ)
OTHER_SRC = art_ref({"kind": "synthetic_source", "rev": "other"})


def cohort_tasks(names, with_module=True):
    return [{"task_id": t, "family": META[t][0], "module": META[t][1] if with_module else None} for t in names]


COHORT_ID = {"validation": P.cohort_digest("validation", P._tasks(cohort_tasks(VAL), "t")),
             "old": P.cohort_digest("old", P._tasks(cohort_tasks(OLD), "t")),
             "final": P.cohort_digest("final", P._tasks(cohort_tasks(FIN), "t"))}


def counts(store):
    return (store.db.execute("SELECT COUNT(*) FROM kv").fetchone()[0], store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0])


def cand(i="c1", **kw):
    return {"candidate_id": i, "change_target": "skill", **kw}


def episode(i="e1", **kw):
    base = {"episode_id": i, "goal_id": "g1", "environment_id": "env1", "task_family": "F1", "task_variant": "v-" + i, "partition": "development",
            "origin": "observed", "verdict": "passed", "evaluator_revision": "ev1", "canary_scan": "clean", "secret_scan": "clean", "producer_id": "agent-a"}
    return {**base, **kw}


GOAL = {"goal_id": "g1", "data_scopes": ["development"], "allowed_environments": ["env1"], "statement": "synthetic", "trust_registry_id": "reg1"}
VERIFY = lambda i="e1": {"episode_id": i, "verdict": "passed", "independent": True, "verifier_id": "checker-x", "evaluator_revision": "ev1"}  # a CLAIM: carries no authority
REGISTRY = {"registry_id": "reg1", "entries": [{"identity": "checker-x", "roles": ["verifier", "reviewer"], "evaluator_revision": "ev1"}]}


def eligibility_env(store, goal=None, registry=None):
    """Stored goal contract + trusted registry (the evidence the authoritative filter requires)."""
    R.put_record(store, "goal_contract", goal or GOAL)
    R.put_trust_registry(store, registry or REGISTRY)


def verified_episode(store, i="e1", actor="checker-x", receipt=True, now=None, receipt_patch=None, **patch):
    """Write an episode with a stored verification receipt bound to its content (receipt written first, episode carries verification_ref)."""
    ep = episode(i, **patch)
    if receipt:
        body = R.make_receipt(ep, receipt_id="vr-" + i, actor_id=actor, registry_id="reg1")
        R.put_verification_receipt(store, {**body, **(receipt_patch or {})})
        ep["verification_ref"] = "vr-" + i
    return R.put_episode(store, ep, now=now)


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "fx")
    yield s
    s.close()


# =============================================================== X5 records
def test_x5_01_idempotent_and_immutable(store):
    a = R.put_record(store, "candidate", cand(hypothesis="h"))
    n = counts(store)
    b = R.put_record(store, "candidate", cand(hypothesis="h"))
    assert b["duplicate"] and b["seq"] == a["seq"] and b["ref"] == a["ref"] and counts(store) == n
    with pytest.raises(R.RecordConflict):
        R.put_record(store, "candidate", cand(hypothesis="CHANGED"))
    assert counts(store) == n and R.get_record(store, "candidate", "c1")["hypothesis"] == "h"
    rec = store.get(R.record_key("candidate", "c1")); rec["hypothesis"] = "tampered"; store.set(R.record_key("candidate", "c1"), rec)
    with pytest.raises(R.RecordError):
        R.get_record(store, "candidate", "c1")


def test_restart_resolves_same_records(tmp_path):
    s = Store(tmp_path / "r"); R.put_record(s, "candidate", cand(parent_ids=["p0"], constraints=["x"])); R.put_episode(s, episode()); n = counts(s); s.close()
    s2 = Store(tmp_path / "r")
    try:
        assert R.get_record(s2, "candidate", "c1")["parent_ids"] == ["p0"] and R.get_record(s2, "episode", "e1")["train_eligible"] is False
        assert R.list_ids(s2, "candidate") == ["c1"] and counts(s2) == n
        assert R.put_record(s2, "candidate", cand(parent_ids=["p0"], constraints=["x"]))["duplicate"]
    finally:
        s2.close()


def test_x5_02_malformed_rejected_without_corruption(store):
    R.put_record(store, "candidate", cand())
    n = counts(store)
    bad = [("candidate", {"candidate_id": "x", "change_target": "nonsense"}), ("candidate", {"candidate_id": "x", "change_target": "skill", "extra": 1}),
           ("candidate", {"candidate_id": "x", "change_target": "skill", "schema_version": 1}), ("candidate", {"candidate_id": "bad id!", "change_target": "skill"}),
           ("candidate", {"candidate_id": "x", "change_target": "skill", "parent_ids": [1]}), ("candidate", {"change_target": "skill"}),
           ("experiment", {"experiment_id": "x", "seed_set": [1, True]}), ("goal_contract", {"goal_id": "g", "resource_budget": {"cloud_spend": float("nan")}}),
           ("goal_contract", {"goal_id": "g", "data_scopes": "development"}), ("prediction", {"prediction_id": "p", "predicted_pass_probability": 1.5}), ("nokind", {"a": 1})]
    for kind, rec in bad:
        with pytest.raises(R.RecordError):
            R.put_record(store, kind, rec)
    with pytest.raises(R.RecordError):
        R.put_records(store, [("candidate", cand("ok1")), ("candidate", {"candidate_id": "ok2", "change_target": "zzz"})])
    with pytest.raises(R.RecordConflict):
        R.put_records(store, [("candidate", cand("ok3")), ("candidate", cand("c1", hypothesis="differs"))])
    assert counts(store) == n and R.get_record(store, "candidate", "ok1") is None and R.get_record(store, "candidate", "ok3") is None
    with pytest.raises(R.RecordError):
        R.put_records(store, [("episode", episode())])
    # F05/F03b: owner-API-only kinds cannot be written through the generic path
    for kind, rec in (("prereg", {"prereg_id": "p"}), ("cohort", {"cohort_id": COHORT_ID["old"], "role": "old", "tasks": P._tasks(cohort_tasks(OLD), "t"), "cohort_sha256": COHORT_ID["old"]}),
                      ("aa_noise", {"aa_id": "a", "n_tasks": 1, "seeds_per_task": 1, "analysis_script_sha256": "a" * 64}), ("protected_set", {"protected_set_id": "p", "seeds_per_task": 1}),
                      ("holdout_ledger", {"ledger_id": "l", "cohort_ref": "c", "experiment_id": "e"}), ("trust_registry", REGISTRY),
                      ("verification_receipt", R.make_receipt(episode(), receipt_id="r", actor_id="x", registry_id="reg1")), ("analysis_result", {"analysis_id": "a", "prereg_id": "p", "prereg_sha256": "a" * 64, "analysis_script_sha256": "a" * 64, "inputs_sha256": "a" * 64})):
        with pytest.raises(R.RecordError, match="owning module API"):
            R.put_record(store, kind, rec)
    assert counts(store) == n


def test_x5_04_unknown_stays_null_and_refs_preserved(store):
    refs = ["artifacts/" + "b" * 64 + ".json", "ext:log#9", "artifacts/" + "a" * 64 + ".json"]
    r = R.put_episode(store, episode(observation_refs=refs))
    e = R.get_record(store, "episode", "e1")
    assert e["observation_refs"] == refs
    for k in ("seed", "usage_ref", "resource_metrics_ref", "inference_params_ref", "determinism_class", "model_revision", "created_at", "arm", "manifest_id", "external_review_ref", "verification_ref"):
        assert e[k] is None, k
    assert e["attempt_index"] == 0 and r["train_eligible"] is False
    g = R.validate("goal_contract", {"goal_id": "g"})
    assert g["resource_budget"] == {"gpu_hours": None, "wall_hours": None, "cloud_spend": 0} and g["trust_registry_id"] is None
    m = M.build_manifest({})
    assert m["base_model"]["file_sha256"] is None and m["harness"]["dirty"] is None and m["skills"]["enabled_skill_ids"] is None
    assert any("dirty" in p for p in M.promotable_problems(m))


def test_f04_restore_never_imports_eligibility_and_migrates_additively(tmp_path):
    src = Store(tmp_path / "src"); jid = src.enqueue({"legacy": True})
    R.put_record(src, "candidate", cand()); eligibility_env(src); verified_episode(src, "e1")
    assert R.get_record(src, "episode", "e1")["train_eligible"] is True
    jobs_before = json.dumps(src.jobs(), sort_keys=True); src.close()
    shutil.copytree(tmp_path / "src", tmp_path / "copy")
    cp, dst, dst2 = Store(tmp_path / "copy"), Store(tmp_path / "dst"), Store(tmp_path / "dst2")
    try:
        out = R.restore_from(dst, cp)  # untrusted: no registry/receipt copied, episode eligibility RECOMPUTED (and fails closed)
        kinds = {o["kind"] for o in out}
        assert "candidate" in kinds and "episode" in kinds and "trust_registry" not in kinds and "verification_receipt" not in kinds
        ep = R.get_record(dst, "episode", "e1")
        assert ep["train_eligible"] is False and "not_independently_verified" in ep["eligibility_reasons"]
        assert all(o["duplicate"] for o in R.restore_from(dst, cp))  # idempotent
        out2 = R.restore_from(dst2, cp, trusted_backup=True)  # explicit trusted restore: dependencies first, eligibility still recomputed
        assert R.get_record(dst2, "episode", "e1")["train_eligible"] is True and [o["kind"] for o in out2].index("episode") > [o["kind"] for o in out2].index("verification_receipt")
        assert json.dumps(cp.jobs(), sort_keys=True) == jobs_before
        a = Store(tmp_path / "src"); assert a.get_job(jid)["spec"] == {"legacy": True}; a.close()
        # a forged backup (eligible flag on a tainted, canary-hit episode, written below the API) is neutralised
        forged = R.validate("episode", episode("forged", tainted=True, canary_scan="hit")); forged["train_eligible"] = True
        key = R.record_key("episode", "forged")
        cp.db.execute("BEGIN IMMEDIATE")
        cp.commit_in_txn(key, fence=None, event_id="forge", event_type="learning.episode.put", mutate=lambda r: r.update(forged), job_id=key, create=True)
        cp.db.execute("COMMIT")
        assert R.get_record(cp, "episode", "forged")["train_eligible"] is True  # the forgery exists in the copy
        d3 = Store(tmp_path / "dst3")
        R.restore_from(d3, cp)
        assert R.get_record(d3, "episode", "forged")["train_eligible"] is False
        d3.close()
        # a corrupted backup is refused, not copied
        ref = cp.events_after(R.record_key("candidate", "c1"))[0]["envelope"]["after_ref"]
        (cp.root / ref).write_bytes(b'{"tampered":true}')
        d4 = Store(tmp_path / "dst4")
        with pytest.raises(ValueError):
            R.restore_from(d4, cp)
        d4.close()
    finally:
        cp.close(); dst.close(); dst2.close()
    # the single choke point also refuses a direct eligible write that the filter does not support
    s = Store(tmp_path / "choke")
    try:
        body = R.validate("episode", episode("c1")); body["train_eligible"] = True
        with pytest.raises(R.RecordError):
            R._commit(s, [("episode", "c1", body)])  # structural floor: no verification_ref
        body.update(verification_ref="vr-c1")
        with pytest.raises(R.RecordError, match="filter does not agree"):
            R._commit(s, [("episode", "c1", body)])  # structurally fine, but no stored goal/receipt/registry
        body.update(tainted=True)
        with pytest.raises(R.RecordError, match="tainted"):
            R._commit(s, [("episode", "c1", body)])
    finally:
        s.close()


# =============================================================== X7 eligibility / partitions
def test_f03_goal_schema_and_pure_projection_is_diagnostic_only():
    ep = R.validate("episode", episode())
    assert R.eligibility(ep, {"goal_id": "g1", "data_scopes": "development_only", "allowed_environments": "env1-other"}, VERIFY())["reasons"][0] == "goal_contract_invalid"
    for goal, ver in ((GOAL, VERIFY()), (GOAL, {**VERIFY(), "verifier_id": "candidate-self"}), (None, None)):
        out = R.eligibility(ep, goal, ver)
        assert out["train_eligible"] is False and out["diagnostic"] is True and "unstored_inputs_not_authoritative" in out["reasons"]
    assert R.eligibility(ep, GOAL, VERIFY())["static_checks_pass"] is True
    with pytest.raises(R.RecordError):
        R.validate("goal_contract", {"goal_id": "g", "allowed_environments": "env1"})


def test_eligibility_requires_stored_goal_receipt_and_registry(store):
    # nothing stored: caller-supplied goal/verification kwargs are ignored (no authority) -> fail closed
    r = R.put_episode(store, episode("n0"), goal_contract=GOAL, verification=VERIFY("n0"))
    assert not r["train_eligible"] and "goal_contract_missing_or_mismatch" in r["reasons"] and "not_independently_verified" in r["reasons"]
    eligibility_env(store)
    ok = verified_episode(store, "e1")
    assert ok["train_eligible"] and ok["reasons"] == [] and R.verify_episode_eligibility(store, "e1")["train_eligible"]
    cases = {"not_passed": dict(verdict="failed"), "tainted": dict(tainted=True), "canary_not_clean": dict(canary_scan="hit"), "secret_scan_not_clean": dict(secret_scan="pending"),
             "human_intervened": dict(human_intervened=True), "partition_not_training:validation": dict(partition="validation"),
             "outside_data_scope": dict(partition="synthetic_development", origin="simulated"), "environment_not_allowed": dict(environment_id="other"),
             "goal_contract_missing_or_mismatch": dict(goal_id="g-unknown")}
    for reason, patch in cases.items():
        i = "x-" + reason.replace(":", "-")
        r = verified_episode(store, i, **patch)
        assert not r["train_eligible"] and reason in r["reasons"], (reason, r["reasons"])
    # receipt / registry attacks: every variant fails closed with the verification reason
    attacks = {"no receipt": dict(receipt=False), "self-verified (actor == producer)": dict(actor="agent-a"), "unregistered actor": dict(actor="stranger"),
               "receipt for a different episode": dict(receipt_patch={"subject_id": "someone-else"}), "stale content digest": dict(receipt_patch={"subject_sha256": "0" * 64}),
               "failed verdict": dict(receipt_patch={"verdict": "failed"}), "other evaluator revision": dict(receipt_patch={"evaluator_revision": "ev9"}),
               "other registry": dict(receipt_patch={"registry_id": "reg-other"}), "unbound producer": dict(receipt_patch={"producer_id": "agent-z"}),
               "review receipt used as verification": dict(receipt_patch={"receipt_kind": "review", "verdict": "approved"})}
    for k, (name, kw) in enumerate(attacks.items()):
        r = verified_episode(store, f"atk{k}", **kw)
        assert not r["train_eligible"] and "not_independently_verified" in r["reasons"], (name, r["reasons"])
    assert not R.put_episode(store, episode("noprod", producer_id=None))["train_eligible"]
    # a goal without a bound trusted registry, or an expired / unparseable-expiry goal, makes nothing eligible
    R.put_record(store, "goal_contract", {**GOAL, "goal_id": "g-noreg", "trust_registry_id": None}); r = verified_episode(store, "nr1", goal_id="g-noreg")
    assert not r["train_eligible"] and "verification:registry_unbound" in r["reasons"]
    R.put_record(store, "goal_contract", {**GOAL, "goal_id": "g-exp", "expires_at": "2026-12-01T00:00:00Z"})
    assert "goal_contract_expired" in verified_episode(store, "ex1", goal_id="g-exp", now="2026-12-06T00:00:00Z")["reasons"]
    assert "goal_contract_expiry_unchecked" in verified_episode(store, "ex2", goal_id="g-exp")["reasons"]
    # synthetic development is separate: eligible only when the stored contract lists it AND origin is simulated
    R.put_record(store, "goal_contract", {**GOAL, "goal_id": "g-syn", "data_scopes": ["synthetic_development"]})
    assert verified_episode(store, "sd1", goal_id="g-syn", partition="synthetic_development", origin="simulated")["train_eligible"]
    for p in ("smoke", "validation", "old", "protected", "transfer", "final", "public_anchor"):
        R.put_record(store, "goal_contract", {**GOAL, "goal_id": "g-" + p, "data_scopes": [p]})
        assert not verified_episode(store, "ev-" + p, goal_id="g-" + p, partition=p)["train_eligible"]
    with pytest.raises(R.RecordError):
        R.put_episode(store, episode("claim", train_eligible=True))
    # tampering with stored evidence is detected by recomputation / hash verification
    rk = R.record_key("trust_registry", "reg1"); reg = store.get(rk); reg["entries"][0]["identity"] = "mallory"; store.set(rk, reg)
    with pytest.raises(R.RecordError):
        R.verify_episode_eligibility(store, "e1")  # registry no longer verifies -> stored flag disagrees with recomputation
    reg["entries"][0]["identity"] = "checker-x"; store.set(rk, reg)
    assert R.verify_episode_eligibility(store, "e1")["train_eligible"]
    vk = R.record_key("verification_receipt", "vr-e1"); rcpt = store.get(vk); rcpt["verdict"] = "failed"; store.set(vk, rcpt)
    with pytest.raises(R.RecordError):
        R.verify_episode_eligibility(store, "e1")


def test_independent_review_never_makes_tainted_episode_trainable(store):
    eligibility_env(store)
    ep = lambda i, **kw: episode(i, tainted=True, **kw)
    def reviewed(i, actor="checker-x", **patch):
        e = ep(i); body = R.make_receipt(e, receipt_id="rv-" + i, actor_id=actor, registry_id="reg1", receipt_kind="review"); R.put_verification_receipt(store, {**body, **patch})
        return verified_episode(store, i, tainted=True, external_review_ref="rv-" + i)
    plain = verified_episode(store, "t1", tainted=True)
    ok = reviewed("t2")
    assert not plain["train_eligible"] and not ok["train_eligible"] and "tainted" in ok["reasons"]
    assert not R.derived_candidacy(store, ["t1"])["candidate_allowed"]  # no review at all
    c = R.derived_candidacy(store, ["t2"])
    assert c["candidate_allowed"] and c["train_eligibility_changed"] is False and R.get_record(store, "episode", "t2")["train_eligible"] is False
    # a bare ref string, a self-review, a review by an unregistered actor, a review of other content, a verdict-less review: all refused
    reviewed("t3", actor="agent-a"); reviewed("t4", actor="stranger"); reviewed("t5", subject_sha256="1" * 64); reviewed("t6", verdict="rejected")
    for i in ("t3", "t4", "t5", "t6"):
        assert not R.derived_candidacy(store, [i])["candidate_allowed"], i
    R.put_episode(store, episode("t7", tainted=True, external_review_ref="vr-does-not-exist"))
    assert not R.derived_candidacy(store, ["t7"])["candidate_allowed"]
    assert not R.derived_candidacy(store, ["missing-ep"])["candidate_allowed"]


def test_partition_roles_separated_and_legacy_not_reclassified(store):
    eps = [R.validate("episode", episode(f"p{i}", task_variant=v, partition=p)) for i, (v, p) in enumerate([("a", "development"), ("a", "validation"), ("b", "validation"), ("b", "protected"), ("c", "final"), ("c", "old")])]
    assert R.partition_violations(eps) == [{"task_variant": "a", "partitions": ["development", "validation"]}, {"task_variant": "c", "partitions": ["final", "old"]}]
    with pytest.raises(R.RecordError):
        R.validate("episode", episode(partition="development", origin="simulated"))
    with pytest.raises(R.RecordError):
        R.validate("episode", episode(partition="synthetic_development", origin="observed"))
    with pytest.raises(R.RecordError):
        R.upgrade_v1_episode({"episode_id": "old1", "task_family": "F", "task_variant": "v", "origin": "observed", "partition": "heldout"})
    ok = R.upgrade_v1_episode({"episode_id": "old2", "task_family": "F", "task_variant": "v", "origin": "observed"}, role="validation")
    assert R.validate("episode", ok)["partition"] == "validation"
    # other lanes (observer/lineage style) keep writing ordinary non-eligible episodes without any registry
    assert R.put_episode(store, {"episode_id": "obs1", "goal_id": "g1", "environment_id": "env-sim", "task_family": "F", "task_variant": "obs1", "partition": "synthetic_development",
                                 "origin": "simulated", "verdict": "passed", "experiment_id": "e1"})["train_eligible"] is False


def test_failed_idea_signature_consulted(store):
    r = R.failed_idea_record("skill", "Compile skills, top-3!", "F1", ["c1", "c2"], "negative")
    R.put_record(store, "failed_idea_index", r)
    assert R.failed_signature("skill", "  compile   SKILLS top 3 ", "F1") == r["signature"]
    assert [x["candidate_ids"] for x in R.consult_failed(store, "skill", "compile skills (top 3)", "F1")] == [["c1", "c2"]]
    assert R.consult_failed(store, "memory", "compile skills top 3", "F1") == []


# =============================================================== X2 protocol: shared synthetic world
def prereg_doc(**over):
    d = {"prereg_id": "pre-a1", "experiment_id": "exp-a1", "hypothesis": "synthetic: B3 beats B0, B1 and B2", "arms": ["B0", "B1", "B2", "B3"],
         "cohorts": {"validation": COHORT_ID["validation"], "old": COHORT_ID["old"], "protected": "ps-a1", "final": COHORT_ID["final"]}, "n_tasks": 8, "seeds_per_task": 2,
         "analysis": {"unit": "task", "cluster": "family_module", "test": "exact_sign_test_or_paired_bootstrap", "interval": 0.90, "bootstrap_resamples": 400, "min_clusters": 2},
         "promote_if": {"validation_gain_lower_bound_gt": 0.0, "old_cohort_decline_upper_bound_lt": "delta", "protected_regression_failures_eq": 0,
                        "wall_time_ratio_lt": 1.2, "active_context_tokens_ratio_lt": 1.2, "final_cohort_point_estimate_gt": 0.0, "resource_tradeoff": None},
         "stop_rule": "fixed_n", "aa_noise_ref": "aa-1", "analysis_script_sha256": P.analysis_script_sha256(), "incumbent_arm": "B0", "candidate_arm": "B3",
         "required_superiority_over": ["B1", "B2"], "candidate_id": "cand-b3"}
    return {**d, **over}


PASS = {"validation": {"B0": {"t0", "t2"}, "B1": {"t0", "t2", "t4"}, "B2": {"t0", "t2", "t6"}, "B3": set(VAL)},
        "old": {"B0": set(OLD), "B3": set(OLD)}, "protected": {"B3": set(PROT)}, "final": {"B0": set(), "B1": {"f0"}, "B2": {"f1"}, "B3": set(FIN)}}
COST = {"B0": (10.0, 100), "B1": (20.0, 100), "B2": (10.0, 150), "B3": (11.0, 110)}
M0 = lambda: full_manifest()
M1 = lambda: full_manifest(parent=M0()["manifest_id"], router_revision="rt-next")


def write_ep(store, exp, arm, cohort, task, seed, passed, cost=None, admit=True, reason="assertion_failed", fault=None, **kw):
    """Experiment episodes are bound the way the candidate record says: B3 (candidate arm) carries the to-manifest, the candidate source and an
    output artifact naming that source; B0 (incumbent arm) carries the from-manifest. `fault` perturbs exactly one binding (tests)."""
    ref = store.put_artifact({"wall_s": cost[0], "active_context_tokens": cost[1]}) if cost else None
    extra = {}
    if exp == "exp-a1" and arm == "B3":
        out_src = OTHER_SRC if fault == "output_source" else SRC
        out = [] if fault == "no_output" else [store.put_artifact({"kind": "synthetic_output", "task": task, "seed": seed, "source_manifest_ref": out_src})]
        extra = {"manifest_id": M1()["manifest_id"] if not (fault == "mixed_to" and task == "t0" and seed == 11 and cohort == "validation") else M0()["manifest_id"],
                 "source_revision_and_digest": OTHER_SRC if (fault == "episode_source" and task == "t1") else SRC, "outcome_refs": out}
    elif exp == "exp-a1" and arm == "B0":
        extra = {"manifest_id": M1()["manifest_id"] if fault == "incumbent_manifest" else M0()["manifest_id"]}
    e = episode(f"{exp}-{arm}-{cohort}-{task}-{seed}", task_family=FAMS[task], task_variant=task, partition=cohort, experiment_id=exp, arm=arm, seed=seed,
                verdict="passed" if passed else "failed", checker_reason_code=None if passed else reason, resource_metrics_ref=ref, **extra, **kw)
    return (P.admit_episode if admit else R.put_episode)(store, e)


def seed_candidate(store, **over):
    """Incumbent + target manifests, the candidate's source artifact and the candidate record (all must exist before the prereg commit)."""
    for m in (M0(), M1()): M.put_manifest(store, m)
    store.put_artifact(SRC_OBJ)
    return R.put_record(store, "candidate", {"candidate_id": "cand-b3", "change_target": "skill", "patch_or_artifact_ref": SRC, "base_manifest_id": M0()["manifest_id"],
                                             "prereg_ref": "pre-a1", **over})


def seed_world(store, fault=None, run=True):
    """Synthetic world in the REQUIRED order: manifests -> candidate -> A/A -> frozen cohorts + protected set -> prereg commit -> final ledger -> runs.
    fault in {None, candidate_base, episode_source, output_source, no_output, mixed_to, incumbent_manifest}."""
    m0, m1 = M0(), M1()
    for m in (m0, m1): M.put_manifest(store, m)
    base = full_manifest(router_revision="rt-unrelated")["manifest_id"] if fault == "candidate_base" else m0["manifest_id"]
    if fault == "candidate_base": M.put_manifest(store, full_manifest(router_revision="rt-unrelated"))
    store.put_artifact({"kind": "synthetic_source", "rev": "other"})
    if fault != "unstored_source": store.put_artifact(SRC_OBJ)
    R.put_record(store, "candidate", {"candidate_id": "cand-b3", "change_target": "skill", "patch_or_artifact_ref": SRC, "base_manifest_id": base, "prereg_ref": "pre-a1"})
    for sched, seeds in (("A", (101, 102)), ("B", (201, 202))):
        for t in VAL:
            for k, sd in enumerate(seeds):
                write_ep(store, "aa-" + sched, "B0", "validation", t, sd, t in {"t0", "t2"} or (t == "t5" and sched == "A" and k == 0), cost=COST["B0"], admit=False)
    cluster_of = {t: f"{META[t][0]}/{META[t][1]}" for t in VAL}
    P.store_aa_noise(store, P.aa_noise(P.rows_from_store(store, "aa-A"), P.rows_from_store(store, "aa-B"), aa_id="aa-1", cohort="validation", tasks=VAL, seeds_per_task=2,
                                       resamples=400, cluster_of=cluster_of))
    for role, names in (("validation", VAL), ("old", OLD), ("final", FIN)):
        assert P.put_cohort(store, role, cohort_tasks(names))["id"] == COHORT_ID[role]
    P.store_protected_set(store, {"protected_set_id": "ps-a1", "members": PROT, "seeds_per_task": 2})
    P.commit_prereg(store, prereg_doc(), clock=lambda: 1_800_000_000.0)
    P.consume_final_cohort(store, COHORT_ID["final"], "exp-a1", clock=lambda: 1_800_000_100.0)
    if run:
        for cohort, arms in PASS.items():
            for arm, passing in arms.items():
                for t in EXPECTED[cohort]:
                    for sd in SEEDS:
                        write_ep(store, "exp-a1", arm, cohort, t, sd, t in passing, cost=COST[arm], fault=fault)
    if fault == "tampered_source": (store.root / SRC).write_bytes(b'{"kind":"synthetic_source","rev":"TAMPERED"}')  # after the freeze: the source changed under the same ref
    return {"m0": m0, "m1": m1}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = Store(tmp_path_factory.mktemp("world") / "store")
    seed_world(s)
    yield s
    s.close()


def world_rows(world):
    return P.rows_from_store(world, "exp-a1")


def decide_with(world, rows=None, prereg=None, **kw):
    pre = prereg or R.get_record(world, "prereg", "pre-a1")
    args = dict(aa=R.get_record(world, "aa_noise", "aa-1"), cohorts=P.resolve_cohorts(world, pre), ledger=R.get_record(world, "holdout_ledger", COHORT_ID["final"]),
                prereg_order=P.verify_prereg_order(world, "pre-a1")["ok"], binding=P.verify_candidate_binding(world, pre["prereg_id"]), label=LABEL)
    args.update(kw)
    return P.decide(pre, rows if rows is not None else world_rows(world), **args)


def committed(doc):
    body = R.validate("prereg", doc)
    body["committed_at"], body["prereg_sha256"] = "2027-01-15T00:00:00Z", P.prereg_hash(body)
    return body


def test_x2_baseline_world_meets_criteria_but_never_promotes(world):
    d = decide_with(world)
    assert d["outcome"] == "meets_criteria", [c for c in d["criteria"] if c["state"] != "pass"]
    assert d["promoted"] is False and d["label"] == LABEL and "none" in d["authority"] and d["unregistered"]["rows"] == 0
    assert {c["id"] for c in d["criteria"]} >= {"validation_gain_vs_B0", "validation_gain_vs_B1", "validation_gain_vs_B2", "old_cohort_non_inferiority", "protected_regressions",
                                                "final_cohort_custody", "frozen_cohorts", "candidate_binding", "prereg_structure"}
    assert d["acceptance_scope"] == sorted({META[t][0] for t in FIN})
    c = d["comparisons"]["validation:B3-B1"]
    assert c["n_tasks"] == 8 and c["se_cluster"] is not None and c["n_clusters"] == 4 and c["sign_test_p"] < 0.1


def test_x2_02_prereg_hash_precedes_first_candidate_run_and_is_immutable(world, store):
    order = P.verify_prereg_order(world, "pre-a1")
    assert order["ok"] and order["prereg_seq"] < order["first_run_seq"]
    pre = R.get_record(world, "prereg", "pre-a1")
    assert pre["committed_at"].startswith("2027-01-15") and pre["prereg_sha256"] == P.prereg_hash(pre)
    assert P.commit_prereg(world, prereg_doc())["prereg_sha256"] == pre["prereg_sha256"]
    with pytest.raises(R.RecordConflict):
        P.commit_prereg(world, prereg_doc(hypothesis="moved goalposts"))
    with pytest.raises(P.ProtocolError):
        P.commit_prereg(world, prereg_doc(committed_at="2020-01-01T00:00:00Z"))
    # fresh store: every freeze dependency is required BEFORE the commit; a run recorded early is refused by admit and flagged by the order check
    with pytest.raises(P.ProtocolError, match="aa_noise_ref"):
        P.commit_prereg(store, prereg_doc())
    seed_candidate(store)
    P.store_aa_noise(store, R.get_record(world, "aa_noise", "aa-1"))
    with pytest.raises(P.ProtocolError, match="cohorts.validation is not a stored"):
        P.commit_prereg(store, prereg_doc())
    for role, names in (("validation", VAL), ("old", OLD), ("final", FIN)): P.put_cohort(store, role, cohort_tasks(names))
    P.store_protected_set(store, {"protected_set_id": "ps-a1", "members": PROT, "seeds_per_task": 2})
    with pytest.raises(P.ProtocolError, match="no committed prereg"):
        write_ep(store, "exp-a1", "B3", "validation", "t0", 11, True)
    write_ep(store, "exp-a1", "B3", "validation", "t0", 11, True, admit=False)  # a rogue direct write
    P.commit_prereg(store, prereg_doc())
    bad = P.verify_prereg_order(store, "pre-a1")
    assert bad["ok"] is False and any("before the prereg" in v for v in bad["violations"])
    assert decide_with(store, rows=P.rows_from_store(store, "exp-a1"), prereg=R.get_record(store, "prereg", "pre-a1"), prereg_order=False, aa=R.get_record(store, "aa_noise", "aa-1"), ledger=None)["outcome"] == "rejected"
    # freeze-order violation: a cohort stored AFTER the prereg does not count as frozen before it
    late = Store(store.root.parent / "late")
    try:
        seed_candidate(late)
        P.store_aa_noise(late, R.get_record(world, "aa_noise", "aa-1"))
        for role, names in (("validation", VAL), ("old", OLD)): P.put_cohort(late, role, cohort_tasks(names))
        with pytest.raises(P.ProtocolError, match="cohorts.final"):
            P.commit_prereg(late, prereg_doc())
    finally:
        late.close()


def test_prereg_commit_rules(world, store):
    for over, msg in ((dict(stop_rule="successive_halving"), "fixed_n"), (dict(analysis_script_sha256=SHA("other")), "analysis_script_sha256"),
                      (dict(required_superiority_over=["B1"]), "A1 rule"), (dict(candidate_arm="B9"), "not among"), (dict(hypothesis=None), "hypothesis"),
                      (dict(candidate_id="no-such"), "no stored candidate"), (dict(n_tasks=9), "n_tasks"),
                      (dict(promote_if={**prereg_doc()["promote_if"], "protected_regression_failures_eq": 1}), "must be 0"),
                      (dict(promote_if={**prereg_doc()["promote_if"], "validation_gain_lower_bound_gt": -0.5}), ">= 0"),
                      (dict(analysis={**prereg_doc()["analysis"], "min_clusters": 5}), "fewer clusters"),
                      (dict(analysis={**prereg_doc()["analysis"], "min_clusters": None}), "min_clusters")):
        with pytest.raises(P.ProtocolError, match=msg):
            P.commit_prereg(world, prereg_doc(prereg_id="pre-x", **over))
    with pytest.raises(P.ProtocolError):  # final cohort already consumed by another experiment
        P.commit_prereg(world, prereg_doc(prereg_id="pre-other", experiment_id="exp-other"))
    with pytest.raises(R.RecordConflict):
        P.consume_final_cohort(world, COHORT_ID["final"], "exp-other")
    assert P.consume_final_cohort(world, COHORT_ID["final"], "exp-a1")["duplicate"]
    with pytest.raises(P.ProtocolError, match="not a stored final cohort"):
        P.consume_final_cohort(world, COHORT_ID["old"], "exp-a1")


def test_f05_direct_prereg_write_cannot_bypass_commit_rules(world):
    doc = prereg_doc(prereg_id="pre-rogue", required_superiority_over=[])
    with pytest.raises(P.ProtocolError, match="A1 rule"):
        P.commit_prereg(world, doc)
    rogue = committed(doc)
    with pytest.raises(R.RecordError, match="owning module API"):
        R.put_record(world, "prereg", rogue)
    # even a prereg that skipped commit (hand-built body) cannot meet criteria: decide re-validates the structure
    rows = [{**r, "status": "passed", "reason": None} if (r["arm"] == "B1" and r["cohort"] == "validation") else r for r in world_rows(world)]
    d = decide_with(world, rows=rows, prereg=rogue)
    assert d["outcome"] == "rejected" and any(c["id"] == "prereg_structure" and c["state"] == "fail" for c in d["criteria"])
    weak = committed(prereg_doc(stop_rule="successive_halving", prereg_id="pre-weak"))
    assert decide_with(world, prereg=weak)["outcome"] == "rejected"
    tampered = {**R.get_record(world, "prereg", "pre-a1"), "n_tasks": 7}
    assert decide_with(world, prereg=tampered)["outcome"] == "rejected"


def test_x2_01_aa_data_does_not_promote(world):
    aa = R.get_record(world, "aa_noise", "aa-1")
    assert aa["diagnostic_only"] is True and aa["n_tasks"] == 8 and aa["flaky_tasks"] == [{"task": "t5", "reason": "aa_flaky", "rate_a": 0.5, "rate_b": 0.0}]
    assert aa["se_cluster"] is not None and aa["sd_paired_diff"] is not None
    pre = R.get_record(world, "prereg", "pre-a1")
    d = P.decide(pre, [], aa=aa, cohorts=P.resolve_cohorts(world, pre), diagnostic=True)
    assert d["outcome"] == "diagnostic_only" and d["promoted"] is False
    rows = []  # data-driven: candidate arm = the other seed schedule of the SAME incumbent; baselines are the same run
    for sched, arm in (("A", "B0"), ("B", "B3")):
        rows += [{**r, "arm": arm, "seed": 11 + r["seed"] % 2} for r in P.rows_from_store(world, "aa-" + sched)]
    for base in ("B1", "B2"):
        rows += [{**r, "arm": base, "seed": 11 + r["seed"] % 2} for r in P.rows_from_store(world, "aa-A")]
    out = decide_with(world, rows=rows)
    assert out["outcome"] != "meets_criteria"
    assert next(c for c in out["criteria"] if c["id"] == "validation_gain_vs_B0")["state"] in ("inconclusive", "fail")


def test_a1_b3_must_beat_b1_and_b2_not_merely_b0(world):
    rows = [{**r, "status": "passed", "reason": None} if (r["arm"] == "B1" and r["cohort"] == "validation") else r for r in world_rows(world)]
    d = decide_with(world, rows=rows)
    st = {c["id"]: c["state"] for c in d["criteria"]}
    assert st["validation_gain_vs_B0"] == "pass" and st["validation_gain_vs_B1"] in ("fail", "inconclusive") and d["outcome"] != "meets_criteria" and d["acceptance_scope"] == []


def test_x4_04_net_gain_with_one_protected_failure_is_rejected(world):
    rows = world_rows(world)
    flipped = [{**r, "status": "failed", "reason": "regression"} if (r["cohort"] == "protected" and r["task_id"] == "p1" and r["seed"] == 12) else r for r in rows]
    d = decide_with(world, rows=flipped)
    st = {c["id"]: c for c in d["criteria"]}
    assert st["validation_gain_vs_B0"]["state"] == "pass" and st["final_point_estimate_vs_B0"]["state"] == "pass"
    assert st["protected_regressions"]["state"] == "fail" and st["protected_regressions"]["detail"]["failed_tasks"] == ["p1"] and d["outcome"] == "rejected"
    for status, reason in (("aborted", "aborted:timeout"), ("ineligible", "human_intervened"), ("inconclusive", "x")):
        r2 = [{**r, "status": status, "reason": reason} if (r["cohort"] == "protected" and r["task_id"] == "p0" and r["seed"] == 11) else r for r in rows]
        assert decide_with(world, rows=r2)["outcome"] == "rejected"


def test_f06_task_lists_frozen_before_results_and_unregistered_rows_block(world):
    rows = [{**r, "status": "failed", "reason": "regression"} if (r["cohort"] == "protected" and r["task_id"] == "p1") else r for r in world_rows(world)]
    assert decide_with(world, rows=rows)["outcome"] == "rejected"
    picked = {**EXPECTED, "protected": ["p0", "p2"]}  # caller drops the failing protected task after seeing results
    d = decide_with(world, rows=rows, expected_tasks=picked)
    assert d["outcome"] == "rejected" and next(c for c in d["criteria"] if c["id"] == "caller_task_lists_match_frozen")["state"] == "fail"
    d2 = decide_with(world, expected_tasks={**EXPECTED, "validation": VAL[:6]})  # shrinking the validation cohort cannot rescue anything either
    assert d2["outcome"] != "meets_criteria"
    # rows for tasks/arms/cohorts outside the frozen registry are counted with reason codes and block acceptance (never silently dropped)
    extra = [{"episode_id": "u1", "cohort": "validation", "task_id": "t-new", "family": "x", "arm": "B3", "seed": 11, "attempt": 0, "status": "failed", "reason": "regression", "wall_s": 1.0, "tokens": 1},
             {"episode_id": "u2", "cohort": "smoke", "task_id": "s0", "family": "x", "arm": "B3", "seed": 11, "attempt": 0, "status": "aborted", "reason": "aborted:oom", "wall_s": None, "tokens": None},
             {"episode_id": "u3", "cohort": "validation", "task_id": "t0", "family": "x", "arm": "B9", "seed": 11, "attempt": 0, "status": "passed", "reason": None, "wall_s": 1.0, "tokens": 1}]
    d3 = decide_with(world, rows=world_rows(world) + extra)
    assert d3["outcome"] == "rejected" and d3["unregistered"]["rows"] == 3
    assert d3["unregistered"]["by_cohort_arm_status_reason"] == {"validation/B3/failed/regression": 1, "smoke/B3/aborted/aborted:oom": 1, "validation/B9/passed/none": 1}
    # a cohort that no longer matches its content address, or a protected set that is not the preregistered one, is a failed criterion
    pre = R.get_record(world, "prereg", "pre-a1"); coh = P.resolve_cohorts(world, pre)
    swapped = {**coh, "validation": {**coh["validation"], "tasks": coh["validation"]["tasks"][:-1]}}
    assert decide_with(world, cohorts=swapped)["outcome"] == "rejected"
    assert decide_with(world, cohorts={**coh, "protected": {**coh["protected"], "protected_set_id": "ps-other"}})["outcome"] == "rejected"
    assert decide_with(world, cohorts={**coh, "old": None})["outcome"] == "pending"
    # stored analysis is bound to the frozen lists; a caller list is refused
    with pytest.raises(P.ProtocolError, match="caller task lists differ"):
        P.store_analysis(world, "an-picked", "pre-a1", expected_tasks=picked, label=LABEL)
    # tampering with a stored cohort is caught by hash verification on read
    key = R.record_key("cohort", COHORT_ID["old"]); rec = world.get(key); rec["tasks"] = rec["tasks"][:-1]; world.set(key, rec)
    assert P.resolve_cohorts(world, pre)["old"].get("_error")
    assert decide_with(world, cohorts=P.resolve_cohorts(world, pre))["outcome"] == "rejected"
    rec["tasks"] = coh["old"]["tasks"]; world.set(key, rec)
    assert not P.resolve_cohorts(world, pre)["old"].get("_error")


def test_f07_two_cluster_bootstrap_alone_cannot_meet_criteria(world):
    pre = committed(prereg_doc(n_tasks=2))
    out = decide_with(world, prereg=pre, expected_tasks={**EXPECTED, "validation": ["t1", "t3"]})
    cmp_ = out["comparisons"]["validation:B3-B0"]
    assert cmp_["sign_test_p"] >= 0.10 and cmp_["ci"][0] > 0 and out["outcome"] != "meets_criteria"  # bootstrap alone would pass; exact p = 0.5 blocks
    assert next(c for c in out["criteria"] if c["id"] == "validation_gain_vs_B0")["state"] == "inconclusive"
    # the precommitted minimum cluster count also blocks: 4 clusters < min_clusters=5 -> inconclusive, never pass
    five = committed(prereg_doc(analysis={**prereg_doc()["analysis"], "min_clusters": 5}))
    d = decide_with(world, prereg=five)
    assert d["outcome"] != "meets_criteria" and next(c for c in d["criteria"] if c["id"] == "validation_gain_vs_B0")["state"] == "inconclusive"
    assert next(c for c in d["criteria"] if c["id"] == "old_cohort_non_inferiority")["state"] == "inconclusive"


def test_f12_family_module_clusters_need_bound_metadata_never_task_family(world, store):
    # no module metadata on the frozen cohort -> family_module analysis cannot even be preregistered
    bare = Store(store.root.parent / "bare")
    try:
        seed_candidate(bare)
        P.store_aa_noise(bare, R.get_record(world, "aa_noise", "aa-1"))
        ids = {r: P.put_cohort(bare, r, cohort_tasks(n, with_module=False))["id"] for r, n in (("validation", VAL), ("old", OLD), ("final", FIN))}
        P.store_protected_set(bare, {"protected_set_id": "ps-a1", "members": PROT, "seeds_per_task": 2})
        doc = prereg_doc(cohorts={**prereg_doc()["cohorts"], **ids})
        with pytest.raises(P.ProtocolError, match="family_module clustering needs module metadata"):
            P.commit_prereg(bare, doc)
        doc["analysis"] = {**doc["analysis"], "cluster": "task_family"}  # honest alternative: label it what it is
        assert P.commit_prereg(bare, doc)["prereg_sha256"]
    finally:
        bare.close()
    # clusters come from the frozen cohort, not from whatever task_family the episodes claim
    rows = [{**r, "family": "ALL-THE-SAME"} for r in world_rows(world)]
    assert _json(decide_with(world, rows=rows)["comparisons"]) == _json(decide_with(world)["comparisons"])
    pre = R.get_record(world, "prereg", "pre-a1"); coh = P.resolve_cohorts(world, pre)
    one = {**coh, "validation": {**coh["validation"], "tasks": [{**t, "module": "same", "family": "same"} for t in coh["validation"]["tasks"]]}}
    d = P.decide(pre, world_rows(world), aa=R.get_record(world, "aa_noise", "aa-1"), cohorts=one)  # digest no longer matches -> frozen cohort fails
    assert d["outcome"] == "rejected"


def test_missing_or_unknown_evidence_is_pending_never_acceptance(world):
    rows = world_rows(world)
    cases = {"final rows missing": [r for r in rows if r["cohort"] != "final"], "a validation run missing": [r for r in rows if not (r["cohort"] == "validation" and r["arm"] == "B2" and r["task_id"] == "t3" and r["seed"] == 11)],
             "unknown wall time": [{**r, "wall_s": None} if (r["arm"] == "B3" and r["cohort"] == "validation" and r["task_id"] == "t1" and r["seed"] == 11) else r for r in rows],
             "unknown tokens": [{**r, "tokens": None} if (r["arm"] == "B0" and r["cohort"] == "validation") else r for r in rows],
             "failure without reason code": [{**r, "status": "failed", "reason": None} if (r["arm"] == "B0" and r["cohort"] == "validation" and r["task_id"] == "t1") else r for r in rows],
             "pending run": [{**r, "status": "pending"} if (r["arm"] == "B3" and r["cohort"] == "validation" and r["task_id"] == "t0" and r["seed"] == 11) else r for r in rows]}
    for name, rs in cases.items():
        d = decide_with(world, rows=rs)
        assert d["outcome"] == "pending", (name, d["outcome"], d["reasons"])
    assert decide_with(world, ledger=None)["outcome"] == "pending" and decide_with(world, aa=None)["outcome"] == "pending"
    assert decide_with(world, prereg_order=None)["outcome"] == "pending" and decide_with(world, binding=None)["outcome"] == "pending"
    d = decide_with(world, rows=cases["unknown wall time"])
    assert next(c for c in d["criteria"] if c["id"] == "wall_time_ratio")["detail"]["ratio"] is None
    slow = [{**r, "wall_s": r["wall_s"] * 3} if (r["arm"] == "B3" and r["cohort"] == "validation") else r for r in world_rows(world)]
    assert decide_with(world, rows=slow)["outcome"] == "rejected"


def test_x2_04_denominators_keep_failed_aborted_ineligible_with_reasons(world):
    rows = world_rows(world)
    rows = [{**r, "status": "aborted", "reason": "aborted:oom"} if (r["arm"] == "B3" and r["cohort"] == "validation" and r["task_id"] == "t7" and r["seed"] == 11) else r for r in rows]
    rows = [{**r, "status": "ineligible", "reason": "human_intervened"} if (r["arm"] == "B3" and r["cohort"] == "validation" and r["task_id"] == "t6" and r["seed"] == 11) else r for r in rows]
    den = P.denominators(rows, "validation", "B3", VAL, 2)
    assert den["expected"] == 16 and den["recorded"] == 16 and den["missing"] == 0 and den["passed"] == 14
    assert den["aborted"] == 1 and den["ineligible"] == 1 and den["reasons"] == {"aborted:oom": 1, "human_intervened": 1}
    assert decide_with(world, rows=rows)["denominators"]["validation/B3"] == den
    assert P.denominators([r for r in rows if r["task_id"] != "t0"], "validation", "B3", VAL, 2)["missing"] == 2
    e = R.validate("episode", episode("hi", human_intervened=True, partition="validation"))
    assert P.episode_row(e)["status"] == "ineligible" and P.episode_row(e)["reason"] == "human_intervened" and "cluster" not in P.episode_row(e)
    assert P.episode_row({**e, "human_intervened": False, "secret_scan": "hit"})["reason"] == "secret_hit"


def test_x2_03_stored_analysis_reproduces_exactly(world):
    out = P.store_analysis(world, "an-1", "pre-a1", expected_tasks=EXPECTED, label=LABEL)
    rec = R.get_record(world, "analysis_result", "an-1")
    assert rec["decision"]["outcome"] == "meets_criteria" and rec["analysis_script_sha256"] == P.analysis_script_sha256() and rec["expected_tasks"] == EXPECTED
    assert set(rec["cohort_digests"]) == {"validation", "old", "protected", "final"}
    assert P.reproduce(world, "an-1") == {"reproduced": True, "analysis_script_sha256_matches": True}
    assert _json(decide_with(world)) == _json(decide_with(world))
    write_ep(world, "exp-a1", "B3", "validation", "t0", 13, True, cost=COST["B3"], admit=False)  # later evidence does not change a stored analysis
    assert P.reproduce(world, "an-1")["reproduced"] is True
    key = R.record_key("episode", "exp-a1-B3-validation-t1-11"); rec_e = world.get(key); rec_e["verdict"] = "failed"; world.set(key, rec_e)
    with pytest.raises(R.RecordError):
        P.reproduce(world, "an-1")
    rec_e["verdict"] = "passed"; world.set(key, rec_e)
    assert P.reproduce(world, "an-1")["reproduced"] and out["duplicate"] is False


def test_protected_set_derivation_logs_flaky_and_preserves_parent(world):
    aa = R.get_record(world, "aa_noise", "aa-1")
    rows = []
    for t in VAL:
        for sd in (1, 2):
            rows.append({"cohort": "validation", "task_id": t, "family": META[t][0], "arm": "B0", "seed": sd, "attempt": 0,
                         "status": "passed" if t in {"t0", "t2", "t5"} else "failed", "reason": None if t in {"t0", "t2", "t5"} else "x", "wall_s": 1.0, "tokens": 1})
    ps = P.derive_protected_set(rows, aa, protected_set_id="ps1", cohort="validation", tasks=VAL, seeds_per_task=2)
    assert ps["members"] == ["t0", "t2"] and {"task": "t5", "reason": "aa_flaky"} in ps["excluded"] and {"task": "t1", "reason": "incumbent_not_all_seeds_passed"} in ps["excluded"]
    P.store_protected_set(world, ps)
    shrunk = [r for r in rows if r["task_id"] != "t2"] + [{**r, "status": "failed", "reason": "r"} for r in rows if r["task_id"] == "t2"]
    ps2 = P.derive_protected_set(shrunk, aa, protected_set_id="ps2", cohort="validation", tasks=VAL, seeds_per_task=2, parent=ps)
    assert ps2["parent_id"] == "ps1" and ps2["dropped_from_parent"] == [{"task": "t2", "reason": "incumbent_not_all_seeds_passed"}] and ps2["carried_forward"] == ["t0"]
    assert R.get_record(world, "protected_set", "ps1")["members"] == ["t0", "t2"]
    with pytest.raises(P.ProtocolError):
        P.derive_protected_set(rows[:-1], aa, protected_set_id="ps3", cohort="validation", tasks=VAL, seeds_per_task=2)


def test_statistics_and_scope_limits():
    assert round(P.detectable_gain(30, 0.15), 3) == 0.176 and round(P.detectable_gain(60, 0.30), 3) == 0.186 and round(P.detectable_gain(240, 0.15), 3) == 0.069
    assert P.exact_sign_p(8, 0) == pytest.approx(2 / 256) and P.exact_sign_p(0, 0) == 1.0 and P.exact_sign_p(4, 4) == 1.0
    rows = [{"cohort": "validation", "task_id": t, "family": "F", "arm": a, "seed": 1, "attempt": 0, "status": "passed" if a == "B3" else "failed",
             "reason": None if a == "B3" else "x", "wall_s": 1.0, "tokens": 1} for t in ("a", "b") for a in ("B0", "B3")]
    an = P.paired_analysis(rows, "validation", "B0", "B3", ["a", "b"], 1, 0.9, 100, "k", cluster_of={"a": "F/m", "b": "F/m"})
    assert an["mean_diff"] == 1.0 and an["ci"] is None and an["se_cluster"] is None and an["n_clusters"] == 1
    assert P.paired_analysis(rows, "validation", "B0", "B3", ["a", "b"], 1, 0.9, 100, "k", cluster_of={"a": "F/m"})["problems"][0]["code"] == "cluster_metadata_missing"
    aa = {"se_cluster": 0.01, "se_task": 0.02}
    assert P.rollback_check({"a": 1.0, "b": 0.0}, {"a": 1.0, "b": 0.04}, aa)["outcome"] == "matches"
    assert P.rollback_check({"a": 1.0}, {"a": 0.5}, aa)["outcome"] == "mismatch" and P.rollback_check({"a": 1.0}, {}, aa)["outcome"] == "pending"


# =============================================================== X4 manifest + pointer authority + candidate/source binding
def full_manifest(parent=None, **over):
    f = {"parent_manifest_id": parent, "created_at": "2026-12-06T00:00:00Z", "base_model": {"name": "m", "file_sha256": SHA("model"), "quantization": "q4", "backend": "b", "backend_version": "1"},
         "adapter": {}, "harness": {"git_commit": "a" * 40, "dirty": False}, "skills": {"registry_commit": "b" * 40, "enabled_skill_ids": ["s1"]},
         "memory": {"snapshot_id": "mem1", "policy_revision": "r1"}, "router_revision": "rt1", "selector_revision": None, "improver_revision": None,
         "inference_params": {"temperature": 0.0, "top_p": 1.0, "seed_policy": "fixed", "context_length": 8192}}
    return M.build_manifest({**f, **over})


def test_manifest_hash_body_and_mutation(store):
    m = full_manifest()
    assert m["manifest_id"] == M.manifest_hash(m) == full_manifest()["manifest_id"] and M.promotable_problems(m) == []
    assert full_manifest(router_revision="rt2")["manifest_id"] != m["manifest_id"]
    r = M.put_manifest(store, m); assert not r["duplicate"] and M.put_manifest(store, m)["duplicate"]
    assert M.verify_manifest(store, m["manifest_id"])["manifest_id"] == m["manifest_id"]
    with pytest.raises(R.RecordError):
        M.put_manifest(store, {**m, "router_revision": "swapped"})
    with pytest.raises(R.RecordError):
        M.put_manifest(store, full_manifest(parent=SHA("absent")))
    with pytest.raises(R.RecordError):
        M.build_manifest({"harness": {"git_commit": "XYZ", "dirty": False}})
    assert any("dirty" in p for p in M.promotable_problems(full_manifest(harness={"git_commit": "a" * 40, "dirty": True})))
    key = R.record_key("manifest", m["manifest_id"]); rec = store.get(key); rec["router_revision"] = "evil"; store.set(key, rec)
    with pytest.raises(R.RecordError):
        M.verify_manifest(store, m["manifest_id"])
    rec["router_revision"] = "rt1"; store.set(key, rec); assert M.verify_manifest(store, m["manifest_id"])
    ev = [e for e in store.events_after(key)][0]["envelope"]["after_ref"]
    (store.root / ev).write_bytes(b"{}")
    with pytest.raises(ValueError):
        M.verify_manifest(store, m["manifest_id"])


@pytest.mark.parametrize("fault,needle", [("candidate_base", "no episodes|manifest_id != candidate.base"), ("episode_source", "source_revision_and_digest != candidate source"),
                                           ("output_source", "carry a different source ref"), ("no_output", "do not carry the candidate source ref"),
                                           ("mixed_to", "share one non-null manifest_id"), ("incumbent_manifest", "incumbent episode"),
                                           ("tampered_source", "source artifact unreadable or tampered")])
def test_candidate_source_manifest_binding_faults_block_acceptance(tmp_path, fault, needle):
    s = Store(tmp_path / fault)
    try:
        seed_world(s, fault=fault)
        b = P.verify_candidate_binding(s, "pre-a1")
        assert b["ok"] is False and re.search(needle, "; ".join(b["problems"])), (fault, b["problems"])
        d, _, _ = P.analyze_experiment(s, "pre-a1", label=LABEL)
        assert d["outcome"] == "rejected" and next(c for c in d["criteria"] if c["id"] == "candidate_binding")["state"] == "fail"
    finally:
        s.close()


def test_pointer_authority_restart_atomic_swap_and_f10_binding(world, tmp_path):
    store = world
    cp = Checkpoints(store); cp.mark_fixture("pa02 synthetic fixture")
    m0, m1 = M0(), M1(); m2 = full_manifest(parent=m1["manifest_id"], router_revision="rt-3")
    M.put_manifest(store, m2); unrelated = full_manifest(parent=m0["manifest_id"], router_revision="rt-never-evaluated"); M.put_manifest(store, unrelated)
    assert M.active_manifest(store) is None and M.rollback_plan(store) == {"possible": False}
    boot = cp.save(M.activation_policy(m0, decision_id="bootstrap", fixture=True), {"bootstrap": True}, approved=True)
    cp.promote_fixture(boot)  # master/fixture path stands in for the supervisor: NOT this module
    assert M.active_manifest(store)["manifest_id"] == m0["manifest_id"]
    if R.get_record(store, "analysis_result", "an-1") is None: P.store_analysis(store, "an-1", "pre-a1", expected_tasks=EXPECTED, label=LABEL)
    dec = lambda did, **kw: R.put_record(store, "promotion_decision", {"decision_id": did, "candidate_id": "cand-b3", "from_manifest_id": m0["manifest_id"], "to_manifest_id": m1["manifest_id"],
                                                                        "prereg_ref": "pre-a1", "result_refs": ["an-1"], "protected_regression_result": "pass", "rationale": "synthetic fixture", **kw})
    dec("d1")
    before = M.pointer_state(store)
    prop = M.propose_activation(store, "d1", fixture=True)
    assert prop["promoted"] is False and M.pointer_state(store) == before and M.active_manifest(store)["manifest_id"] == m0["manifest_id"]
    for fn in (lambda: Checkpoints(store).promote(prop["checkpoint"]), lambda: Checkpoints(store).rollback(prop["checkpoint"])):
        with pytest.raises(ValueError):
            fn()
    assert M.pointer_state(store) == before and not any(hasattr(M, n) for n in ("promote", "set_active", "move_active", "activate"))
    # F10: an analysis cannot activate an unrelated manifest / unknown candidate / candidate with another base or prereg
    dec("d-unrel", to_manifest_id=unrelated["manifest_id"])
    dec("d-nocand", candidate_id="no-such-candidate")
    R.put_record(store, "candidate", {"candidate_id": "cand-other", "change_target": "skill", "patch_or_artifact_ref": SRC, "base_manifest_id": m1["manifest_id"], "prereg_ref": "pre-a1"})
    dec("d-base", candidate_id="cand-other")
    R.put_record(store, "candidate", {"candidate_id": "cand-otherpre", "change_target": "skill", "patch_or_artifact_ref": SRC, "base_manifest_id": m0["manifest_id"], "prereg_ref": "pre-zzz"})
    dec("d-prereg", candidate_id="cand-otherpre")
    dec("d-prot", protected_regression_result="fail")
    dec("d-stale", from_manifest_id=m1["manifest_id"], to_manifest_id=m2["manifest_id"])
    dec("d-noeval", result_refs=["missing-analysis"])
    for d in ("d-unrel", "d-nocand", "d-base", "d-prereg", "d-prot", "d-stale", "d-noeval", "nope"):
        with pytest.raises(R.RecordError):
            M.propose_activation(store, d, fixture=True)
    assert M.pointer_state(store) == before
    cp.promote_fixture(prop["checkpoint"])  # stand-in for the existing master/supervisor path
    assert M.active_manifest(store)["manifest_id"] == m1["manifest_id"] and M.rollback_plan(store)["restore_manifest_id"] == m0["manifest_id"]
    hashes = M.component_hashes(M.active_manifest(store)); root = store.root
    s2 = Store(root)
    try:
        assert M.component_hashes(M.active_manifest(s2)) == hashes and M.pointer_state(s2)["current_checkpoint"] == prop["checkpoint"]
    finally:
        s2.close()
    nxt = cp.save(M.activation_policy(m2, decision_id="d2", fixture=True), {"x": 1}, approved=True)
    pre = M.pointer_state(store); real = store.set
    def flaky(key, value):
        if key == "current_checkpoint": raise RuntimeError("supervisor killed mid-promotion")
        return real(key, value)
    store.set = flaky
    try:
        with pytest.raises(RuntimeError):
            cp.promote_fixture(nxt)
    finally:
        store.set = real
    assert M.pointer_state(store) == pre and M.active_manifest(store)["manifest_id"] == m1["manifest_id"]
    cp.promote_fixture(nxt); assert M.active_manifest(store)["manifest_id"] == m2["manifest_id"]


def test_modules_never_write_the_active_pointer_or_use_other_stores():
    for name in ("learning_manifest.py", "learning_protocol.py", "learning_records.py"):
        src = Path({"learning_manifest.py": M, "learning_protocol.py": P, "learning_records.py": R}[name].__file__).read_text(encoding="utf-8")
        code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
        assert not re.search(r"\.promote(_fixture)?\(|\._switch\(|\.rollback(_compatible)?\(|set\(\s*[\"']current_checkpoint|set\(\s*[\"']previous_checkpoint", code), name
        assert "sqlite3" not in code and "CREATE TABLE" not in code and "c5d" not in code.casefold(), name


def test_source_binding_walk_never_reads_hidden_or_unlisted_refs(tmp_path):
    """Sol seam: source discovery follows ONLY output_ref/check_refs/receipt_refs from the episode's outcome artifacts and reads source values only
    from top-level source keys. A frozen spec / case.hidden_refs / task data reachable through other fields must never be read."""
    class Spy(Store):
        reads = []
        def read_artifact(self, ref):
            Spy.reads.append(ref); return super().read_artifact(ref)
    s = Spy(tmp_path / "spy")
    try:
        oracle = s.put_artifact({"kind": "private_oracle", "answers": ["secret"], "source_manifest_ref": OTHER_SRC})
        frozen = s.put_artifact({"kind": "selection_comparison", "cases": [{"case_id": "c", "hidden_refs": [oracle], "refs": [oracle]}], "source_manifest_ref": OTHER_SRC})
        task_data = s.put_artifact({"kind": "task_data", "hidden_refs": [oracle]})
        receipt = s.put_artifact({"kind": "receipt", "source_manifest_ref": SRC, "case": {"hidden_refs": [oracle]}, "note_ref": oracle})
        out = s.put_artifact({"kind": "output", "task_data": task_data})
        check = s.put_artifact({"kind": "check", "output_ref": out, "receipt_refs": [receipt], "integrated_ref": oracle, "reconciled_sources": [oracle]})
        report = s.put_artifact({"kind": "report", "frozen_ref": frozen, "output_ref": out, "check_refs": [check], "hidden_refs": [oracle], "detail": {"deep": oracle}})
        memo, spy_before = {}, len(Spy.reads)
        vals, bad = P._source_values(s, [report], memo)
        assert vals == [SRC] and bad == []
        touched = set(Spy.reads[spy_before:])
        assert {report, check, out, receipt} == touched and not touched & {oracle, frozen, task_data}
        # a source ref nested in an unlisted sub-object, or reachable only via an unlisted key, is NOT a binding
        nested = s.put_artifact({"kind": "report", "meta": {"source_manifest_ref": SRC}, "other_ref": receipt})
        assert P._source_values(s, [nested], {}) == ([], [])
        # depth/shape guards: cycles and non-artifact strings are harmless
        loop = s.put_artifact({"kind": "x", "check_refs": ["ext:notartifact"], "output_ref": "artifacts/" + "9" * 64 + ".json"})
        v2, b2 = P._source_values(s, [loop], {})
        assert v2 == [] and b2 == ["artifacts/" + "9" * 64 + ".json"]
    finally:
        s.close()


def test_derived_candidacy_resolves_episodes_from_the_store(store):
    eligibility_env(store)
    verified_episode(store, "ok1")
    R.put_episode(store, episode("tn1", tainted=True))
    R.put_episode(store, episode("sp1", secret_scan="pending"))
    R.put_episode(store, episode("ch1", canary_scan="hit"))
    R.put_episode(store, episode("sh1", secret_scan="hit"))
    assert R.derived_candidacy(store, ["ok1"])["candidate_allowed"]
    stored_ok = R.get_record(store, "episode", "ok1")
    assert R.derived_candidacy(store, [stored_ok])["candidate_allowed"]  # a body equal to the stored record is fine
    # a STORED tainted episode supplied as untainted cannot bypass; neither can a body that differs in any field
    forged = {**R.get_record(store, "episode", "tn1"), "tainted": False}
    out = R.derived_candidacy(store, [forged])
    assert not out["candidate_allowed"] and out["reasons"] == ["supplied_body_differs_from_stored:tn1"]
    assert not R.derived_candidacy(store, [{**stored_ok, "task_variant": "other"}])["candidate_allowed"]
    assert not R.derived_candidacy(store, [R.get_record(store, "episode", "tn1")])["candidate_allowed"]  # stored tainted, unreviewed
    # nonexistent episodes, malformed bodies and non-episode inputs are refused (never trusted as supplied)
    for bad in ({**episode("ghost"), "tainted": False}, R.validate("episode", episode("ghost2")), {"episode_id": "ghost3"}, {}, 7, None, "ghost4"):
        out = R.derived_candidacy(store, [bad])
        assert not out["candidate_allowed"] and out["train_eligibility_changed"] is False, bad
    # missing/unknown/failed scans fail closed
    for i in ("sp1", "ch1", "sh1"):
        assert not R.derived_candidacy(store, [i])["candidate_allowed"], i
    # one bad source among good ones blocks the derived artifact
    assert not R.derived_candidacy(store, ["ok1", "tn1"])["candidate_allowed"]
    key = R.record_key("episode", "ok1"); rec = store.get(key); rec["tainted"] = True; store.set(key, rec)  # kv tamper -> unverifiable, not trusted
    assert not R.derived_candidacy(store, ["ok1"])["candidate_allowed"]


def test_candidate_source_artifact_is_read_and_verified_not_just_named(store, tmp_path):
    for m in (M0(), M1()): M.put_manifest(store, m)
    base = M0()["manifest_id"]
    def attempt(src, cid="cx", **kw):
        R.put_record(store, "candidate", {"candidate_id": cid, "change_target": "skill", "patch_or_artifact_ref": src, "base_manifest_id": base, **kw})
        return P.candidate_problems(store, R.get_record(store, "candidate", cid))
    assert attempt(None, "c-none")[0].startswith("candidate has no source binding")
    assert "not an artifact ref" in attempt("not-a-ref", "c-bad")[0] and "not an artifact ref" in attempt("artifacts/" + "ab" * 31 + ".json", "c-short")[0]
    missing = "artifacts/" + "c" * 64 + ".json"
    assert "unreadable or tampered" in attempt(missing, "c-missing")[0]  # well-formed, repeated by the episode too, but nothing exists
    good = store.put_artifact(SRC_OBJ)
    assert attempt(good, "c-good") == []
    (store.root / good).write_bytes(b'{"kind":"synthetic_source","rev":"changed"}')
    assert "unreadable or tampered" in attempt(good, "c-tamper")[0]
    for i, (obj, needle) in enumerate(((["not", "an", "object"], "non-empty JSON object"), ({}, "non-empty JSON object"), ("text", "non-empty JSON object"),
                                       ({"manifest_id": "0" * 64, "x": 1}, "unbuilt/invalid manifest"), ({"manifest_id": SHA("zz"), "x": 1}, "unbuilt/invalid manifest"))):
        assert needle in attempt(store.put_artifact(obj), f"c-shape{i}")[0], obj
    built = full_manifest(router_revision="as-source"); M.put_manifest(store, built)
    assert attempt(store.put_artifact(built), "c-built") == []  # a genuinely built manifest is an acceptable source
    # the incumbent must be a stored, verifying, built manifest
    p = attempt(store.put_artifact({"k": 1}), "c-nobase", base_manifest_id=SHA("absent"))
    assert any("base_manifest_id" in x for x in p)
    mk = R.record_key("manifest", base); mrec = store.get(mk); mrec["router_revision"] = "evil"; store.set(mk, mrec)
    assert any("base_manifest_id" in x for x in attempt(store.put_artifact({"k": 2}), "c-badbase"))
    mrec["router_revision"] = "rt1"; store.set(mk, mrec)
    # candidate training episode ids (when present) must be stored, trainable and outside the evaluated experiment
    eligibility_env(store); verified_episode(store, "tr1"); R.put_episode(store, episode("tr2", tainted=True))
    src2 = store.put_artifact({"k": 3})
    assert attempt(src2, "c-tr-ok", training_episode_ids=["tr1"]) == []
    assert any("not trainable" in x for x in attempt(src2, "c-tr-bad", training_episode_ids=["tr2"]))
    assert any("not a stored" in x for x in attempt(src2, "c-tr-ghost", training_episode_ids=["ghost"]))
    R.put_episode(store, episode("tr3", experiment_id="exp-a1"))
    assert any("not trainable" in x for x in attempt(src2, "c-tr-eval", training_episode_ids=["tr3"]))
    verified_episode(store, "tr4", experiment_id="exp-a1")
    assert any("belongs to the evaluated experiment" in x for x in P.candidate_problems(store, {**R.get_record(store, "candidate", "c-tr-ok"), "training_episode_ids": ["tr4"]}, "exp-a1"))


def test_commit_prereg_refuses_unreadable_candidate_source(tmp_path):
    s = Store(tmp_path / "nosrc")
    try:
        with pytest.raises(P.ProtocolError, match="candidate source artifact unreadable or tampered"):
            seed_world(s, fault="unstored_source")  # the ref is well-formed and repeated by every episode, but the artifact was never stored
        assert R.get_record(s, "prereg", "pre-a1") is None
    finally:
        s.close()
