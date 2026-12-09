"""Read-only Pantheon projection of existing SP/checkpoint/PA02 evidence.

No writes, caller positive allowlists, new authority or hidden-checker reads.
The proposed source_manifest_ref seam is a frozen integration commitment, not
an assertion that this seam is already wired into the canonical campaign.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import sqlite3

from . import learning_manifest as M, learning_protocol as P, learning_records as R
from . import lineage as L, selection_pipeline as SP
from .checkpoint_manager import Checkpoints
from .run_state import RunStates
from .storage import _json

SCHEMA = "hive-receipt-status-v1"
HEX = re.compile(r"[0-9a-f]{64}\Z")


class Unverified(ValueError):
    pass


def _need(condition, reason):
    if not condition:
        raise Unverified(reason)


def _sha(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _engineering_label(value):
    return isinstance(value, str) and bool(re.search(r"fixture|synthetic|stub|simulated|diagnostic", value, re.IGNORECASE))


def _source(store, spec):
    """Only reads the bound Store wrapper. Never opens its original file path."""
    ref = (spec.get("operating_conditions") or {}).get("source_manifest_ref")
    _need(ref, "source_manifest_binding_missing")
    source = store.read_artifact(ref)
    files = source.get("source_files")
    _need(isinstance(files, dict) and files and all(isinstance(k, str) and isinstance(v, str) and HEX.fullmatch(v) for k, v in files.items()), "source_file_hashes_missing")
    _need(source.get("source_sha256") == _sha(files), "source_aggregate_digest_mismatch")
    _need(isinstance(source.get("git_commit"), str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", source["git_commit"]), "source_revision_missing")
    _need(source.get("dirty") is False, "source_not_cleanly_pinned")
    original = source.get("original_file_sha256")
    _need(original is None or isinstance(original, str) and HEX.fullmatch(original), "original_manifest_file_digest_malformed")
    return ref, source


def _public_pins_only(store, spec, source):
    """SP.evaluate hashes external files: refuse before it can touch private pins.

    Only source-wrapper-declared public code inside this Store is eligible.
    The file map commits bytes; it is not supplied as a projection allowlist.
    Private case/test/config dependencies require a custody-owned safe read API.
    """
    # PA02 reproduction may traverse artifact references in frozen reports.
    # Never allow a hidden oracle into that traversal, even when evaluator file
    # pins are public. Artifact-valued inputs need a frozen public declaration.
    public_artifacts = source.get("public_artifact_refs", [])
    _need(isinstance(public_artifacts, list) and all(isinstance(ref, str) and
          re.fullmatch(r"artifacts/[0-9a-f]{64}\.json", ref) for ref in public_artifacts),
          "private_pin_verification_required")
    for case in spec.get("cases", []):
        _need(not case.get("hidden_refs"), "private_pin_verification_required")
        for ref in case.get("refs", []):
            if isinstance(ref, str) and ref.startswith("artifacts/"):
                _need(ref in public_artifacts, "private_pin_verification_required")
    evaluator = spec["evaluator"]
    pins = [{"path": evaluator.get("path"), "sha256": evaluator.get("sha256"), "role": "code"}, *evaluator.get("dependencies", [])]
    public = source.get("public_code_pins", {})
    _need(isinstance(public, dict), "private_pin_verification_required")
    root = Path(store.root).resolve()
    for pin in pins:
        _need(pin.get("path") and pin.get("role") == "code", "private_pin_verification_required")
        path = Path(pin["path"]).resolve()
        _need(path.is_relative_to(root) and not Path(pin["path"]).is_symlink(), "private_pin_verification_required")
        relative = path.relative_to(root).as_posix()
        _need(public.get(relative) == pin["sha256"] == source["source_files"].get(relative), "private_pin_verification_required")


def _persisted_selection(store, comparison_id, evaluation):
    # RunStates.__init__ creates tables. Bypass initialization ONLY to use its
    # existing read-only chain verifier, never its transition/effect methods.
    states = RunStates.__new__(RunStates)
    states.db = store.db
    resumed = states.resume(comparison_id)
    _need(resumed["state"] == "ACCEPTED", "selection_decision_not_persisted")
    events = states.events(comparison_id)
    finals = [e for e in events if e["to_state"] == "ACCEPTED"]
    _need(len(finals) == 1, "selection_decision_event_missing")
    ref = finals[0]["payload"].get("decision_ref")
    persisted = store.read_artifact(ref)
    _need(persisted.get("kind") == "selection_decision" and {k: v for k, v in persisted.items() if k != "kind"} == evaluation, "selection_decision_no_longer_reproduces")
    return ref


def _source_bound_outputs(store, comparison_id, spec, source_ref):
    """Require source identity inside both evaluated outputs and checker receipts.

    An adjacent caller declaration is insufficient. Qualification of checkers,
    scopes and exact output identities remains the existing SP evaluator's job.
    """
    for report_ref in store.get("selection/outcomes/" + comparison_id, []):
        report = store.read_artifact(report_ref)
        if report.get("status") != "COMPLETED":
            continue
        output = store.read_artifact(report["output_ref"])
        _need(isinstance(output, dict) and output.get("source_manifest_ref") == source_ref,
              "evaluated_output_source_binding_missing")
        for check_ref in report["check_refs"]:
            check = store.read_artifact(check_ref)
            if not SP._counts(spec, check) or check.get("scope") not in SP.SCOPES[spec["output_type"]]:
                continue
            _need(check.get("receipt_refs"), "independent_source_receipt_missing")
            for receipt_ref in check["receipt_refs"]:
                receipt = store.read_artifact(receipt_ref)
                _need(isinstance(receipt, dict) and receipt.get("source_manifest_ref") == source_ref,
                      "independent_receipt_source_binding_missing")


def _accepted_chain(store, comparison_id, spec, frozen_ref, evaluation, source_ref, source):
    cp = Checkpoints(store)
    checkpoint_ref = store.get("current_checkpoint")
    checkpoint = cp.current()
    _need(checkpoint_ref and checkpoint, "active_checkpoint_missing")
    policy = checkpoint["policy"]
    _need(isinstance(policy, dict) and policy.get("manifest_id") and policy.get("active") == policy["manifest_id"], "manifest_checkpoint_binding_missing")
    _need(store.get("promoted:" + checkpoint_ref) is True, "promoted_marker_missing")
    _need((store.get("review:" + checkpoint_ref) or {}).get("decision") == "PROMOTE", "passing_checkpoint_review_missing")
    manifest = M.verify_manifest(store, policy["manifest_id"])
    _need(not M.promotable_problems(manifest) and manifest["harness"]["git_commit"] == source["git_commit"], "manifest_source_mismatch")
    decision_id = checkpoint.get("evidence", {}).get("decision_id")
    _need(decision_id and policy.get("comparison") == decision_id and policy.get("decision_ref") == decision_id, "checkpoint_decision_binding_missing")
    decision = R.get_record(store, "promotion_decision", decision_id)
    _need(decision and decision["candidate_id"] == evaluation["winner"] and decision["to_manifest_id"] == manifest["manifest_id"], "promotion_candidate_manifest_mismatch")
    _need(decision["from_manifest_id"] == manifest["parent_manifest_id"] and decision["protected_regression_result"] == "pass", "promotion_retention_binding_missing")
    _need(manifest["promotion_decision_ref"] in (None, decision_id), "manifest_promotion_decision_mismatch")
    previous_ref = store.get("previous_checkpoint")
    previous = cp._load(previous_ref) if previous_ref else None
    _need(previous and previous["policy"].get("manifest_id") == decision["from_manifest_id"], "incumbent_checkpoint_binding_missing")
    M.verify_manifest(store, decision["from_manifest_id"])
    candidate = R.get_record(store, "candidate", decision["candidate_id"])
    metadata = L.metadata_of(store, evaluation["winner"])
    _need(candidate and candidate["patch_or_artifact_ref"] == source_ref and frozen_ref in candidate["evaluation_refs"], "candidate_selection_binding_missing")
    candidate_artifact = store.read_artifact(metadata["candidate_ref"])
    _need(metadata["candidate_ref"] == source_ref or source_ref in metadata["source_refs"]
          or isinstance(candidate_artifact, dict) and candidate_artifact.get("source_manifest_ref") == source_ref,
          "candidate_source_artifact_binding_missing")
    _need(candidate["base_manifest_id"] == decision["from_manifest_id"] and candidate["prereg_ref"] == decision["prereg_ref"], "candidate_prereg_incumbent_mismatch")
    prereg = R.get_record(store, "prereg", decision["prereg_ref"])
    _need(prereg and P.verify_prereg_order(store, prereg["prereg_id"])["ok"] is True, "prereg_order_not_verified")
    experiment = R.get_record(store, "experiment", prereg["experiment_id"])
    _need(experiment and experiment["baseline_candidate_id"] == spec["incumbent"] and evaluation["winner"] in experiment["comparison_candidate_ids"], "experiment_candidates_mismatch")
    _need(experiment["prereg_ref"] == prereg["prereg_id"] and experiment["fixed_checker_revision"] == spec["evaluator"]["sha256"], "experiment_checker_prereg_mismatch")
    _need(decision["result_refs"] and set(decision["result_refs"]) <= set(experiment["measured_result_refs"]), "promotion_results_missing")
    _need(experiment["analysis_script_sha256"] == P.analysis_script_sha256(), "experiment_analysis_script_mismatch")
    outcome_refs = set(store.get("selection/outcomes/" + comparison_id, []))
    evaluation_verdicts = {(v["candidate"], v["case_id"]): v["verdict"] for v in evaluation["verdicts"]}
    scope, origins, engineering_labels = set(), set(), False
    for analysis_id in decision["result_refs"]:
        analysis = R.get_record(store, "analysis_result", analysis_id)
        _need(analysis and analysis["prereg_id"] == prereg["prereg_id"] and analysis["prereg_sha256"] == prereg["prereg_sha256"], "analysis_prereg_binding_missing")
        reproduction = P.reproduce(store, analysis_id)
        _need(reproduction["reproduced"] is True and reproduction["analysis_script_sha256_matches"] is True, "analysis_does_not_reproduce")
        _need(analysis["decision"].get("outcome") == "meets_criteria" and analysis["decision"].get("acceptance_scope"), "analysis_not_scoped_acceptance")
        engineering_labels = engineering_labels or _engineering_label(analysis["decision"].get("label"))
        scope.update(analysis["decision"]["acceptance_scope"])
        _need(analysis["episode_ids"], "analysis_raw_episodes_missing")
        for episode_id in analysis["episode_ids"]:
            episode = R.get_record(store, "episode", episode_id)
            _need(episode and episode["experiment_id"] == prereg["experiment_id"] and episode["evaluator_revision"] == spec["evaluator"]["sha256"], "episode_experiment_checker_mismatch")
            _need(episode["source_revision_and_digest"] == source_ref, "episode_source_manifest_mismatch")
            lineage_id = evaluation["winner"] if episode["arm"] == prereg["candidate_arm"] else spec["incumbent"] if episode["arm"] == prereg["incumbent_arm"] else None
            _need(lineage_id, "episode_arm_selection_binding_missing")
            expected_manifest = decision["to_manifest_id"] if lineage_id == evaluation["winner"] else decision["from_manifest_id"]
            _need(episode["manifest_id"] == expected_manifest, "episode_component_manifest_mismatch")
            matching = []
            for ref in episode["outcome_refs"]:
                if ref not in outcome_refs:
                    continue
                report = store.read_artifact(ref)
                if report.get("candidate") == lineage_id and report.get("case_id") == episode["task_variant"]:
                    matching.append(ref)
            _need(matching, "episode_independent_outcome_binding_missing")
            verdict = evaluation_verdicts.get((lineage_id, episode["task_variant"]))
            _need((episode["verdict"] == "passed" and verdict == "PASS") or (episode["verdict"] == "failed" and verdict == "FAIL"), "episode_checker_verdict_mismatch")
            origins.add(episode["origin"])
    return {"manifest_id": manifest["manifest_id"], "checkpoint_ref": checkpoint_ref,
            "promotion_decision_id": decision_id, "acceptance_scope": sorted(scope), "episode_origins": sorted(origins),
            "engineering_labels": engineering_labels}


def project_status(store, comparison_id):
    """Pure Store-shaped read. Returns no private paths, case IDs or checker names."""
    result = {"schema": SCHEMA, "comparison_id": comparison_id, "status": "unverified", "read_only": True,
              "learning_accepted": False, "acceptance_scope": [], "reasons": [], "evidence_class": None}
    stage = "frozen_comparison"
    try:
        starting_checkpoint = store.get("current_checkpoint")
        spec, frozen_ref = SP.frozen(store, comparison_id)
        result["evidence_class"] = spec["evidence_class"]
        stage = "source_manifest"
        source_ref, source = _source(store, spec)
        result["source"] = {"store_artifact_ref": source_ref, "store_artifact_sha256": source_ref[len("artifacts/"):-len(".json")],
                            "original_file_sha256": source.get("original_file_sha256"), "source_sha256": source["source_sha256"], "git_commit": source["git_commit"]}
        _public_pins_only(store, spec, source)
        stage = "selection_evaluation"
        evaluation = SP.evaluate(store, comparison_id)
        _source_bound_outputs(store, comparison_id, spec, source_ref)
        stage = "persisted_selection_decision"
        decision_ref = _persisted_selection(store, comparison_id, evaluation)
        result["selection_decision_ref"] = decision_ref
        result["evaluator_binding_sha256"] = _sha({"evaluator": spec["evaluator"], "registered_checkers": spec["checkers"]})
        if evaluation["decision"] not in {"SELECTED", "KEEP_INCUMBENT"}:
            result["status"] = "inconclusive"
            return result
        engineering = (Checkpoints(store).is_fixture() or spec["evidence_class"] != "natural"
                       or _engineering_label(source.get("evidence_class")))
        result["status"] = "engineering_verified" if engineering else "verified"
        if store.get("current_checkpoint") is not None:
            stage = "accepted_learning_chain"
            _need(evaluation["decision"] == "SELECTED", "incumbent_retention_is_not_new_learning")
            chain = _accepted_chain(store, comparison_id, spec, frozen_ref, evaluation, source_ref, source)
            result.update({k: v for k, v in chain.items() if k not in {"episode_origins", "engineering_labels"}})
            engineering = engineering or chain["engineering_labels"] or any(origin != "observed" for origin in chain["episode_origins"])
            result["status"] = "engineering_accepted" if engineering else "accepted_scoped"
            result["learning_accepted"] = not engineering
        _need(store.get("current_checkpoint") == starting_checkpoint, "active_checkpoint_changed_during_projection")
        return result
    except Unverified as exc:
        result.update(status="unverified", learning_accepted=False, acceptance_scope=[], reasons=[str(exc)])
    except (KeyError, ValueError, OSError, TypeError, AttributeError, RuntimeError, sqlite3.Error):
        # Do not expose exception text, private receipt content or file paths.
        result.update(status="unverified", learning_accepted=False, acceptance_scope=[], reasons=[stage + "_unavailable_or_invalid"])
    return result


def status_from_root(root, comparison_id):
    """Open existing storage with SP's read-only API; never calls Store(root)."""
    try:
        store = SP.open_readonly(root)
    except (OSError, ValueError, sqlite3.Error):
        return {"schema": SCHEMA, "comparison_id": comparison_id, "status": "unverified", "read_only": True,
                "learning_accepted": False, "acceptance_scope": [], "reasons": ["store_unavailable"], "evidence_class": None}
    try:
        store.db.execute("PRAGMA query_only=ON")
        return project_status(store, comparison_id)
    finally:
        store.close()
