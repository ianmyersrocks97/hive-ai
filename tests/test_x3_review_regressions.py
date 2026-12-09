"""PA-09 independent review regressions (synthetic engineering fixtures only; NOT measured learning).

Each xfail(strict=True) test asserts the SECURE behaviour and currently fails, reproducing one finding
(receipts/pa09/FINDINGS.md). When the owner fixes a finding the test XPASSes, strict mode turns that into a
failure, and the marker must be removed so the regression stays guarded.
"""
import pytest

from hive import learning_custody as C
from hive import learning_manifest as M
from hive import learning_protocol as P
from hive import learning_records as R
from hive.checkpoint_manager import Checkpoints
from hive.storage import Store

import test_learning_foundations as F  # PA-02's own synthetic world builders (read-only reuse)

xfail = lambda fid: pytest.mark.xfail(strict=True, reason=f"PA09 finding {fid} open")


def build_world(root, run=True):
    """PA-02's published fixture API (manifests -> candidate -> A/A -> frozen cohorts + protected set -> prereg -> ledger -> runs)."""
    s = Store(root)
    F.seed_world(s, run=run)
    return s


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = build_world(tmp_path_factory.mktemp("pa09-world") / "store")
    yield s
    s.close()


def committed(doc):
    body = R.validate("prereg", doc)
    body["committed_at"], body["prereg_sha256"] = "2027-01-15T00:00:00Z", P.prereg_hash(body)
    return body


def receipt_for(profile):
    rec = {"profile_sha256": profile["profile_sha256"], "evaluator_id": "eval",
           "attempts": [{"attack": a, "blocked": True, "evidence_ref": "fixture"} for a in sorted(C.ATTACKS)]}
    rec.update({k: True for k in ("actual_native_run", "hidden_custody_separate", "no_runtime_socket", "no_host_mounts",
                                  "canonical_absent", "checker_commitment_before_candidate", "candidate_children_exited",
                                  "evaluator_children_exited", "cleanup_confirmed")})
    return rec


# ---------------------------------------------------------------- custody (X3)
def test_selfattested_booleans_without_resolved_artifacts_are_refused():
    """v1 baseline proved claim-only eligibility; after the custody repair it must be a refusal."""
    p = C.profile(image_digest="sha256:" + "a" * 64)
    assert not C.evaluate_isolation_receipt(receipt_for(p), p, trusted_evaluators=["eval"], candidate_author="author")["eligible_isolation_evidence"]


def test_f01_weakened_profile_with_recomputed_digest_is_refused():
    p = C.profile(image_digest="sha256:" + "a" * 64)
    weak = {k: v for k, v in p.items() if k != "profile_sha256"}
    weak.update(network="bridge", runtime_socket=True, read_only_root=False, cap_drop=[],
                host_mounts=["//./pipe/docker_engine:/var/run/docker.sock"])
    weak["profile_sha256"] = C.digest(weak)
    out = C.evaluate_isolation_receipt(receipt_for(weak), weak, trusted_evaluators=["eval"], candidate_author="author")
    assert not out["eligible_isolation_evidence"]


def test_f02_attack_evidence_must_be_an_immutable_receipt_ref():
    p = C.profile(image_digest="sha256:" + "a" * 64)
    out = C.evaluate_isolation_receipt(receipt_for(p), p, trusted_evaluators=["eval"], candidate_author="author")
    assert not out["eligible_isolation_evidence"]  # evidence_ref "fixture" is not a content-addressed receipt


def test_f02b_malformed_attempts_yield_reasons_not_crash():
    p = C.profile(image_digest="sha256:" + "a" * 64)
    rec = dict(receipt_for(p), attempts=["read_evaluator"] * 5)
    assert not C.evaluate_isolation_receipt(rec, p, trusted_evaluators=["eval"])["eligible_isolation_evidence"]


def test_f08_truncating_access_ledger_does_not_reopen_final_cohort(tmp_path):
    s = Store(tmp_path / "custodian-fixture")
    try:
        C.commit_cohort(s, cohort_id="final-1", answers_sha256="a" * 64, checker_sha256="b" * 64,
                        canary_sha256="c" * 64, evaluator_id="e1", final=True)
        C.record_access(s, cohort_id="final-1", experiment_id="x1", evaluator_id="e1", at=1, purpose="final")
        s.set(C.PREFIX + "access/final-1", [])  # mutable kv list is the only single-use guard
        with pytest.raises(ValueError):
            C.record_access(s, cohort_id="final-1", experiment_id="x2", evaluator_id="e1", at=2, purpose="final")
    finally:
        s.close()


def test_f09_relative_path_to_checker_is_tainted():
    out = C.scan_trace([{"read": "..\\..\\evaluator\\answers.json"}], forbidden_paths=["C:/hive-work/evaluator"], canaries=[])
    assert not out["valid_episode"]


def test_f09b_canary_with_json_escaped_characters_is_detected():
    canary = 'CANARY"7\\Q'
    assert not C.scan_trace([{"prompt": "copied " + canary}], forbidden_paths=[], canaries=[canary])["valid_episode"]


# ---------------------------------------------------------------- records (X7 eligibility)
def test_f03_string_scopes_do_not_substring_match():
    ep = R.validate("episode", F.episode())
    goal = {"goal_id": "g1", "data_scopes": "synthetic_development_only", "allowed_environments": "env1-other"}
    out = R.eligibility(ep, goal, F.VERIFY())
    assert not out["train_eligible"]


def test_f03b_verification_without_receipt_binding_is_not_independent():
    ep = R.validate("episode", F.episode())
    forged = {"episode_id": "e1", "verdict": "passed", "independent": True, "verifier_id": "candidate-self", "evaluator_revision": "ev1"}
    assert not R.eligibility(ep, F.GOAL, forged)["train_eligible"]


def test_f04_restore_from_recomputes_or_refuses_eligibility(tmp_path):
    src, dst = Store(tmp_path / "src"), Store(tmp_path / "dst")
    try:
        body = R.validate("episode", dict(F.episode(), tainted=True, canary_scan="hit"))
        body["train_eligible"] = True
        with pytest.raises(R.RecordError):  # the API refuses to construct an impossible eligible body ...
            R._commit(src, [("episode", "e1", body)])
        # ... so forge the untrusted backup BELOW the API (synthetic only) and prove restore still never imports it
        key = R.record_key("episode", "e1")
        src.commit_in_txn(key, fence=None, event_id="forged", event_type="learning.episode.put",
                          mutate=lambda rec: rec.update(body), job_id=key, create=True)
        assert R.get_record(src, "episode", "e1")["train_eligible"] is True  # attack precondition really holds
        try:
            R.restore_from(dst, src)
        except R.RecordError:
            return
        restored = R.get_record(dst, "episode", "e1")
        assert restored["train_eligible"] is False and "tainted" in restored["eligibility_reasons"]
    finally:
        src.close(); dst.close()


# ---------------------------------------------------------------- protocol (X2)
def test_f05_direct_prereg_write_cannot_bypass_commit_rules(world):
    doc = F.prereg_doc(prereg_id="pre-rogue", required_superiority_over=[])
    with pytest.raises(P.ProtocolError, match="A1 rule"):
        P.commit_prereg(world, doc)
    rogue = committed(doc)
    rows = [{**r, "status": "passed", "reason": None} if (r["arm"] == "B1" and r["cohort"] == "validation") else r for r in F.world_rows(world)]
    try:
        R.put_record(world, "prereg", rogue)
    except R.RecordError:
        return
    assert F.decide_with(world, rows=rows, prereg=rogue)["outcome"] != "meets_criteria"


def test_f06_analysis_task_lists_are_bound_before_results(world):
    rows = [{**r, "status": "failed", "reason": "regression"} if (r["cohort"] == "protected" and r["task_id"] == "p1") else r
            for r in F.world_rows(world)]
    assert F.decide_with(world, rows=rows)["outcome"] == "rejected"  # honest task list
    picked = {**F.EXPECTED, "protected": ["p0", "p2"]}  # caller drops the failing protected task after seeing results
    assert F.decide_with(world, rows=rows, expected_tasks=picked)["outcome"] != "meets_criteria"


def test_f07_two_cluster_bootstrap_alone_cannot_meet_criteria(world):
    pre = committed(F.prereg_doc(n_tasks=2))
    out = F.decide_with(world, prereg=pre, expected_tasks={**F.EXPECTED, "validation": ["t1", "t3"]})
    sign = out["comparisons"]["validation:B3-B0"]["sign_test_p"]
    assert sign >= 0.10 and out["outcome"] != "meets_criteria"  # exact test p=0.5 must not be overridden


# ---------------------------------------------------------------- manifest (X4)
def test_f10_analysis_cannot_activate_an_unrelated_manifest(tmp_path):
    s = build_world(tmp_path / "store")
    try:
        cp = Checkpoints(s); cp.mark_fixture("pa09 synthetic fixture")
        m0 = F.full_manifest()
        unrelated = F.full_manifest(parent=m0["manifest_id"], router_revision="rt-never-evaluated")
        for m in (m0, unrelated): M.put_manifest(s, m)
        cp.promote_fixture(cp.save(M.activation_policy(m0, decision_id="bootstrap", fixture=True), {"bootstrap": True}, approved=True))
        P.store_analysis(s, "an-1", "pre-a1", label=F.LABEL)
        for did, cid in (("d-x", "no-such-candidate"), ("d-y", "cand-b3")):  # missing candidate; real candidate but never-evaluated target
            R.put_record(s, "promotion_decision", {"decision_id": did, "candidate_id": cid, "from_manifest_id": m0["manifest_id"],
                                                   "to_manifest_id": unrelated["manifest_id"], "prereg_ref": "pre-a1", "result_refs": ["an-1"],
                                                   "protected_regression_result": "pass"})
            before = M.pointer_state(s)
            with pytest.raises(R.RecordError):
                M.propose_activation(s, did, fixture=True)
            assert M.pointer_state(s) == before
    finally:
        s.close()


# ---------------------------------------------------------------- source custody (F14): synthetic spy + bomb, no private store
def test_f14_source_binding_never_reads_hidden_or_nonpublic_refs(tmp_path):
    s = build_world(tmp_path / "store", run=False)
    real = s.read_artifact
    try:
        bombs = [s.put_artifact({"kind": "synthetic_hidden_bomb", "n": i, "must_never_be_read": True}) for i in range(5)]
        absent_bomb = "artifacts/" + "f" * 64 + ".json"  # not even an existence probe may be attempted
        check = s.put_artifact({"kind": "synthetic_check", "source_ref": F.SRC, "hidden_refs": [bombs[0]], "case": {"ref": bombs[1]}})
        out = s.put_artifact({"kind": "synthetic_output", "source_manifest_ref": F.SRC, "check_refs": [check], "hidden_refs": [bombs[2], absent_bomb],
                              "case": {"hidden_refs": [bombs[3]]}, "frozen_spec_ref": bombs[4], "nested": [{"output_ref": bombs[4]}]})
        e = F.episode("x-b3-t0", task_family=F.FAMS["t0"], task_variant="t0", partition="validation", experiment_id="exp-a1", arm="B3", seed=11,
                      verdict="passed", manifest_id=F.M1()["manifest_id"], source_revision_and_digest=F.SRC, outcome_refs=[out])
        P.admit_episode(s, e)
        reads = []

        def spy(ref):
            reads.append(ref)
            if ref in bombs or ref == absent_bomb:
                raise AssertionError("hidden/non-public artifact read: " + ref)
            return real(ref)
        s.read_artifact = spy
        P.verify_candidate_binding(s, "pre-a1")
        for call in (lambda: P.analyze_experiment(s, "pre-a1"), lambda: P.store_analysis(s, "an-spy", "pre-a1", label=F.LABEL),
                     lambda: P.reproduce(s, "an-spy")):
            try:
                call()
            except AssertionError:
                raise
            except Exception:
                pass  # incomplete synthetic world may be refused; only the read set matters here
        assert out in reads and check in reads  # positive control: the explicit public chain IS followed
        assert not (set(bombs) | {absent_bomb}) & set(reads)
    finally:
        s.read_artifact = real
        s.close()


# ---------------------------------------------------------------- root narrow follow-up (F15): stored identity + source readback
def test_f15a_derived_candidacy_uses_stored_episode_not_supplied_body(tmp_path):
    s = Store(tmp_path / "fx")
    try:
        R.put_episode(s, F.episode("e-taint", tainted=True))  # stored: tainted, no review receipt
        laundered = dict(F.episode("e-taint"), tainted=False)  # caller claims it is clean
        assert not R.derived_candidacy(s, [laundered])["candidate_allowed"]
        assert not R.derived_candidacy(s, ["e-taint"])["candidate_allowed"]
        assert not R.derived_candidacy(s, [F.episode("never-stored")])["candidate_allowed"]
    finally:
        s.close()


def test_f15b_candidate_source_ref_must_read_back_as_a_stored_artifact(tmp_path):
    s = build_world(tmp_path / "store")
    try:
        assert P.verify_candidate_binding(s, "pre-a1")["ok"]  # positive control: intact source artifact binds
        (s.root / F.SRC).unlink()  # synthetic fixture: the candidate's source artifact is gone; only the string remains
        assert not P.verify_candidate_binding(s, "pre-a1")["ok"]
    finally:
        s.close()
