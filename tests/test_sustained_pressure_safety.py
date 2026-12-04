import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import hive_sustained_pressure as pressure  # noqa: E402
import hive_campaign_report as campaign_report  # noqa: E402
from hive.storage import _start_token  # noqa: E402


def test_status_liveness_preserves_owned_windows_child(monkeypatch):
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             creationflags=creationflags)
    try:
        token = _start_token(child.pid)
        assert token
        if os.name == "nt":
            # The status helper must use storage's read-only Windows process
            # query, never os.kill(pid, 0) (CTRL_C_EVENT on Windows).
            monkeypatch.setattr(pressure.os, "kill", lambda *_args: (_ for _ in ()).throw(AssertionError("os.kill called")))
        alive, stale = pressure.lease_liveness(child.pid, token, time.time(), 1800)
        assert alive is True
        assert stale is False
        assert child.poll() is None
    finally:
        child.terminate()
        child.wait(timeout=10)


def test_liveness_marks_reaped_owned_child_missing():
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             creationflags=creationflags)
    pid = child.pid
    token = _start_token(pid)
    assert token
    child.terminate()
    child.wait(timeout=10)

    alive, stale = pressure.lease_liveness(pid, token, time.time(), 1800)
    assert alive is False
    assert stale is True


def test_campaign_outcomes_keep_delivery_distinct_from_verification():
    counts = campaign_report.job_outcome_counts([
        {"job_id": "a", "state": "VERIFIED"},
        {"job_id": "b", "state": "DELIVERED"},
        {"job_id": "c", "state": "BLOCKED"},
    ])
    assert counts["verified"] == 1
    assert counts["delivered"] == 1
    assert counts["terminal_success"] == 2
    assert counts["blocked"] == 1


def test_background_maintenance_is_separate_and_uses_only_recorded_cost(tmp_path):
    root = tmp_path / "evidence"
    root.mkdir()
    (root / "supervisor-stop-wait.json").write_text(
        '{"active_maintenance":{"started_at":100,"finished_at":187.5,"result":{"acquisition":'
        '{"state":"MODEL_UNAVAILABLE","capability":"site.change-impact","cost":'
        '{"calls":0,"container_runs":1,"wall_s":87.5}}}}}', encoding="utf-8")
    (root / "idle-yield.json").write_text(
        '{"elapsed_s":0.078,"idle_api_result":{"maintenance":{"state":"YIELDED",'
        '"started_at":"2026-12-04T22:31:06.263Z","finished_at":"2026-12-04T22:31:06.311Z"}},'
        '"incoming_job":{"job_id":"wo-incoming","state":"QUEUED"},'
        '"job_after_cycle":{"state":"QUEUED"}}', encoding="utf-8")

    events = campaign_report._background_maintenance_events([root])
    assert len(events) == 2
    acquisition = next(event for event in events if event["kind"] == "maintenance_acquisition")
    assert acquisition["state"] == "MODEL_UNAVAILABLE"
    assert acquisition["model_calls"] == 0
    assert acquisition["wall_s"] == 87.5
    assert acquisition["cost_usd"] is None
    yielded = next(event for event in events if event["kind"] == "maintenance_yield")
    assert yielded["state"] == "YIELDED"
    assert yielded["incoming_job_state_after_cycle"] == "QUEUED"
    assert yielded["model_calls"] is None
    assert yielded["cost_usd"] is None
