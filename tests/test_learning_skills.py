"""Synthetic candidate packages and trusted-receipt fixtures; no skill execution."""
import copy
import json

import pytest

from hive.storage import Store
from hive import learning_skills as S


def exported(version=1, skill_id="sk-public", tainted=False):
    return {"schema": 1, "kind": "executable_skill", "skill_id": skill_id, "version": version,
            "status": "ACTIVE", "task_family": "synthetic-repair", "checks": ["public-check"],
            "entrypoint": {"module": "never.execute", "run": "nothing"},
            "provenance": {"episode_job_id": "sj-public", "data_kind": "fixture", "tainted": tainted},
            "failure_recovery": [{"failure_class": "CHECK_FAILED", "action": "decline"}]}


def package(version=1, skill_id="sk-public", tainted=False, tools=None):
    return S.export_to_package(exported(version, skill_id, tainted), name="public-repair", description="Repair synthetic utility inputs when independent checks fail.",
                               tool_permissions=tools if tools is not None else ["utility.check"])


@pytest.fixture
def rig(tmp_path):
    store = Store(tmp_path / "fixture-store")
    authority = set()
    def issue(kind, **values):
        ref = store.put_artifact({"kind": kind, "issuer": "independent-checker", **values})
        authority.add(ref)
        return ref
    def library():
        return S.CandidateSkillLibrary(store, namespace="candidate-public", authority_refs=authority)
    yield store, issue, library
    store.close()


def register(rig, pkg=None, author="proposer", extra=None):
    store, issue, library = rig
    pkg = pkg or package()
    side = S.validate_package(pkg)
    receipt = issue("skill_source_eligibility", source_export_sha256=side["source_export_sha256"],
                    source_episode_ids=side["source_episode_ids"], tainted=side["tainted_sources"],
                    secret_scan="clean", canary_scan="clean", artifact_eligible=True, **(extra or {}))
    record = library().register(pkg, author=author, eligibility_ref=receipt, allowed_tools=["utility.check", "utility.read"])
    return record["candidate_id"]


def receipt_bindings(library, cid, revision=1):
    entry = library.get(cid, revision)
    side = S.validate_package(library.package(cid, revision))
    return {"skill_id": side["skill_id"], "revision": revision, "definition_sha256": entry["definition_sha256"],
            "tests_sha256": S.sha(side["tests"]), "tool_permissions_sha256": S.sha(side["tool_permissions"]), "passed": True}


def sandbox(rig, cid, revision=1):
    _, issue, library = rig
    ref = issue("skill_tests", **receipt_bindings(library(), cid, revision), test_ids=["public-check"])
    library().advance(cid, revision=revision, target="sandbox_tested", receipt_ref=ref)
    return ref


def validate(rig, cid, revision=1):
    store, issue, library = rig
    sandbox(rig, cid, revision)
    comparison = store.put_artifact({"kind": "selection_decision", "decision": "SELECTED", "winner": "lineage-public"})
    ref = issue("skill_validation", **receipt_bindings(library(), cid, revision), with_without_skill=True,
                retention_passed=True, beats_compute_matched_retries=True, beats_raw_episode_retrieval=True,
                baseline_arms=["B0", "B1", "B2", "B3"], cohort_revision="public-cohort", seeds=[1, 2, 3],
                comparison_ref=comparison, candidate_lineage_id="lineage-public")
    library().advance(cid, revision=revision, target="validated", receipt_ref=ref)


def test_roundtrip_real_files_and_no_legacy_activation(rig):
    store, _, library = rig
    original = exported()
    pkg = package()
    assert S.package_to_export(pkg) == original
    assert S.validate_package(pkg)["lifecycle"] == "proposed"
    store.set("current_checkpoint", "unchanged-incumbent")
    cid = register(rig, pkg)
    path = library().materialize(cid)
    loaded = {"name": path.name, "files": {p.name: p.read_text(encoding="utf-8") for p in path.iterdir()}}
    assert S.package_to_export(loaded) == original
    assert (path / "SKILL.md").read_text().startswith("---\nname: public-repair\n")
    assert json.loads((path / "hive.yaml").read_text())["train_eligible"] is False
    assert store.get("current_checkpoint") == "unchanged-incumbent"
    assert store.get("skill/sk-public") is None
    assert library().retrieve("utility") == []


@pytest.mark.parametrize("name", ["../escape", "Upper", "-start", "end-", "two--parts", "con", "a/b", "a\\b", "x:" , "a" * 65])
def test_unsafe_names_refused(name):
    with pytest.raises(S.Refused):
        S.export_to_package(exported(), name=name, description="Public fixture", tool_permissions=[])


def test_unsafe_path_and_source_tampering_refused():
    pkg = package()
    pkg["files"]["../SKILL.md"] = pkg["files"]["SKILL.md"]
    with pytest.raises(S.Refused):
        S.validate_package(pkg)
    pkg = package()
    side = json.loads(pkg["files"]["hive.yaml"])
    side["source_export"]["entrypoint"] = {"module": "unexpected"}
    pkg["files"]["hive.yaml"] = json.dumps(side)
    with pytest.raises(S.Refused, match="digest"):
        S.package_to_export(pkg)
    pkg = package(tainted=True)
    side = json.loads(pkg["files"]["hive.yaml"])
    side["tainted_sources"] = False
    pkg["files"]["hive.yaml"] = json.dumps(side)
    with pytest.raises(S.Refused, match="taint"):
        S.validate_package(pkg)
    pkg = package()
    side = json.loads(pkg["files"]["hive.yaml"])
    side["tests"] = [{"test_id": "weaker-check"}]
    pkg["files"]["hive.yaml"] = json.dumps(side)
    with pytest.raises(S.Refused, match="own-test"):
        S.validate_package(pkg)


def test_tainted_source_requires_independent_review_and_never_training(rig):
    _, issue, library = rig
    with pytest.raises(S.Refused, match="not admitted"):
        register(rig, package(tainted=True))
    pkg = package(tainted=True)
    side = S.validate_package(pkg)
    review = issue("skill_external_review", source_export_sha256=side["source_export_sha256"], approved=True)
    cid = register(rig, pkg, extra={"external_review_ref": review})
    assert S.validate_package(library().package(cid))["train_eligible"] is False


def test_receipt_authority_self_acceptance_and_revision_binding(rig):
    store, issue, library = rig
    cid = register(rig)
    bindings = receipt_bindings(library(), cid)
    forged = store.put_artifact({"kind": "skill_tests", "issuer": "independent-checker", **bindings, "test_ids": ["public-check"]})
    # Store content alone is insufficient when its reference was not admitted.
    with pytest.raises(S.Refused, match="not admitted"):
        library().advance(cid, revision=1, target="sandbox_tested", receipt_ref=forged)
    own = issue("skill_tests", issuer="proposer", **bindings, test_ids=["public-check"])
    with pytest.raises(S.Refused, match="self acceptance"):
        library().advance(cid, revision=1, target="sandbox_tested", receipt_ref=own)
    stale = issue("skill_tests", **dict(bindings, revision=2), test_ids=["public-check"])
    with pytest.raises(S.Refused, match="revision"):
        library().advance(cid, revision=1, target="sandbox_tested", receipt_ref=stale)
    missing = issue("skill_tests", **bindings, test_ids=[])
    with pytest.raises(S.Refused, match="every own test"):
        library().advance(cid, revision=1, target="sandbox_tested", receipt_ref=missing)


def test_restart_versions_and_permission_widening_refused(rig):
    store, _, library = rig
    cid = register(rig)
    validate(rig, cid)
    before = library().get(cid, 1)
    assert library().retrieve("utility")[0]["candidate_id"] == cid
    root = store.root
    store.close()
    replacement = Store(root)
    try:
        restarted = S.CandidateSkillLibrary(replacement, namespace="candidate-public")
        assert restarted.get(cid, 1) == before
        assert restarted.retrieve("utility")[0]["revision"] == 1
    finally:
        replacement.close()
    # Reopen the fixture Store object used by the rest of this test only.
    store.__init__(root)
    with pytest.raises(S.Refused, match="permission widening"):
        register(rig, package(version=2, tools=["utility.check", "utility.read"]))
    register(rig, package(version=2))
    assert library().get(cid, 1) == before
    assert library().get(cid, 2)["lifecycle"] == "proposed"
    with pytest.raises(S.Refused, match="unknown skill revision"):
        library().get(cid, 3)
    # A new revision cannot reuse the previous revision's own-test receipt.
    old_receipt = before["receipt_refs"][1]
    with pytest.raises(S.Refused, match="revision"):
        library().advance(cid, revision=2, target="sandbox_tested", receipt_ref=old_receipt)


def test_validation_and_activation_require_bound_independent_decisions(rig):
    store, issue, library = rig
    cid = register(rig)
    with pytest.raises(S.Refused, match="validated"):
        library().activation_request(cid, revision=1, decision_ref="absent")
    sandbox(rig, cid)
    weak = issue("skill_validation", **receipt_bindings(library(), cid), with_without_skill=True)
    with pytest.raises(S.Refused, match="baselines/retention"):
        library().advance(cid, revision=1, target="validated", receipt_ref=weak)
    # Finish validation without another own-test transition.
    comparison = store.put_artifact({"kind": "selection_decision", "decision": "SELECTED", "winner": "lineage"})
    strong = issue("skill_validation", **receipt_bindings(library(), cid), with_without_skill=True, retention_passed=True,
                   beats_compute_matched_retries=True, beats_raw_episode_retrieval=True,
                   baseline_arms=["B0", "B1", "B2", "B3"], cohort_revision="public", seeds=[1],
                   comparison_ref=comparison, candidate_lineage_id="lineage")
    library().advance(cid, revision=1, target="validated", receipt_ref=strong)
    store.set("current_checkpoint", "incumbent")
    checkpoint = store.put_artifact({"approved": True, "policy": {"kind": "selection_activation", "active": "lineage"}, "evidence": {}})
    store.set("checkpoint:" + checkpoint, True)
    store.set("review:" + checkpoint, {"decision": "PROMOTE"})
    decision = issue("promotion_decision", issuer="supervisor", skill_id="sk-public", revision=1,
                     definition_sha256=library().get(cid)["definition_sha256"], decision="promote", checkpoint_ref=checkpoint)
    result = library().activation_request(cid, revision=1, decision_ref=decision)
    assert result["promoted"] is False and result["status"] == "supervisor_activation_required"
    assert store.get("current_checkpoint") == "incumbent"
    assert library().get(cid)["lifecycle"] == "validated"


def test_top_three_retirement_and_negative_attribution(rig):
    _, issue, library = rig
    candidates = [register(rig, package(skill_id="sk-public-" + str(i))) for i in range(5)]
    for cid in candidates:
        validate(rig, cid)
    assert len(library().retrieve("utility", limit=99)) == 3
    cid = candidates[0]
    for i in range(3):
        ref = issue("skill_attribution", definition_sha256=library().get(cid)["definition_sha256"], revision=1,
                    cohort_revision="unused-" + str(i), used=False, attribution="neutral")
        library().record_cohort(cid, revision=1, receipt_ref=ref)
        library().record_cohort(cid, revision=1, receipt_ref=ref)
    assert library().get(cid)["lifecycle"] == "retired"
    assert cid not in {x["candidate_id"] for x in library().retrieve("utility", limit=99)}
    negative = candidates[1]
    ref = issue("skill_attribution", definition_sha256=library().get(negative)["definition_sha256"], revision=1,
                cohort_revision="negative", used=True, attribution="negative")
    library().record_cohort(negative, revision=1, receipt_ref=ref)
    assert library().get(negative)["lifecycle"] == "retired"


def test_baseline_plan_equal_budget_verified_raw_and_no_measured_claim(rig):
    store, issue, library = rig
    cid = register(rig)
    sandbox(rig, cid)
    refs = []
    for i in range(5):
        episode = {"task_id": "public-" + str(i), "objective": "utility repair", "origin": "simulated"}
        check = issue("episode_check", episode_sha256=S.sha(episode), passed=True)
        refs.append(issue("verified_episode", verdict="passed", independent_check_ref=check, episode=episode))
    plan = library().baseline_plan(manifest_id="public-manifest", cohort_revision="synthetic-cohort", seeds=[7, 9],
                                   budget={"inference_tokens": 100, "wall_s": 10}, extra_inference_tokens=70,
                                   retry_token_cap=30, episode_refs=refs, query="utility")
    assert [a["arm"] for a in plan["arms"]] == ["B0", "B1", "B2", "B3"]
    assert all(a["budget"] == plan["arms"][0]["budget"] and a["seeds"] == [7, 9] for a in plan["arms"])
    assert plan["arms"][1]["retry_token_budgets"] == [30, 30, 10]
    assert len(plan["arms"][2]["episode_refs"]) == 3
    assert plan["arms"][3]["skills"][0]["candidate_id"] == cid
    assert plan["results"] is None and plan["learning_gain"] is None and plan["status"] == "planned_not_measured"
    with pytest.raises(S.Refused, match="lacks independent"):
        library().baseline_plan(manifest_id="m", cohort_revision="c", seeds=[1], budget={"inference_tokens": 100},
                                extra_inference_tokens=1, retry_token_cap=1, episode_refs=["artifacts/absent.json"])


def test_canonical_root_is_refused_without_constructing_it():
    class Fake:
        root = "C:/hive-work/demo/c5d"
    with pytest.raises(S.Refused, match="canonical/live"):
        S.CandidateSkillLibrary(Fake(), namespace="public")
