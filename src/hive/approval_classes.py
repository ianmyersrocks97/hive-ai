"""P1-11: four approval classes on top of the existing default-deny R0..R3 levels.

ROUTINE needs zero prompts. Only DESTRUCTIVE, EXTERNAL_DEPLOY, SENSITIVE_DATA and OVERSPEND need an approval.
R0/R1 are exactly `pantheon_policy.ALLOWED_RISKS` (confined Look/Make); R2 (Change/Remove/user files) is DESTRUCTIVE;
R3 (external reach, sensitive control) is EXTERNAL_DEPLOY, or SENSITIVE_DATA when flagged. Unknown risk fails closed.
Pure functions, no I/O. The path/tool grant layer (`decision_gateway` PERMISSION_CHECK) is a separate, later check.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Mapping

from .pantheon_policy import ALLOWED_RISKS


class ApprovalClass(str, Enum):
    ROUTINE = "ROUTINE"
    DESTRUCTIVE = "DESTRUCTIVE"
    EXTERNAL_DEPLOY = "EXTERNAL_DEPLOY"
    SENSITIVE_DATA = "SENSITIVE_DATA"
    OVERSPEND = "OVERSPEND"


class ApprovalRequired(PermissionError):
    def __init__(self, classes):
        self.classes = sorted(c.value for c in classes)
        super().__init__("approval required: " + ", ".join(self.classes))


_PRIORITY = (ApprovalClass.SENSITIVE_DATA, ApprovalClass.EXTERNAL_DEPLOY, ApprovalClass.OVERSPEND, ApprovalClass.DESTRUCTIVE)
_DESTRUCTIVE_PERMISSIONS = {"Change", "Remove", "Erase"}


def approval_classes(action: Mapping[str, Any]) -> frozenset:
    """Every class this action needs approval for, or {ROUTINE}. Typed fields only; free text is never read.

    Fields: risk (R0..R3, default R1), permission, destructive, external, sensitive, touches_user_files,
    spend_usd, budget_remaining_usd (None = unlimited, still metered).
    """
    risk = action.get("risk", "R1")
    found = set()
    if risk not in ("R0", "R1", "R2", "R3"):
        found.add(ApprovalClass.DESTRUCTIVE)  # fail closed
    elif risk not in ALLOWED_RISKS:
        found.add(ApprovalClass.DESTRUCTIVE if risk == "R2" else ApprovalClass.EXTERNAL_DEPLOY)
    if action.get("destructive") is True or action.get("touches_user_files") is True or action.get("permission") in _DESTRUCTIVE_PERMISSIONS:
        found.add(ApprovalClass.DESTRUCTIVE)
    if action.get("external") is True or action.get("deploy") is True:
        found.add(ApprovalClass.EXTERNAL_DEPLOY)
    if action.get("sensitive") is True:
        found.add(ApprovalClass.SENSITIVE_DATA)
    spend, left = action.get("spend_usd") or 0, action.get("budget_remaining_usd")
    if left is not None and spend > left:
        found.add(ApprovalClass.OVERSPEND)
    return frozenset(found) or frozenset({ApprovalClass.ROUTINE})


def approval_class(action: Mapping[str, Any]) -> ApprovalClass:
    """The single most restrictive class (SENSITIVE_DATA > EXTERNAL_DEPLOY > OVERSPEND > DESTRUCTIVE > ROUTINE)."""
    found = approval_classes(action)
    return next((c for c in _PRIORITY if c in found), ApprovalClass.ROUTINE)


def requires_approval(action: Mapping[str, Any]) -> bool:
    return ApprovalClass.ROUTINE not in approval_classes(action)


def require(action: Mapping[str, Any], approved=()) -> frozenset:
    """Return the action's classes if every non-routine one is in `approved`; else raise ApprovalRequired."""
    found, ok = approval_classes(action), {ApprovalClass(a) for a in approved}
    missing = {c for c in found if c is not ApprovalClass.ROUTINE} - ok
    if missing:
        raise ApprovalRequired(missing)
    return found


def step_action(capability: str, spec: Mapping[str, Any], step: Mapping[str, Any] | None = None, remaining_usd=None) -> dict:
    """Typed action for one work-order step. Tools run with confined output (R1) unless their registry spec declares more."""
    keys = ("risk", "permission", "destructive", "external", "deploy", "sensitive", "touches_user_files", "spend_usd")
    action = {k: spec[k] for k in keys if k in spec}
    action.update({k: (step or {})[k] for k in ("spend_usd",) if k in (step or {})})
    action.update(capability=capability, budget_remaining_usd=remaining_usd)
    return action
