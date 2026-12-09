"""PA-02 / X4: immutable full-stack manifest + a read-only/propose-only view of the EXISTING checkpoint pointer.

A manifest is one content-addressed record (manifest_id = sha256 of its canonical body) stored through learning_records (kind "manifest").
It pins components by hash/revision; unknown components stay null; nothing is guessed. There is NO "ACTIVE" store here: the active
manifest is whatever the existing Checkpoints `current_checkpoint` policy names (kind selection_activation, active == manifest_id).

Authority: this module has no function that writes `current_checkpoint`/`previous_checkpoint`, calls Checkpoints.promote/promote_fixture/
rollback, or accepts an actor/role string. `propose_activation` only builds + saves a checkpoint (an inert artifact) after verifying the
recorded evidence; moving the pointer stays with the existing master/supervisor path (review_gate verdict in production, labelled
fixture store in tests). The git registry is referenced by commit, not reimplemented; adapters/artifacts are referenced by sha256.
"""
from __future__ import annotations

import hashlib
import re

from . import learning_records as R
from .checkpoint_manager import Checkpoints, SELECTION_KIND
from .storage import _json

PLACEHOLDER = "0" * 64
REQUIREMENT = "hive-active-manifest"
REQUIREMENT_SHA256 = hashlib.sha256(REQUIREMENT.encode()).hexdigest()
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _opt(chk):
    return lambda v, f: None if v is None else chk(v, f)


def _commit(v, f):
    if v is None: return None
    if not isinstance(v, str) or not _COMMIT.fullmatch(v): R._fail(f, "must be a lowercase 40/64-hex commit or null")
    return v


def _tribool(v, f):
    if v is not None and type(v) is not bool: R._fail(f, "must be true, false or null (unknown)")
    return v


_S = R._str()


def manifest_hash(body):
    return hashlib.sha256(_json({k: v for k, v in body.items() if k != "manifest_id"}).encode()).hexdigest()


def _extra(b):
    if b["manifest_id"] != PLACEHOLDER and b["manifest_id"] != manifest_hash(b): R._fail("manifest_id", "does not equal the sha256 of the canonical body")
    if b["parent_manifest_id"] == b["manifest_id"]: R._fail("parent_manifest_id", "a manifest cannot be its own parent")
    if b["adapter"]["adapter_id"] and not b["adapter"]["sha256"]: R._fail("adapter.sha256", "an adapter id requires its pinned sha256")


R.register_kind("manifest", R.Kind("manifest_id", {
    "manifest_id": (R._hex(64, False), R._REQ), "parent_manifest_id": (R._hex(64), None), "created_at": (_S, None),
    "base_model": (R._obj({"name": _S, "file_sha256": R._hex(64), "quantization": _S, "backend": _S, "backend_version": _S}), {}),
    "adapter": (R._obj({"adapter_id": _S, "sha256": R._hex(64), "scale": R._num(True)}), {}),
    "harness": (R._obj({"git_commit": _commit, "dirty": _tribool}), {}),
    "skills": (R._obj({"registry_commit": _commit, "enabled_skill_ids": _opt(R._strs)}), {}),
    "memory": (R._obj({"snapshot_id": _S, "policy_revision": _S}), {}),
    "router_revision": (_S, None), "selector_revision": (_S, None), "improver_revision": (_S, None),
    "inference_params": (R._obj({"temperature": R._num(True, 0), "top_p": R._num(True, 0, 1), "seed_policy": _S, "context_length": R._int(1)}), {}),
    "checker_revision_seen": (_S, None), "promotion_decision_ref": (_S, None),
}, _extra))


def build_manifest(fields):
    """Add the content-addressed manifest_id to component fields (everything unspecified stays null)."""
    if "manifest_id" in fields: raise R.RecordError("manifest_id is derived, not supplied")
    body = R.validate("manifest", {**fields, "manifest_id": PLACEHOLDER})
    body["manifest_id"] = manifest_hash(body)
    return R.validate("manifest", body)


def put_manifest(store, manifest):
    """Immutable + idempotent. The parent manifest must already exist (rollback needs it); a different body under one id is impossible
    because the id IS the body hash."""
    body = R.validate("manifest", manifest)
    if body["manifest_id"] == PLACEHOLDER: raise R.RecordError("unbuilt manifest (placeholder id); use build_manifest")
    if body["parent_manifest_id"] is not None and R.get_record(store, "manifest", body["parent_manifest_id"]) is None:
        raise R.RecordError("parent manifest is not in the store")
    return R.put_record(store, "manifest", body)


def verify_manifest(store, manifest_id):
    """Load with full verification: artifact digest, kv==artifact, id==sha256(body), component schema. Raises on any mutation."""
    m = R.get_record(store, "manifest", manifest_id)
    if m is None: raise KeyError(manifest_id)
    if manifest_hash(m) != manifest_id or m["manifest_id"] != manifest_id: raise R.RecordError("manifest body no longer hashes to its id")
    return R.validate_stored("manifest", m)


def component_hashes(m):
    """Flat, deterministic identity of every pinned component (what a restarted session must resolve identically)."""
    pins = {"base_model.file_sha256": m["base_model"]["file_sha256"], "adapter.sha256": m["adapter"]["sha256"], "harness.git_commit": m["harness"]["git_commit"],
            "skills.registry_commit": m["skills"]["registry_commit"], "memory.snapshot_id": m["memory"]["snapshot_id"], "router_revision": m["router_revision"],
            "selector_revision": m["selector_revision"], "improver_revision": m["improver_revision"]}
    return {"manifest_id": m["manifest_id"], **dict(sorted(pins.items())), "enabled_skill_ids": sorted(m["skills"]["enabled_skill_ids"] or [])}


def promotable_problems(m):
    """Why a manifest cannot be a promotion target yet (unknown pins are reported, never defaulted)."""
    p = []
    if m["harness"]["git_commit"] is None: p.append("harness.git_commit unknown")
    if m["harness"]["dirty"] is not False: p.append("harness.dirty is not False (dirty or unknown tree cannot be pinned)")
    if m["base_model"]["file_sha256"] is None: p.append("base_model.file_sha256 unknown")
    if m["skills"]["enabled_skill_ids"] and m["skills"]["registry_commit"] is None: p.append("enabled skills without a pinned registry commit")
    return p


# ---------------------------------------------------------------- existing checkpoint pointer: read, verify, propose (never move)
def pointer_state(store):
    return {"current_checkpoint": store.get("current_checkpoint"), "previous_checkpoint": store.get("previous_checkpoint")}


def active_manifest(store):
    """The manifest named by the existing current checkpoint (read-only; component hashes verified), or None."""
    cur = Checkpoints(store).current()
    pol = cur and cur["policy"]
    if not (isinstance(pol, dict) and pol.get("kind") == SELECTION_KIND and pol.get("manifest_id")): return None
    return verify_manifest(store, pol["manifest_id"])


def activation_policy(manifest, *, decision_id, fixture=False):
    """Typed selection policy the EXISTING Checkpoints compatibility rules understand: predecessor must equal the active manifest."""
    return {"kind": SELECTION_KIND, "requirement_sha256": REQUIREMENT_SHA256, "candidate_kind": "procedure", "active": manifest["manifest_id"],
            "predecessor": manifest["parent_manifest_id"], "comparison": decision_id, "decision_ref": decision_id, "controlled_fixture": bool(fixture),
            "manifest_id": manifest["manifest_id"]}


def propose_activation(store, decision_id, *, fixture=False):
    """Verify a recorded promotion_decision end to end and save an inert checkpoint for the existing promote path. Never switches the pointer
    (`promoted` is always False). Binds: decision -> stored candidate (base_manifest_id == from, source binding) -> prereg (candidate_id, committed,
    freeze order verified) -> reproducible meets_criteria analysis -> candidate-arm episodes (manifest_id == to, candidate source in the episode AND
    in its outcome/evaluation artifacts) and incumbent-arm episodes (manifest_id == from). Also refuses an unverifiable/dirty target, a protected
    regression and a stale predecessor."""
    from . import learning_protocol as P
    d = R.get_record(store, "promotion_decision", decision_id)
    if d is None: raise R.RecordError(f"unknown promotion_decision {decision_id!r}")
    if d["protected_regression_result"] != "pass": raise R.RecordError("protected regression result is not 'pass'")
    if not (d["candidate_id"] and d["to_manifest_id"] and d["from_manifest_id"] and d["prereg_ref"] and d["result_refs"]):
        raise R.RecordError("decision must cite candidate_id, from/to manifest ids, prereg_ref and result_refs")
    cand = R.get_record(store, "candidate", d["candidate_id"])
    if cand is None: raise R.RecordError(f"decision candidate {d['candidate_id']!r} is not a stored candidate record")
    if cand["base_manifest_id"] != d["from_manifest_id"]: raise R.RecordError("candidate.base_manifest_id != decision.from_manifest_id")
    if cand["prereg_ref"] not in (None, d["prereg_ref"]): raise R.RecordError("candidate.prereg_ref names another prereg")
    pre = R.get_record(store, "prereg", d["prereg_ref"])
    if pre is None or pre["candidate_id"] != d["candidate_id"]: raise R.RecordError("prereg is missing or does not evaluate the decision's candidate")
    order = P.verify_prereg_order(store, d["prereg_ref"])
    if order["ok"] is not True: raise R.RecordError("prereg freeze order not verified: " + "; ".join(order["violations"][:3]))
    bind = P.verify_candidate_binding(store, d["prereg_ref"])
    if not bind["ok"] or bind["to_manifest_id"] != d["to_manifest_id"] or bind["from_manifest_id"] != d["from_manifest_id"]:
        raise R.RecordError("candidate/episode/manifest/source binding failed: " + "; ".join(bind["problems"] or ["to/from manifest mismatch"]))
    target = verify_manifest(store, d["to_manifest_id"])
    if target["parent_manifest_id"] != d["from_manifest_id"]: raise R.RecordError("decision from_manifest_id is not the target's parent")
    bad = promotable_problems(target)
    if bad: raise R.RecordError("target manifest is not promotable: " + "; ".join(bad))
    cur = active_manifest(store)
    if (cur["manifest_id"] if cur else None) != d["from_manifest_id"]: raise R.RecordError("stale decision: from_manifest_id is not the active manifest")
    for ref in d["result_refs"]:
        a = R.get_record(store, "analysis_result", ref)
        if a is None or a["prereg_id"] != d["prereg_ref"] or a["decision"].get("outcome") != "meets_criteria":
            raise R.RecordError(f"result {ref!r} is not a meets_criteria analysis of the cited prereg")
        if not P.reproduce(store, ref)["reproduced"]: raise R.RecordError(f"analysis {ref!r} does not reproduce from stored raw results and frozen cohorts")
    ref = Checkpoints(store).save(activation_policy(target, decision_id=decision_id, fixture=fixture), {"decision_id": decision_id, "result_refs": d["result_refs"]}, approved=True)
    return {"checkpoint": ref, "promoted": False, "note": "pointer unchanged; only the existing master/supervisor Checkpoints path may promote"}


def rollback_plan(store):
    """Where ACTIVE would be repointed (the parent manifest) and the check that must follow; executing it stays with the existing path."""
    cur = active_manifest(store)
    if cur is None or cur["parent_manifest_id"] is None: return {"possible": False}
    return {"possible": True, "restore_manifest_id": cur["parent_manifest_id"], "rejected_manifest_retained": cur["manifest_id"],
            "then": "rerun smoke and compare with pre-promotion receipts via learning_protocol.rollback_check"}
