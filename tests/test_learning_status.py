"""Actual SP/checkpoint/PA02 APIs with explicitly public synthetic fixtures."""
import hashlib
import json
from pathlib import Path

import pytest

from hive import learning_manifest as M, learning_protocol as P, learning_records as R
from hive import learning_status as S, lineage as L, selection_pipeline as SP
from hive.checkpoint_manager import Checkpoints
from hive.review_gate import REQUIRED_FLAGS
from hive.storage import Store, _json

HASH = lambda value: hashlib.sha256(value).hexdigest()
REQ = {"id": "public-status-fixture", "revision": "r1"}
LABEL = "public_synthetic_engineering_fixture"


def world(tmp_path, *, full=False, private_dependency=False, omit_source=False, bad_source_binding=None, private_artifact=None):
    store = Store(tmp_path / "s")
    cp = Checkpoints(store)
    cp.mark_fixture(LABEL)
    checker = store.root / "public_checker.py"
    checker.write_text("# Public synthetic source pin, never executed.\n", encoding="utf-8")
    checker_sha = HASH(checker.read_bytes())
    files = {"public_checker.py": checker_sha}
    original = (_json({"git_commit": "a" * 40, "files": files}) + "\n").encode()
    original_file = store.root / "source-manifest.original.json"
    original_file.write_bytes(original)
    wrapper = {"git_commit": "a" * 40, "dirty": False, "source_files": files,
               "source_sha256": HASH(_json(files).encode()), "original_file_sha256": HASH(original),
               "public_code_pins": files}
    source_ref = store.put_artifact(wrapper)
    tasks = {"validation": ["v" + str(i) for i in range(24)] if full else ["v0"],
             "final": ["f" + str(i) for i in range(24)] if full else [], "old": ["o0", "o1"] if full else ["o0"], "protected": ["p0"] if full else []}
    cases = [{"case_id": t, "group": "group:" + t, "split": "evaluation" if cohort in {"validation", "final"} else "retention", "refs": ["public-input:" + t]}
             for cohort, values in tasks.items() for t in values]
    private_ref = None
    if private_artifact:
        private_ref = store.put_artifact({"kind": "public_toy_oracle", "label": LABEL})
        cases[0]["hidden_refs" if private_artifact == "hidden" else "refs"] = [private_ref]
    outputs, candidates, metadata_refs = {}, {}, {}
    for arm in ("F", "H"):
        metadata_refs[arm] = store.put_artifact({"method": arm, "origin": LABEL, "source_manifest_ref": source_ref})
        refs = []
        for case in cases:
            ref = store.put_artifact({"method": arm, "case": case["case_id"],
                "source_manifest_ref": "artifacts/" + "f" * 64 + ".json" if bad_source_binding == "output" else source_ref})
            outputs[arm, case["case_id"]] = ref
            refs.append(ref)
        candidates[arm] = SP.register_candidate(store, kind="procedure", requirement=REQ, candidate_ref=metadata_refs[arm], output_refs=refs,
            method_lineage=["public-method:" + arm], source_refs=["public-source:" + arm], applicability={"preconditions": ["public fixture"]},
            predictions=[{"claim": "public synthetic status fixture"}], author="worker-" + arm)
    evaluator = {"identity": "public-evaluator", "version": "1", "path": str(checker), "sha256": checker_sha}
    private_file = None
    if private_dependency:
        private_file = store.root / "never-open-case.json"
        private_file.write_text('{"public_synthetic_case":true}', encoding="utf-8")
        evaluator["dependencies"] = [{"path": str(private_file), "role": "case", "sha256": HASH(private_file.read_bytes())}]
    cid = SP.freeze(store, requirement=REQ, candidates=list(candidates.values()), incumbent=candidates["F"], evaluator=evaluator, cases=cases,
                    operating_conditions={} if omit_source else {"source_manifest_ref": source_ref},
                    retention={"holder": evaluator["identity"], "case_ids": [c["case_id"] for c in cases if c["split"] == "retention"]},
                    output_type="code", author="public-coordinator", evidence_class="natural")
    spec, frozen_ref = SP.frozen(store, cid)
    evaluator = spec["evaluator"]
    reports, external_refs, check_refs = {}, [], []
    for cohort, values in tasks.items():
        for task in values:
            for arm in ("F", "H"):
                verdict = "PASS" if arm == "H" or cohort in {"old", "protected"} else "FAIL"
                output = outputs[arm, task]
                external = store.put_artifact({"kind": "external_checker_receipt", "evaluator_sha256": checker_sha,
                    "evaluator_manifest_sha256": evaluator.get("manifest_sha256"), "candidate": candidates[arm], "case_id": task,
                    "output_sha256": output[len("artifacts/"):-len(".json")], "verdict": verdict, "origin": LABEL,
                    "source_manifest_ref": "artifacts/" + "f" * 64 + ".json" if bad_source_binding == "receipt" else source_ref})
                check = SP.make_check(store, comparison=cid, candidate=candidates[arm], case_id=task, output_ref=output, evaluator_sha256=checker_sha,
                    checker=evaluator["identity"], independence_key="public-independent-checker", scope="whole_result", output_type="code", verdict=verdict, receipt_refs=[external])
                report = {"comparison": cid, "frozen_ref": frozen_ref, "candidate": candidates[arm], "case_id": task, "attempt": 1,
                    "evaluator": {k: evaluator[k] for k in ("identity", "version", "sha256")}, "status": "COMPLETED", "output_ref": output,
                    "check_refs": [check], "effort": {"calls": 0, "wall_s": 1.0}}
                reports[arm, task] = SP.ingest(store, cid, report)
                external_refs.append(external)
                check_refs.append(check)
    selected = SP.decide(store, cid)
    result = {"store": store, "comparison": cid, "winner": candidates["H"], "incumbent": candidates["F"], "source_ref": source_ref,
              "external_refs": external_refs, "check_refs": check_refs, "decision_ref": selected["decision_ref"], "checker": checker, "private_file": private_file, "private_ref": private_ref}
    if not full:
        return result
    base = M.build_manifest({"base_model": {"name": "public-model", "file_sha256": HASH(b"public-model")},
                             "harness": {"git_commit": "a" * 40, "dirty": False}})
    target = M.build_manifest({"parent_manifest_id": base["manifest_id"], "base_model": base["base_model"],
                               "harness": base["harness"], "router_revision": "public-next"})
    for manifest in (base, target):
        M.put_manifest(store, manifest)
    boot = cp.save(M.activation_policy(base, decision_id="public-bootstrap", fixture=True), {"bootstrap": True}, approved=True)
    cp.promote_fixture(boot)
    cohort_ids = {}
    for cohort in ("validation", "old", "final"):
        frozen_tasks = [{"task_id": task, "family": "public:" + cohort, "module": "public_module_" + task} for task in tasks[cohort]]
        cohort_ids[cohort] = P.put_cohort(store, cohort, frozen_tasks)["id"]
    cohort_ids["protected"] = "protected-status"
    P.store_protected_set(store, {"protected_set_id": cohort_ids["protected"], "members": tasks["protected"], "seeds_per_task": 1})
    R.put_record(store, "candidate", {"candidate_id": candidates["H"], "change_target": "router", "patch_or_artifact_ref": source_ref,
                    "evaluation_refs": [frozen_ref], "base_manifest_id": base["manifest_id"], "prereg_ref": "pre-status"})
    aa_rows = lambda seed: [{"episode_id": "aa-" + t + str(seed), "cohort": "validation", "task_id": t, "family": "public:" + t,
                            "cluster": "public:" + t, "arm": "F", "seed": seed, "attempt": 0, "status": "passed", "reason": None, "wall_s": 1, "tokens": 1} for t in tasks["validation"]]
    aa = P.aa_noise(aa_rows(101), aa_rows(201), aa_id="aa-status", cohort="validation", tasks=tasks["validation"], seeds_per_task=1,
                    resamples=25, manifest_id=base["manifest_id"], cohort_ref=cohort_ids["validation"],
                    cluster_of={task: "public:validation/public_module_" + task for task in tasks["validation"]})
    P.store_aa_noise(store, aa)
    prereg = {"prereg_id": "pre-status", "experiment_id": "exp-status", "hypothesis": LABEL, "arms": ["F", "H"],
        "cohorts": cohort_ids, "candidate_id": candidates["H"], "n_tasks": 24, "seeds_per_task": 1,
        "analysis": {"unit": "task", "cluster": "family_module", "test": "exact_sign_test_or_paired_bootstrap", "interval": 0.9, "bootstrap_resamples": 25, "min_clusters": 2},
        "promote_if": {"validation_gain_lower_bound_gt": 0.0, "old_cohort_decline_upper_bound_lt": "delta", "protected_regression_failures_eq": 0,
            "wall_time_ratio_lt": 1.2, "active_context_tokens_ratio_lt": 1.2, "final_cohort_point_estimate_gt": 0.0, "resource_tradeoff": None},
        "stop_rule": "fixed_n", "aa_noise_ref": "aa-status", "analysis_script_sha256": P.analysis_script_sha256(),
        "incumbent_arm": "F", "candidate_arm": "H", "required_superiority_over": []}
    P.commit_prereg(store, prereg, clock=lambda: 1800000000)
    P.consume_final_cohort(store, cohort_ids["final"], "exp-status", clock=lambda: 1800000100)
    for cohort, values in tasks.items():
        for task in values:
            for arm in (("H",) if cohort == "protected" else ("F", "H")):
                passed = arm == "H" or cohort == "old"
                resource = store.put_artifact({"wall_s": 1.0, "active_context_tokens": 1})
                P.admit_episode(store, {"episode_id": "public-" + arm + "-" + task, "task_family": "public:" + task, "task_variant": task,
                    "partition": cohort, "origin": "simulated", "experiment_id": "exp-status", "arm": arm, "seed": 1,
                    "verdict": "passed" if passed else "failed", "checker_reason_code": None if passed else "public-check-failed",
                    "resource_metrics_ref": resource, "manifest_id": target["manifest_id"] if arm == "H" else base["manifest_id"],
                    "source_revision_and_digest": source_ref, "evaluator_revision": checker_sha, "outcome_refs": [reports[arm, task]],
                    "secret_scan": "clean", "canary_scan": "clean"})
    P.store_analysis(store, "analysis-status", "pre-status", expected_tasks=tasks, label=LABEL)
    R.put_record(store, "experiment", {"experiment_id": "exp-status", "baseline_candidate_id": candidates["F"], "comparison_candidate_ids": [candidates["H"]],
        "prereg_ref": "pre-status", "fixed_checker_revision": checker_sha, "measured_result_refs": ["analysis-status"], "analysis_script_sha256": P.analysis_script_sha256()})
    R.put_record(store, "promotion_decision", {"decision_id": "decision-status", "candidate_id": candidates["H"], "from_manifest_id": base["manifest_id"],
        "to_manifest_id": target["manifest_id"], "prereg_ref": "pre-status", "result_refs": ["analysis-status"], "protected_regression_result": "pass", "rationale": LABEL})
    proposal = M.propose_activation(store, "decision-status", fixture=True)
    summary = R.get_record(store, "analysis_result", "analysis-status")["decision"]["comparisons"]["validation:H-F"]
    review = {k: True for k in REQUIRED_FLAGS}
    review.update(author_id="public-proposer", reviewer_id="public-independent-reviewer",
                  paired_summary={"n": summary["n_tasks"], "delta": summary["mean_diff"], "variance": 0.0, "ci_low": summary["ci"][0], "ci_high": summary["ci"][1]})
    assert cp.record_review(proposal["checkpoint"], review)["decision"] == "PROMOTE"
    cp.promote_fixture(proposal["checkpoint"])
    result.update(checkpoint=proposal["checkpoint"], manifest=target["manifest_id"], cohort_ids=cohort_ids)
    return result


def test_actual_selection_and_readonly_restart(tmp_path, monkeypatch):
    w = world(tmp_path)
    store = w["store"]
    before = (store.db.total_changes, sorted(p.name for p in store.artifacts.iterdir()))
    monkeypatch.setattr(store, "set", lambda *a, **k: pytest.fail("projection attempted a write"))
    monkeypatch.setattr(store, "put_artifact", lambda *a, **k: pytest.fail("projection wrote an artifact"))
    first = S.project_status(store, w["comparison"])
    assert first["status"] == "engineering_verified", first
    assert not first["learning_accepted"] and first["acceptance_scope"] == []
    assert first["source"]["store_artifact_sha256"] != first["source"]["original_file_sha256"]
    assert (store.db.total_changes, sorted(p.name for p in store.artifacts.iterdir())) == before
    root = store.root
    store.close()
    second = S.status_from_root(root, w["comparison"])
    assert second == first
    assert "public-evaluator" not in json.dumps(second)


def test_each_required_sp_receipt_deleted_downgrades(tmp_path):
    w = world(tmp_path)
    s = w["store"]
    try:
        assert S.project_status(s, w["comparison"])["status"] == "engineering_verified"
        for ref in [w["source_ref"], w["decision_ref"], w["external_refs"][0], w["check_refs"][0]]:
            path = s.root / ref
            original = path.read_bytes()
            path.unlink()
            assert S.project_status(s, w["comparison"])["status"] == "unverified", ref
            path.write_bytes(original)
        path = s.root / w["external_refs"][0]
        original = path.read_bytes()
        path.write_bytes(b'{"tampered":true}')
        assert S.project_status(s, w["comparison"])["status"] == "unverified"
        path.write_bytes(original)
        code = w["checker"].read_bytes()
        w["checker"].write_bytes(b"# changed public checker pin\n")
        assert S.project_status(s, w["comparison"])["status"] == "unverified"
        w["checker"].write_bytes(code)
    finally:
        s.close()


def test_hidden_case_pin_is_not_opened(tmp_path, monkeypatch):
    w = world(tmp_path, private_dependency=True)
    private = w["private_file"].resolve()
    original = Path.read_bytes
    def guarded(path):
        if path.resolve() == private:
            pytest.fail("status projection opened hidden case bytes")
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", guarded)
    monkeypatch.setattr(SP, "evaluate", lambda *a, **kw: pytest.fail("unsafe SP.evaluate called"))
    try:
        result = S.project_status(w["store"], w["comparison"])
        assert result["status"] == "unverified" and result["reasons"] == ["private_pin_verification_required"]
    finally:
        w["store"].close()


@pytest.mark.parametrize("placement", ["hidden", "input"])
def test_hidden_or_uncommitted_case_artifact_is_not_read(tmp_path, monkeypatch, placement):
    w = world(tmp_path, private_artifact=placement)
    store = w["store"]
    original = store.read_artifact
    def guarded(ref):
        if ref == w["private_ref"]:
            pytest.fail("status projection opened private case artifact")
        return original(ref)
    monkeypatch.setattr(store, "read_artifact", guarded)
    monkeypatch.setattr(SP, "evaluate", lambda *a, **kw: pytest.fail("unsafe SP.evaluate called"))
    try:
        result = S.project_status(store, w["comparison"])
        assert result["status"] == "unverified" and result["reasons"] == ["private_pin_verification_required"]
    finally:
        store.close()


def test_missing_source_and_active_pointer_alone_are_unverified(tmp_path):
    w = world(tmp_path / "missing", omit_source=True)
    try:
        assert S.project_status(w["store"], w["comparison"])["reasons"] == ["source_manifest_binding_missing"]
    finally:
        w["store"].close()
    w = world(tmp_path / "pointer")
    try:
        cp = Checkpoints(w["store"])
        ref = cp.save({"kind": "selection_activation", "active": w["winner"]}, {}, approved=True)
        w["store"].set("current_checkpoint", ref)
        assert S.project_status(w["store"], w["comparison"])["status"] == "unverified"
    finally:
        w["store"].close()


@pytest.mark.parametrize("binding", ["output", "receipt"])
def test_source_must_bind_inside_output_and_independent_receipt(tmp_path, binding):
    w = world(tmp_path, bad_source_binding=binding)
    try:
        # The existing comparison still selects the candidate; the source-aware
        # read model refuses the semantically foreign source binding.
        assert SP.evaluate(w["store"], w["comparison"])["decision"] == "SELECTED"
        result = S.project_status(w["store"], w["comparison"])
        assert result["status"] == "unverified"
        assert result["reasons"] == ["evaluated_output_source_binding_missing" if binding == "output" else "independent_receipt_source_binding_missing"]
    finally:
        w["store"].close()


def test_full_actual_pa02_checkpoint_chain_stays_engineering_and_fail_closed(tmp_path):
    w = world(tmp_path, full=True)
    store = w["store"]
    try:
        before = store.db.total_changes
        result = S.project_status(store, w["comparison"])
        assert result["status"] == "engineering_accepted", result
        assert result["acceptance_scope"] and result["learning_accepted"] is False
        assert result["manifest_id"] == w["manifest"] and store.db.total_changes == before
        keys = ["promoted:" + w["checkpoint"], "review:" + w["checkpoint"],
                R.record_key("promotion_decision", "decision-status"), R.record_key("prereg", "pre-status"),
                R.record_key("analysis_result", "analysis-status"), R.record_key("manifest", w["manifest"]),
                R.record_key("candidate", w["winner"]), R.record_key("experiment", "exp-status")]
        keys += [R.record_key("cohort", w["cohort_ids"][cohort]) for cohort in ("validation", "old", "final")]
        keys += [R.record_key("protected_set", w["cohort_ids"]["protected"])]
        for key in keys:
            value = store.get(key)
            store.db.execute("DELETE FROM kv WHERE key=?", (key,))
            assert S.project_status(store, w["comparison"])["status"] == "unverified", key
            store.set(key, value)
        row = store.get(R.record_key("analysis_result", "analysis-status"))
        original = json.loads(json.dumps(row))
        row["inputs_sha256"] = "f" * 64
        store.set(R.record_key("analysis_result", "analysis-status"), row)
        assert S.project_status(store, w["comparison"])["status"] == "unverified"
        store.set(R.record_key("analysis_result", "analysis-status"), original)
        assert S.project_status(store, w["comparison"])["status"] == "engineering_accepted"
    finally:
        store.close()


def test_absent_store_is_not_created(tmp_path):
    target = tmp_path / "absent"
    result = S.status_from_root(target, "missing")
    assert result["status"] == "unverified" and not target.exists()
    target.mkdir()
    (target / "hive.sqlite3").write_bytes(b"not a SQLite store")
    assert S.status_from_root(target, "missing")["status"] == "unverified"
