from copy import deepcopy
import sys
import pytest
from hive import learning_backend as B


def known():
    identity = {"base_sha256": "a"*64, "tokenizer_sha256": "b"*64, "template_sha256": "c"*64,
                "binding_kind": "verified_physical", "binding_receipt_ref": "fixture-binding",
                "backend": "fixture", "backend_version": "1", "quantization": "fp32", "base_revision": "fixture"}
    adapter = dict(identity, adapter_format="peft-lora", trainer="fixture", serving_provider="fixture",
                   dataset_ref="fixture-data", target_modules=["q_proj"])
    qualification = dict(non_weight_acceptance_verified=True, eligible_trajectories=200,
                         eligible_family_ids=["F1", "F2", "F4"])
    qualification.update({k: True for k in ("rights_verified", "taint_scan_passed", "secret_scan_passed",
        "assistant_loss_mask_verified", "tokenizer_template_parity_verified", "zero_adapter_parity_verified")})
    authority = dict(gpu_training_authorized=True, lease_ready=True, foreground_clear=True, resource_paths_admitted=True)
    return dict(identity=identity, adapter_manifest=adapter, qualification=qualification, authority=authority)


def test_logical_name_is_not_physical_binding():
    result = B.identity_findings({"name": "resident-gptoss", "settings_count": 31, "binding_kind": "LMStudioAPI"})
    assert "physical_runtime_binding_unknown" in result and "base_sha256_unknown" in result


def test_g7_and_training_authority_remain_independent():
    kw = known()
    kw["qualification"]["non_weight_acceptance_verified"] = False
    kw["qualification"]["eligible_trajectories"] = 199
    kw["qualification"]["eligible_family_ids"] = ["F1", "F1", "F2"]
    kw["authority"]["gpu_training_authorized"] = False
    result = B.training_readiness(**kw)
    assert len([x for x in result["blockers"] if x.startswith("G7")]) == 3
    assert "gpu_training_authorized_missing" in result["blockers"]
    assert not result["execution_authorized"]


@pytest.mark.parametrize("field", ["base_sha256", "tokenizer_sha256", "template_sha256", "base_revision"])
def test_mismatched_serving_and_training_identity_refused(field):
    kw = known()
    kw["adapter_manifest"][field] = "d" * 64
    assert "train_serve_identity_mismatch:" + field in B.training_readiness(**kw)["blockers"]


def test_six_arms_keep_distinct_blockers_and_no_fabricated_results():
    kw = known()
    kw["qualification"]["non_weight_acceptance_verified"] = False
    plan = B.comparison_plan(**kw, measurement={})
    assert [x["arm"] for x in plan["arms"]] == ["F", "H", "W", "HW", "S", "C"]
    assert all(x["state"] == "blocked" and x["measured_results"] is None for x in plan["arms"])
    assert not any(x.startswith("G7") for x in plan["arms"][0]["blockers"])
    assert any(x.startswith("G7") for x in plan["arms"][2]["blockers"])
    assert plan["gpu_seconds"] is None


def test_preflight_is_never_execution_authority_and_does_not_import_torch():
    prior = set(sys.modules)
    kw = known()
    before = deepcopy(kw)
    ready = B.training_readiness(**kw)
    assert ready["ready_for_owner_review"] and not ready["execution_authorized"]
    inventory = B.installed_inventory()
    assert not inventory["device_loaded"] and inventory["physical_resident_binding"] is None
    assert "torch" not in set(sys.modules) - prior
    assert kw == before


def test_alternate_environment_inventory_reads_metadata_without_importing(tmp_path):
    dist = tmp_path / "torch-1.2.3.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: torch\nVersion: 1.2.3\n", encoding="utf-8")
    prior = set(sys.modules)
    result = B.installed_inventory(tmp_path)
    assert result["installed_distributions"]["torch"] == "1.2.3"
    assert result["installed_distributions"]["peft"] is None
    assert result["metadata_scope"] == str(tmp_path.resolve())
    assert "torch" not in set(sys.modules) - prior
