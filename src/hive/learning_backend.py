"""CPU-only adapter readiness projections; no trainer, model or device calls.

The frozen adapter_learning.validate_manifest stays the compatibility authority.
Inventory reports installed distribution metadata without importing torch.
"""
from importlib import metadata
from pathlib import Path
import re
import sys
from copy import deepcopy
from hive.adapter_learning import validate_manifest

SHA = re.compile(r"[0-9a-f]{64}\Z")
ARMS = {"F": "fixed incumbent", "H": "harness only", "W": "weights only",
        "HW": "harness then weights", "S": "stagewise weights then harness",
        "C": "alternating co-optimization"}


def installed_inventory(search_path=None):
    result = {}
    installed = None
    if search_path is not None:
        path = Path(search_path)
        if not path.is_dir():
            raise ValueError("package metadata directory missing")
        installed = {d.metadata["Name"].lower().replace("_", "-"): d.version
                     for d in metadata.distributions(path=[str(path)]) if d.metadata["Name"]}
    for name in ("torch", "transformers", "peft", "trl", "unsloth", "llama-cpp-python", "vllm"):
        try:
            result[name] = metadata.version(name) if installed is None else installed.get(name)
        except metadata.PackageNotFoundError:
            result[name] = None
    return {"installed_distributions": result, "device_loaded": False,
            "metadata_scope": str(Path(search_path).resolve()) if search_path else "current interpreter distributions",
            "inspector_python": sys.executable,
            "runtime_compatibility": "unverified", "training_ran": False,
            "peak_vram_mib": None, "physical_resident_binding": None}


def identity_findings(identity):
    """A logical API model name/settings never attest loaded file/GPU identity."""
    issues = []
    if not isinstance(identity, dict):
        return ["identity_missing"]
    for field in ("base_sha256", "tokenizer_sha256", "template_sha256"):
        if not isinstance(identity.get(field), str) or not SHA.fullmatch(identity[field]):
            issues.append(field + "_unknown")
    if identity.get("binding_kind") != "verified_physical" or not identity.get("binding_receipt_ref"):
        issues.append("physical_runtime_binding_unknown")
    for field in ("backend", "backend_version", "quantization", "base_revision"):
        if not isinstance(identity.get(field), str) or not identity[field].strip():
            issues.append(field + "_unknown")
    return issues


def training_readiness(*, identity, adapter_manifest, qualification, authority):
    """Describe missing evidence, never authorize work or mutate any store.

Qualification and authority are trusted receipt projections produced by the
existing supervisor/evaluator. This helper is not a trust boundary or a lease.
"""
    blockers = identity_findings(identity)
    try:
        validate_manifest(adapter_manifest)
    except (ValueError, TypeError) as exc:
        blockers.append("adapter_manifest_invalid:" + str(exc))
    else:
        for field in ("base_sha256", "tokenizer_sha256", "template_sha256", "base_revision"):
            if adapter_manifest.get(field) != identity.get(field):
                blockers.append("train_serve_identity_mismatch:" + field)
    if qualification.get("non_weight_acceptance_verified") is not True:
        blockers.append("G7_non_weight_acceptance_missing")
    if type(qualification.get("eligible_trajectories")) is not int or qualification["eligible_trajectories"] < 200:
        blockers.append("G7_fewer_than_200_eligible_trajectories")
    families = qualification.get("eligible_family_ids", [])
    if not isinstance(families, list) or len(set(families)) < 3:
        blockers.append("G7_fewer_than_three_eligible_families")
    for key in ("rights_verified", "taint_scan_passed", "secret_scan_passed", "assistant_loss_mask_verified",
                "tokenizer_template_parity_verified", "zero_adapter_parity_verified"):
        if qualification.get(key) is not True:
            blockers.append(key + "_missing")
    for key in ("gpu_training_authorized", "lease_ready", "foreground_clear", "resource_paths_admitted"):
        if authority.get(key) is not True:
            blockers.append(key + "_missing")
    return {"ready_for_owner_review": not blockers, "blockers": sorted(set(blockers)),
            "execution_authorized": False, "scope": "preflight only; existing owner must independently gate execution"}


def comparison_plan(*, identity, adapter_manifest, qualification, authority, measurement):
    training = training_readiness(identity=identity, adapter_manifest=adapter_manifest,
                                  qualification=qualification, authority=authority)
    common = identity_findings(identity)
    for key in ("X3_isolation_proven", "AA_complete", "preregistration_committed", "F5_floor_ready"):
        if measurement.get(key) is not True:
            common.append(key + "_missing")
    arms = []
    for arm, description in ARMS.items():
        problems = common + (training["blockers"] if arm in {"W", "HW", "S", "C"} else [])
        arms.append({"arm": arm, "description": description,
                     "state": "blocked" if problems else "ready_for_owner_review",
                     "blockers": sorted(set(problems)), "measured_results": None})
    return {"schema_version": 2, "arms": arms, "identity": deepcopy(identity),
            "training": training, "measured_comparison": False,
            "gpu_seconds": None, "provider_cost": None,
            "execution_authorized": False}
