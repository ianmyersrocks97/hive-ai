"""P1-4: per-task budget (wall clock, retries, tokens, paid USD, disk) parks a task with a written diagnosis."""
import json
from pathlib import Path

import pytest

from hive import disk_admission as disk
from hive import task_budget as TB
from hive import work_orders as W
from hive.usage_ledger import UsageLedger


@pytest.fixture(autouse=True)
def _disk_capacity(monkeypatch):
    monkeypatch.setattr(disk, "free_bytes", lambda path: 8 << 30)


def site(root):
    root.mkdir()
    (root / "index.html").write_text("<p>x</p>")
    return root


def impossible_registry(tmp_path):
    """A tool whose check can never pass."""
    (tmp_path / "tool.py").write_text('''import json,sys
from pathlib import Path
p=json.load(sys.stdin)
if sys.argv[1]=='body':
    Path(p['artifact']).write_text('draft')
else:
    print(json.dumps({'ok':False,'discrepancy':'check can never pass','facts':{}}))
''', encoding="utf-8")
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"capabilities": {"never": {"file": "out.txt", "expect": "ready", "actions": {"write": ["{python}", "tool.py", "body"]},
                                                           "verify": ["{python}", "tool.py", "verify"], "can_revise": True, "repeat_safe": True}}}))
    return reg


def never_order(tmp_path, **kw):
    return {"goal": "do the impossible", "input": str(site(tmp_path / "in")), "steps": [{"capability": "never"}], **kw}


def diagnosis(root, jid):
    return json.loads((Path(root) / "output" / "workorders" / jid / "diagnosis.json").read_text(encoding="utf-8"))


def parked(done, limit):
    assert done["state"] == "BLOCKED"
    assert f"budget breach [{limit}]" in done["blocker"] and "diagnosis:" in done["blocker"]


def test_defaults_come_from_budgets_yaml():
    d = TB.load_defaults()
    assert (d.retries, d.paid_usd, d.disk_bytes, d.tokens) == (2, None, None, None)
    assert TB.attempt_limit(d, {}) == 3 and TB.attempt_limit(d, {"attempts": 5}) == 5   # explicit step attempts win over the default
    assert TB.attempt_limit(TB.from_order({"wall_s": 5, "budget": {"retries": 1}}, d), {"attempts": 5}) == 2   # an order's own retries caps
    for bad in ({"budget": {"retries": -1}}, {"budget": {"nope": 1}}, {"budget": {"paid_usd": "5"}}):
        with pytest.raises(ValueError):
            TB.from_order(bad, d)


def test_impossible_task_retries_exactly_then_parks_with_diagnosis(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, never_order(tmp_path), impossible_registry(tmp_path))
    done = W.run_job(root, j["job_id"])
    parked(done, "retries")
    assert len(done["steps"][0]["attempts"]) == 3   # first try + retries(2)
    d = diagnosis(root, j["job_id"])
    assert d["limit"] == "retries" and d["measured"] == 3 and d["allowed"] == 3
    assert [a["failure_class"] for a in d["attempts"]] == ["check_rejected"] * 3
    assert "check can never pass" in d["text"] and "DEC-16" in d["suggested_next_step"]
    # no infinite loop: a manual retry re-parks without a new attempt
    W.retry(root, j["job_id"], "try again")
    again = W.run_job(root, j["job_id"])
    parked(again, "retries")
    assert len(again["steps"][0]["attempts"]) == 3


def test_order_retries_budget_sets_the_cap(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, never_order(tmp_path, budget={"retries": 0}), impossible_registry(tmp_path))
    done = W.run_job(root, j["job_id"])
    parked(done, "retries")
    assert len(done["steps"][0]["attempts"]) == 1


def test_wall_clock_breach_parks(tmp_path, monkeypatch):
    import time
    root = tmp_path / "state"
    j = W.submit(root, {"goal": "audit", "input": str(site(tmp_path / "in")), "steps": [{"capability": "site.audit"}], "wall_s": 1})
    original = W._invoke
    def delayed(s, name, packet, reg, spec, verify=False):
        result = original(s, name, packet, reg, spec, verify)
        if verify:
            time.sleep(1.05)
        return result
    monkeypatch.setattr(W, "_invoke", delayed)
    done = W.run_job(root, j["job_id"])
    parked(done, "wall_clock_s")
    assert "wall budget" in done["blocker"]
    d = diagnosis(root, j["job_id"])
    assert d["allowed"] == 1 and d["measured"] >= 1


def _usage(root, jid, **row):
    UsageLedger(Path(root) / "workorder-usage.jsonl", {}).append({"task_id": jid, "fresh_input_tokens": 0, "cached_read_tokens": 0, "cache_write_tokens": 0,
                                                                  "output_tokens": 0, "cost_usd": 0.0, **row})


@pytest.mark.parametrize("limit,budget,row", [
    ("tokens", {"tokens": 100}, {"fresh_input_tokens": 80, "output_tokens": 80}),
    ("paid_usd", {"paid_usd": 1.0}, {"cost_usd": 2.5}),
])
def test_token_and_paid_limits_park(tmp_path, limit, budget, row):
    root = tmp_path / "state"
    j = W.submit(root, {"goal": "audit", "input": str(site(tmp_path / "in")), "steps": [{"capability": "site.audit"}], "budget": budget})
    _usage(root, j["job_id"], **row)
    parked(W.run_job(root, j["job_id"]), limit)
    d = diagnosis(root, j["job_id"])
    assert d["limit"] == limit and d["measured"] > d["allowed"]


def test_unlimited_paid_is_metered_but_never_parks(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, {"goal": "audit", "input": str(site(tmp_path / "in")), "steps": [{"capability": "site.audit"}]})
    _usage(root, j["job_id"], cost_usd=99.0)
    assert W.run_job(root, j["job_id"])["state"] == "VERIFIED"


def test_disk_limit_parks(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, {"goal": "audit", "input": str(site(tmp_path / "in")), "steps": [{"capability": "site.audit"}, {"capability": "site.preview"}],
                        "budget": {"disk_bytes": 10}})
    done = W.run_job(root, j["job_id"])
    parked(done, "disk_bytes")
    assert done["cursor"] == 1 and diagnosis(root, j["job_id"])["allowed"] == 10


def test_check_covers_all_boundary_limits():
    b = TB.TaskBudget(wall_clock_s=10, tokens=5, paid_usd=1.0, disk_bytes=100)
    ok = {"wall_clock_s": 1, "tokens": 5, "paid_usd": 1.0, "disk_bytes": 100}
    assert TB.check(b, ok) is None
    for k, v in (("wall_clock_s", 10), ("tokens", 6), ("paid_usd", 1.01), ("disk_bytes", 101)):
        assert TB.check(b, dict(ok, **{k: v}))["limit"] == k
    assert TB.check(TB.TaskBudget(wall_clock_s=None, retries=None), {"wall_clock_s": 1e9, "tokens": 9, "paid_usd": 9, "disk_bytes": 9}) is None


def test_parked_work_order_writes_one_ledger_row(tmp_path):
    from hive import run_ledger as RL
    root = tmp_path / "state"
    j = W.submit(root, never_order(tmp_path), impossible_registry(tmp_path))
    W.run_job(root, j["job_id"])
    W.retry(root, j["job_id"], "again")
    W.run_job(root, j["job_id"])            # re-parks; still exactly one row
    from hive.storage import Store
    s = Store(root)
    try:
        rows = [r for r in RL.rows(s) if r["task_id"] == j["job_id"]]
    finally:
        s.close()
    assert len(rows) == 1 and rows[0]["outcome"] == "BLOCKED" and rows[0]["retries"] == 2
