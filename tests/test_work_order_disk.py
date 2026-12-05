"""The ordinary work-order path must admit disk before choosing or running work."""
import pytest
from hive import disk_admission as DA, work_orders as W
from hive.storage import Store


def order(tmp_path, **extra):
    site = tmp_path / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text("<p>MOM staging</p>", encoding="utf-8")
    return {"goal": "Deliver a byte-faithful local preview", "input": str(site),
            "steps": [{"capability": "site.preview"}], **extra}


def test_low_disk_parks_before_model_or_tool_and_wakes(tmp_path, monkeypatch):
    s = Store(tmp_path / "state")
    try:
        j = W.submit(s, order(tmp_path))
        free = [0]
        monkeypatch.setattr(DA, "free_bytes", lambda path: free[0])
        choose = W.C.choose
        choices = []
        monkeypatch.setattr(W.C, "choose", lambda *a, **kw: (choices.append(True), choose(*a, **kw))[1])
        refused = W.run_job(s, j["job_id"])
        assert refused["state"] == "BLOCKED" and "disk admission" in refused["blocker"]
        assert not choices and not (s.root / "output" / "workorders" / j["job_id"]).exists()
        assert W.next_runnable(s) is None
        free[0] = refused["disk_wake"]["need_free_bytes"] + 1
        assert W.next_runnable(s) == j["job_id"]
        done = W.run_job(s, j["job_id"])
        assert done["state"] == "VERIFIED", done["blocker"]
        assert choices
        assert s.get(DA.REC + done["disk_lease"])["state"] == "RELEASED"
    finally:
        s.close()


def test_other_operation_reservation_blocks_then_releases(tmp_path, monkeypatch):
    s = Store(tmp_path / "state")
    try:
        monkeypatch.setattr(DA, "default_reserve", lambda: 0)
        monkeypatch.setattr(DA, "free_bytes", lambda path: 50 << 20)
        other = DA.reserve(s, "other-output", [{"path": str(tmp_path / "other"), "bytes": 40 << 20}])
        j = W.submit(s, order(tmp_path))
        refused = W.run_job(s, j["job_id"])
        assert refused["state"] == "BLOCKED" and "other-output" in refused["blocker"]
        DA.release(s, other["rid"])
        assert W.next_runnable(s) == j["job_id"]  # no free-space increase or manual retry
        assert W.run_job(s, j["job_id"])["state"] == "VERIFIED"
    finally:
        s.close()


def test_interrupted_body_preserves_uncertain_disk(tmp_path, monkeypatch):
    s = Store(tmp_path / "state")
    try:
        j = W.submit(s, order(tmp_path))
        def interrupted(*args, **kwargs):
            raise W.AdapterInterrupted("native outcome is uncertain")
        monkeypatch.setattr(W, "_invoke", interrupted)
        result = W.run_job(s, j["job_id"])
        assert result["state"] == "BLOCKED"
        assert s.get(DA.REC + result["disk_lease"])["state"] == "UNCERTAIN"
        W.retry(s, j["job_id"], "inspect; do not erase uncertainty")
        again = W.run_job(s, j["job_id"])
        assert again["state"] == "BLOCKED" and "uncertain disk reservation" in again["blocker"]
    finally:
        s.close()


def test_declaration_cannot_lower_required_estimate(tmp_path):
    s = Store(tmp_path / "state")
    try:
        c = order(tmp_path, disk_bytes=0)
        j = W.submit(s, c)
        assert W._disk_demand(s, j, c, {"capabilities": {}})[0]["bytes"] > 0
        with pytest.raises(ValueError, match="disk_bytes"):
            W.submit(s, {**c, "disk_bytes": -1})
    finally:
        s.close()
