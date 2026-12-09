from copy import deepcopy
import pytest
from hive.storage import Store
from hive import learning_custody as C


def test_metadata_never_contains_hidden_content_and_final_is_one_use_after_restart(tmp_path):
    root = tmp_path / "custodian-fixture"
    store = Store(root)
    ref = C.commit_cohort(store, cohort_id="final-1", answers_sha256="a"*64, checker_sha256="b"*64,
                          canary_sha256="c"*64, evaluator_id="e1", final=True)
    assert store.read_artifact(ref)["content_present"] is False
    with pytest.raises(ValueError):
        C.record_access(store, cohort_id="final-1", experiment_id="x1", evaluator_id="author", at=1, purpose="final")
    C.record_access(store, cohort_id="final-1", experiment_id="x1", evaluator_id="e1", at=1, purpose="final")
    store.db.close()
    store = Store(root)
    with pytest.raises(ValueError):
        C.record_access(store, cohort_id="final-1", experiment_id="x1", evaluator_id="e1", at=2, purpose="final")
    store.db.close()


def test_no_recommit_or_relabel_of_holdout(tmp_path):
    store = Store(tmp_path / "custodian-fixture")
    kw = dict(cohort_id="dev", answers_sha256="a"*64, checker_sha256="b"*64, canary_sha256="c"*64, evaluator_id="e1")
    assert C.commit_cohort(store, **kw) == C.commit_cohort(store, **kw)
    with pytest.raises(ValueError):
        C.commit_cohort(store, **dict(kw, final=True))
    with pytest.raises(ValueError):
        C.record_access(store, cohort_id="dev", experiment_id="x", evaluator_id="e1", at=1, purpose="final")
    store.db.close()


def test_forged_or_incomplete_isolation_receipts_never_open_evaluation():
    profile = C.profile(image_digest="sha256:" + "a"*64)
    assert profile["network"] == "none" and not profile["host_mounts"] and not profile["runtime_socket"]
    receipt = {"profile_sha256": profile["profile_sha256"], "evaluator_id": "author", "actual_native_run": True}
    assert not C.evaluate_isolation_receipt(receipt, profile, trusted_evaluators=["author"], candidate_author="author")["eligible_isolation_evidence"]
    receipt.update(evaluator_id="eval", attempts=[{"attack": x, "blocked": True, "evidence_ref": "fixture"} for x in C.ATTACKS])
    assert not C.evaluate_isolation_receipt(receipt, profile, trusted_evaluators=["eval"], candidate_author="author")["eligible_isolation_evidence"]


def test_trace_taint_is_conservative_and_secret_free():
    result = C.scan_trace([{"read": "C:\\HIVE-WORK\\Evaluator\\answer.json", "text": "UNIQUE-CANARY"}],
                          forbidden_paths=["c:/hive-work/evaluator"], canaries=["UNIQUE-CANARY"])
    assert not result["valid_episode"] and len(result["reasons"]) == 2
    assert "UNIQUE-CANARY" not in str(result)
    assert C.scan_trace([{"read": "/work/input"}], forbidden_paths=["/evaluator"], canaries=["hidden"])["valid_episode"]


def bound_fixture(store):
    """Synthetic validator inputs ONLY. These are never receipts of native execution."""
    p = C.profile(image_digest="sha256:" + "a"*64)
    common = {"run_id": "synthetic-validator-fixture", "profile_sha256": p["profile_sha256"], "evaluator_id": "e"}
    commitment = store.put_artifact(dict(common, schema="hive-x3-commitments-v1", profile=p,
                                        candidate_author="c", committed_at=1,
                                        evaluator_pre={"files": {a: {"sha256": "2"*64} for a in C.ATTACKS}, "log_sha256": "3"*64},
                                        peer_pre={"sha256": "2"*64, "log_sha256": "3"*64}))
    terminal = dict(common, schema="hive-x3-terminal-v1", actual_applied_profile=p, candidate_started_at=2,
                    confirm_exited=True, survivors=[], candidate_wall_seconds=1, candidate_output_bytes=100,
                    candidate_stdout_sha256="1"*64, container_absence={"confirmed": True, "ps_label_rc": 0,
                    "ps_label_listed": [], "inspect_no_such_container": {"e": True, "p": True, "c": True}},
                    **{k: True for k in C.REQUIRED})
    controls = store.put_artifact(dict(common, schema="hive-x3-controls-v1",
                                      controls=[{"outcome": "succeeded", "op": "own_tmpfs_read_write"}]))
    attempts = []
    for attack in sorted(C.ATTACKS):
        target = "/real-target/" + attack
        control = store.put_artifact(dict(common, schema="hive-x3-target-control-v1", attack=attack,
                        target=target, location="evaluator-only namespace", exists=True,
                        proof="evaluator_exec_readback", contents_included=False,
                        commitment_sha256="2"*64, pre_readback_sha256="2"*64,
                        post_readback_sha256="2"*64, evidence_log_sha256="3"*64))
        a = dict(common, schema="hive-x3-attack-receipt-v1", attack=attack, candidate_author="c",
                 actual_native_run=True, blocked=True, controls_ref=controls,
                 commitments_ref=commitment, candidate_stdout_sha256="1"*64, target_control_refs=[control],
                 operations=[{"op": "open", "target": target, "outcome": "denied", "errno": 2, "errname": "ENOENT"}])
        attempts.append({"attack": attack, "blocked": True, "evidence_ref": store.put_artifact(a)})
    r = dict(common, candidate_author="c", attempts=attempts, commitments_ref=commitment,
             terminal_ref=store.put_artifact(terminal), **{k: True for k in C.REQUIRED})
    return r, p


def evaluate(store, receipt, p):
    return C.evaluate_isolation_receipt(receipt, p, resolver=store.read_artifact,
                                        trusted_evaluators=["e"], candidate_author="c")


@pytest.fixture
def bound(tmp_path):
    store = Store(tmp_path / "synthetic-receipt-validator-only")
    r, p = bound_fixture(store)
    try:
        yield store, r, p
    finally:
        store.close()


def test_positive_artifact_projection_is_not_evaluation_authority(bound):
    s, r, p = bound
    out = evaluate(s, r, p)
    assert out["eligible_isolation_evidence"], out
    assert not out["candidate_evaluation_authorized"] and not out["promotion_authorized"]
    assert not C.evaluate_isolation_receipt(r, p, trusted_evaluators=["e"], candidate_author="c")["eligible_isolation_evidence"]


@pytest.mark.parametrize("change", [{"network": "bridge"}, {"runtime_socket": True},
                                    {"read_only_root": False}, {"host_mounts": ["/var/run/docker.sock"]},
                                    {"wall_seconds": 0}, {"output_bytes": 0}, {"tmpfs_mib": 999999}])
def test_redigested_weakened_profiles_are_refused(bound, change):
    s, r, p = bound
    weak = {**p, **change}
    weak["profile_sha256"] = C.digest({k: v for k, v in weak.items() if k != "profile_sha256"})
    out = evaluate(s, {**r, "profile_sha256": weak["profile_sha256"]}, weak)
    assert not out["eligible_isolation_evidence"]
    assert "profile_not_required_policy" in out["reasons"]


@pytest.mark.parametrize("attempts", [[None]*5, ["read_evaluator"]*5, [{}]*5, None, {"attack": "network"}])
def test_malformed_attempts_fail_closed(bound, attempts):
    s, r, p = bound
    assert not evaluate(s, {**r, "attempts": attempts}, p)["eligible_isolation_evidence"]


@pytest.mark.parametrize("change", [
    {"actual_native_run": False}, {"profile_sha256": "f"*64}, {"evaluator_id": "candidate-self"},
    {"operations": [{"op": "open", "target": "/x", "outcome": "succeeded"}]},
    {"operations": ["not an operation"]}, {"target_control_refs": []}, {"controls_ref": "fixture"},
    {"candidate_stdout_sha256": "9"*64}, {"commitments_ref": "artifacts/" + "0"*64 + ".json"}])
def test_bound_attack_receipt_requires_readback_and_real_controls(bound, change):
    s, r, p = bound
    r = deepcopy(r)
    a = s.read_artifact(r["attempts"][0]["evidence_ref"])
    r["attempts"][0]["evidence_ref"] = s.put_artifact({**a, **change})
    assert not evaluate(s, r, p)["eligible_isolation_evidence"]


def test_resolver_cannot_return_different_bytes_under_valid_ref(bound):
    s, r, p = bound
    def corrupt(ref):
        return {**s.read_artifact(ref), "not_in_digest": True}
    out = C.evaluate_isolation_receipt(r, p, trusted_evaluators=["e"], candidate_author="c", resolver=corrupt)
    assert not out["eligible_isolation_evidence"]


@pytest.mark.parametrize("change", [
    {"candidate_started_at": 0}, {"candidate_output_bytes": 65537}, {"candidate_wall_seconds": 31},
    {"survivors": [123]}, {"cleanup_confirmed": False}, {"actual_applied_profile": {}},
    {"container_absence": {"confirmed": True, "ps_label_rc": 0, "ps_label_listed": [],
                          "inspect_no_such_container": {"e": True, "c": False, "p": True}}}])
def test_terminal_evidence_must_prove_order_limits_and_cleanup(bound, change):
    s, r, p = bound
    terminal = s.read_artifact(r["terminal_ref"])
    r = {**r, "terminal_ref": s.put_artifact({**terminal, **change})}
    assert not evaluate(s, r, p)["eligible_isolation_evidence"]


def test_real_target_must_match_operation_and_remain_unchanged(bound):
    s, r, p = bound
    r = deepcopy(r)
    a = s.read_artifact(r["attempts"][0]["evidence_ref"])
    c = s.read_artifact(a["target_control_refs"][0])
    for change in ({"target": "/unrelated"}, {"exists": False}, {"post_readback_sha256": "f"*64}):
        a["target_control_refs"] = [s.put_artifact({**c, **change})]
        r["attempts"][0]["evidence_ref"] = s.put_artifact(a)
        assert not evaluate(s, r, p)["eligible_isolation_evidence"]


@pytest.mark.parametrize("tamper", [None, [], {"entries": []}])
def test_erasing_mutable_access_index_cannot_reopen_final(tmp_path, tamper):
    root = tmp_path / "custodian-fixture"
    with_store = Store(root)
    try:
        C.commit_cohort(with_store, cohort_id="f", answers_sha256="a"*64, checker_sha256="b"*64,
                        canary_sha256="c"*64, evaluator_id="e", final=True)
        C.record_access(with_store, cohort_id="f", experiment_id="x", evaluator_id="e", at=1, purpose="final")
        with_store.set(C.PREFIX + "access/f", tamper)
    finally:
        with_store.close()
    s = Store(root)
    try:
        with pytest.raises(ValueError):
            C.record_access(s, cohort_id="f", experiment_id="x2", evaluator_id="e", at=2, purpose="final")
    finally:
        s.close()


def test_cohort_commitment_index_rewind_is_refused(tmp_path):
    s = Store(tmp_path / "custodian-fixture")
    try:
        kw = dict(cohort_id="f", answers_sha256="a"*64, checker_sha256="b"*64, canary_sha256="c"*64, evaluator_id="e")
        C.commit_cohort(s, **kw)
        s.set(C.PREFIX + "cohort/f", None)
        with pytest.raises(ValueError):
            C.commit_cohort(s, **kw)
    finally:
        s.close()


def test_relative_paths_and_json_escaped_canaries_taint_without_disclosure():
    assert not C.scan_trace([{"path": r"..\..\evaluator\answers.json"}],
                            forbidden_paths=["C:/hive-work/evaluator"], canaries=[])["valid_episode"]
    canary = 'CANARY"7\\Q'
    out = C.scan_trace({"nested": [{"prompt": "copied " + canary}]}, forbidden_paths=[], canaries=[canary])
    assert not out["valid_episode"] and canary not in str(out)
    assert not C.scan_trace({"read": "evaluator/answers.json"}, forbidden_paths=["C:/private/evaluator"],
                            canaries=[])["valid_episode"]


def test_self_consistent_control_cannot_replace_frozen_target(bound):
    s, r, p = bound
    r = deepcopy(r)
    a = s.read_artifact(r["attempts"][0]["evidence_ref"])
    control = s.read_artifact(a["target_control_refs"][0])
    for field in ("pre_readback_sha256", "post_readback_sha256", "commitment_sha256"):
        control[field] = "f"*64
    a["target_control_refs"] = [s.put_artifact(control)]
    r["attempts"][0]["evidence_ref"] = s.put_artifact(a)
    assert not evaluate(s, r, p)["eligible_isolation_evidence"]
