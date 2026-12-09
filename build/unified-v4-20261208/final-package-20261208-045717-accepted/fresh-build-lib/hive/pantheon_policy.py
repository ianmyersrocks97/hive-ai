"""S08 narrow deterministic local policy: receipts for confined R0 Look / R1 Make output operations only.

What this is: a pure derivation plus an immutable receipt in the existing Store typed journal. What it is NOT: a grant issuer,
a consent mechanism, a scheduler or a permission UI. Fixed default deny.

Operation, permission, risk and scope are DERIVED from the authenticated bound contract (`pantheon_runtime.execution_binding`),
the canonical tool identity (operator id, live descriptor, pinned sources), the job's requirement revision and the physical
output location (confined under the Store, no linked ancestor). No caller boolean, flag or path chooses any of them.

Allowed: Make (R1) of the fixed bounded tools inside `output/workorders/<job>/step-N` of the same Store, zero spend, no network,
no sensing, no user files. The user's existing local task instruction authorises Make in an explicit Store; no `user_action`
grant is fabricated and none is needed for R1 policy (`pantheon_contracts.gate_effect` requires only `policy`).
Everything else (R2/R3, sensitive, Reach/network, Sense/Control, Spend, Change/Remove) stays explicitly UNSUPPORTED here: it needs
its own real backup/pre/post/grant receipts, which this module never creates.

Receipts are owner events (`pantheon.policy.issued`) with an immutable after-artifact. Reading re-derives the whole receipt from the
CURRENT state, so source/policy/tool/revision/binding/output drift invalidates it instead of relabelling it.
"""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path

from . import operator_runtime as O
from . import pantheon_contracts as PC
from .pantheon_verification import VerificationError, _owned

SCHEMA = "hive-pantheon-policy-v1"
PREFIX = "pantheon/policy/"
EVENT = "pantheon.policy.issued"
ISSUER = "slot:position:S08"
ALLOWED_RISKS = ("R0", "R1")
UNSUPPORTED = {
    "R2": "needs exact precheck + postcheck + restorable backup receipts; none is wired",
    "R3": "needs an action-specific authenticated user grant; this module never creates grants or consent",
    "sensitive/Sense/Control": "needs its own grant receipt",
    "Reach/network/downloads": "not an operation of this policy",
    "Spend": "defaults to zero; no user-supplied limit receipt exists",
    "Change/Remove/Erase/user files": "not confined local output",
}


class PolicyDenied(ValueError):
    """No applicable allow policy: nothing may run. `reasons` lists stable codes."""
    def __init__(self, message, reasons=()):
        super().__init__(message)
        self.reasons = list(reasons)


def _sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else PC.canonical_json(value).encode("utf-8")).hexdigest()


def _rules():
    """Fixed table: canonical operator id -> (permission, effect class). Anything absent is denied."""
    from . import pantheon_operators as PO
    rows = {"hive:tool:site.audit@1": ["Make", "idempotent"], "hive:tool:site.preview@1": ["Make", "idempotent"]}
    rows.update({t["operator"]: ["Make", "idempotent"] for t in PO.list_tools()})
    return rows


def source_fingerprint():
    """Hash of this policy's own source plus its rules table: part of every receipt's identity."""
    return _sha({"source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "rules": _rules(), "allowed_risks": list(ALLOWED_RISKS)})


def limits():
    return {"allowed": {"permissions": ["Look (R0)", "Make (R1)"], "scope": "fixed bounded tools into the job's own Store output folder",
                        "tools": sorted(_rules()), "spend": 0, "network": False, "downloads": False, "sensing": False, "user_files": False},
            "unsupported": dict(UNSUPPORTED), "default": "deny", "source_policy_fingerprint": source_fingerprint()}


def evaluate(s, job_id, step, *, job=None):
    """Pure/read-only derivation. -> {decision, reasons, operation, risk, receipt_id?, body?}. Never writes, never raises for denial."""
    from . import pantheon_runtime as P, work_orders as W
    deny = lambda *r: {"decision": "deny", "reasons": list(r), "operation": None, "risk": None}
    job = job or s.get(W.JOB + job_id)
    if job is None:
        return deny("no_such_job")
    try:
        binding = P.execution_binding(s, job)
    except (ValueError, KeyError, OSError) as exc:
        return deny("binding_refused: " + str(exc)[:200])
    if binding is None:
        return deny("not_a_pantheon_bound_job")
    mapping = next((m for m in binding["mapping"] if m["step"] == step), None)
    if mapping is None:
        return deny("step_not_in_bound_mapping")
    saved = s.read_artifact(job["definition_ref"])
    if step > len(saved["order"]["steps"]) or saved["order"]["steps"][step - 1]["capability"] != mapping["capability"]:
        return deny("step_differs_from_bound_mapping")
    rules = _rules()
    rule = rules.get(mapping["operator"])
    if rule is None:
        return deny("tool_not_in_default_deny_table")
    permission, effect = rule
    rev = job.get("requirement_revision", 1)
    jid = job["job_id"]
    task = s.read_artifact(binding["task_ref"])
    operation = {"operation_id": f"hive:op:{jid}/r{rev}/step-{step}", "permission": permission, "scope": f"hive:scope:store-output/{jid}",
                 "effect_class": effect, "sandbox": True, "external": False, "touches_user_files": False}
    risk = PC.risk_for_operation(operation)
    reasons = []
    if risk not in ALLOWED_RISKS:
        reasons.append(f"risk_{risk}_unsupported_pending_receipts")
    if task["risk"] != risk:
        reasons.append("declared_task_risk_differs_from_computed_operation_risk")
    if any(task["budget"].get(k) not in (None, 0) for k in ("input_tokens", "output_tokens", "spend")):
        reasons.append("nonzero_model_or_spend_budget")
    relative = f"output/workorders/{jid}/step-{step}"
    try:
        W.confined_output(s.root, Path(s.root) / relative)
    except (W.IntegrityError, OSError, ValueError) as exc:
        reasons.append("output_location_not_confined: " + str(exc)[:120])
    if reasons:
        return dict(deny(*reasons), operation=operation, risk=risk)
    tool = P.tool_identity(s, job, saved, mapping["capability"])
    subject = {"job_id": jid, "step": step, "requirement_revision": rev, "capability": mapping["capability"], "operator": mapping["operator"],
               "tool": tool, "binding_authority_ref": binding["authority_ref"], "task_sha256": binding["task_sha256"],
               "recipe_id": binding["recipe_id"], "definition_ref": job["definition_ref"], "output_location": relative,
               "intent": {"task_id": task["task_id"], "task_rev": task["task_rev"], "mode": task["mode"], "activity": task["activity"]}}
    evidence = {"schema": SCHEMA, "operation": operation, "risk": risk, "subject": subject, "source_policy_fingerprint": source_fingerprint()}
    rid = "hive:policy:" + _sha(evidence)
    receipt = {"id": rid, "kind": "policy", "issuer": ISSUER, "status": "active", "subject": operation["operation_id"], "scope": operation["scope"],
               "permission": permission, "decision": "allow", "risk": risk, "evidence_ids": ["hive:evidence:" + _sha(evidence)],
               "source_policy_fingerprint": evidence["source_policy_fingerprint"], "pins": subject}
    return {"decision": "allow", "reasons": [], "operation": operation, "risk": risk, "receipt_id": rid,
            "body": {"schema": SCHEMA, "id": rid, "receipt": receipt, "evidence": evidence}}


def issue(s, job_id, step):
    """Write (once, idempotently) the immutable receipt for an ALLOWED operation. Must not be called inside an open transaction."""
    ev = evaluate(s, job_id, step)
    if ev["decision"] != "allow":
        raise PolicyDenied("S08 default deny: " + "; ".join(ev["reasons"]), ev["reasons"])
    body, key = ev["body"], PREFIX + ev["receipt_id"]
    with O._txn(s):
        if s.get(key) is None:
            s.commit_in_txn(key, fence=None, event_id="s08:" + body["id"], event_type=EVENT, mutate=lambda row: row.update(body), job_id=key, create=True)
        elif _owned(s, key, EVENT) != body:
            raise PolicyDenied("existing policy receipt identity conflict", ["identity_conflict"])
    return copy.deepcopy(body)


def read_receipt(s, receipt_id):
    """Authenticated read: owner event + immutable artifact + FULL re-derivation from the current state."""
    PC.qualified_reference(receipt_id, prefix="hive:policy:")
    body = _owned(s, PREFIX + receipt_id, EVENT)
    subject = (body.get("evidence") or {}).get("subject") or {}
    ev = evaluate(s, subject.get("job_id"), subject.get("step"))
    if ev["decision"] != "allow" or ev["body"] != body or body.get("id") != receipt_id:
        raise PolicyDenied("policy receipt no longer matches the current bound contract, tool, source, revision or location", ev["reasons"])
    return copy.deepcopy(body)


def authority(s):
    """AuthorityContext resolving ONLY authenticated, currently-valid S08 receipts of this Store."""
    def resolve(receipt_id):
        try:
            return read_receipt(s, receipt_id)["receipt"]
        except (ValueError, KeyError, OSError, VerificationError, PC.ContractError):
            return None
    return PC.AuthorityContext(resolve)


def gate(s, job_id, step):
    """Effect gate for one step: ready only when an applicable current policy receipt exists. Read-only."""
    ev = evaluate(s, job_id, step)
    if ev["decision"] != "allow":
        return {"required": ["policy"], "missing": ["policy"], "ready": False, "decision": "deny", "reasons": ev["reasons"], "receipt_id": None,
                "risk": ev["risk"]}
    rid = ev["receipt_id"]
    issued = s.get(PREFIX + rid) is not None
    try:
        result = PC.gate_effect(dict(ev["operation"], receipts={"policy": rid}) if issued else ev["operation"], authority=authority(s))
    except PC.ContractError as exc:
        return {"required": ["policy"], "missing": ["policy"], "ready": False, "decision": "allow", "reasons": ["receipt_not_applicable: " + str(exc)[:160]],
                "receipt_id": rid, "risk": ev["risk"]}
    return {"required": result["required"], "missing": result["missing"], "ready": result["ready"], "decision": "allow", "reasons": [],
            "receipt_id": rid if issued else None, "risk": result["risk"], "expected_receipt_id": rid}


def require(s, job_id, step):
    """Executor boundary check: raises PolicyDenied unless an applicable current receipt exists. Read-only (usable inside a transaction)."""
    g = gate(s, job_id, step)
    if not g["ready"]:
        raise PolicyDenied("no applicable S08 policy receipt for step %s: %s" % (step, "; ".join(g["reasons"]) or "not issued"), g["reasons"])
    return g["receipt_id"]
