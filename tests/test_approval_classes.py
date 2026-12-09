"""P1-11: routine work needs zero prompts; only four classes need approval."""
import json

import pytest

from hive import approval_classes as AC
from hive import disk_admission as disk
from hive import work_orders as W
from hive.approval_classes import ApprovalClass as C


@pytest.fixture(autouse=True)
def _disk_capacity(monkeypatch):
    monkeypatch.setattr(disk, "free_bytes", lambda path: 8 << 30)


@pytest.mark.parametrize("action,expected", [
    ({"risk": "R0"}, C.ROUTINE), ({"risk": "R1"}, C.ROUTINE), ({}, C.ROUTINE),
    ({"risk": "R2"}, C.DESTRUCTIVE), ({"permission": "Remove"}, C.DESTRUCTIVE), ({"destructive": True}, C.DESTRUCTIVE),
    ({"risk": "R3"}, C.EXTERNAL_DEPLOY), ({"external": True}, C.EXTERNAL_DEPLOY), ({"deploy": True}, C.EXTERNAL_DEPLOY),
    ({"sensitive": True}, C.SENSITIVE_DATA), ({"risk": "R3", "sensitive": True}, C.SENSITIVE_DATA),
    ({"spend_usd": 5, "budget_remaining_usd": 1}, C.OVERSPEND),
    ({"risk": "R9"}, C.DESTRUCTIVE),   # unknown risk fails closed
])
def test_each_action_maps_to_its_class(action, expected):
    assert AC.approval_class(action) is expected
    assert AC.requires_approval(action) is (expected is not C.ROUTINE)


def test_spend_within_budget_or_unlimited_is_routine():
    assert AC.approval_class({"spend_usd": 1, "budget_remaining_usd": 1}) is C.ROUTINE
    assert AC.approval_class({"spend_usd": 1e6, "budget_remaining_usd": None}) is C.ROUTINE


@pytest.mark.parametrize("action,cls", [({"risk": "R2"}, C.DESTRUCTIVE), ({"external": True}, C.EXTERNAL_DEPLOY),
                                         ({"sensitive": True}, C.SENSITIVE_DATA), ({"spend_usd": 2, "budget_remaining_usd": 1}, C.OVERSPEND)])
def test_each_non_routine_class_demands_approval(action, cls):
    with pytest.raises(AC.ApprovalRequired) as e:
        AC.require(action)
    assert e.value.classes == [cls.value]
    with pytest.raises(AC.ApprovalRequired):
        AC.require(action, approved=[c.value for c in C if c is not cls and c is not C.ROUTINE])
    assert AC.require(action, approved=[cls.value])


def test_every_class_of_a_mixed_action_must_be_approved():
    action = {"risk": "R2", "sensitive": True}
    assert AC.approval_classes(action) == {C.DESTRUCTIVE, C.SENSITIVE_DATA}
    with pytest.raises(AC.ApprovalRequired):
        AC.require(action, approved=["SENSITIVE_DATA"])


def site(root):
    root.mkdir()
    (root / "index.html").write_text("<p>x</p>")
    return root


def tool_registry(tmp_path, **spec):
    (tmp_path / "tool.py").write_text('''import json,sys
from pathlib import Path
p=json.load(sys.stdin)
if sys.argv[1]=='body':
    Path(p['artifact']).write_text('ready')
else:
    print(json.dumps({'ok':True,'discrepancy':'','facts':{}}))
''', encoding="utf-8")
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"capabilities": {"tool": {"file": "out.txt", "expect": "ready", "actions": {"write": ["{python}", "tool.py", "body"]},
                                                         "verify": ["{python}", "tool.py", "verify"], "repeat_safe": True, **spec}}}))
    return reg


def order(tmp_path, **kw):
    return {"goal": "make a thing", "input": str(site(tmp_path / "in")), "steps": [{"capability": "tool"}], **kw}


def test_routine_work_order_runs_end_to_end_with_zero_prompts(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, order(tmp_path), tool_registry(tmp_path))
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    assert "approvals" not in done and not any("approv" in h["reason"] for h in done["history"] if h.get("reason"))


@pytest.mark.parametrize("spec,budget,cls", [
    ({"risk": "R2"}, {}, "DESTRUCTIVE"), ({"external": True}, {}, "EXTERNAL_DEPLOY"), ({"sensitive": True}, {}, "SENSITIVE_DATA"),
    ({"spend_usd": 2.0}, {"paid_usd": 1.0}, "OVERSPEND")])
def test_non_routine_step_parks_until_approved(tmp_path, spec, budget, cls):
    root = tmp_path / "state"
    j = W.submit(root, order(tmp_path, budget=budget), tool_registry(tmp_path, **spec))
    held = W.run_job(root, j["job_id"])
    assert held["state"] == "BLOCKED" and f"approval required ({cls})" in held["blocker"] and held["steps"][0]["attempts"] == []
    W.approve(root, j["job_id"], cls, "ian", "tested")
    W.retry(root, j["job_id"], "approved")
    assert W.run_job(root, j["job_id"])["state"] == "VERIFIED"


def test_approving_one_class_does_not_cover_another(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, order(tmp_path), tool_registry(tmp_path, risk="R2", sensitive=True))
    W.run_job(root, j["job_id"])
    W.approve(root, j["job_id"], "DESTRUCTIVE", "ian")
    W.retry(root, j["job_id"], "partial")
    held = W.run_job(root, j["job_id"])
    assert held["state"] == "BLOCKED" and "SENSITIVE_DATA" in held["blocker"] and "DESTRUCTIVE" not in held["blocker"]
    with pytest.raises(ValueError):
        W.approve(root, j["job_id"], "ROUTINE", "ian")
