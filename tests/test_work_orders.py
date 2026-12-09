import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from hive import work_orders as W
from hive.storage import Store


@pytest.fixture(autouse=True)
def _fixture_disk_capacity(monkeypatch):
    # These tests exercise tiny fake native effects, not volume admission.
    # Their real scratch is independently admitted by the coordinator runner.
    # Pin the isolated Store's capacity so desktop headroom cannot mask recovery.
    from hive import disk_admission as disk
    monkeypatch.setattr(disk, "free_bytes", lambda path: 8 << 30)
from hive.supervisor import Supervisor


def site(root, suffix="one"):
    root.mkdir()
    (root / "index.html").write_text('<link rel="stylesheet" href="style.css"><img src="missing.png">' + suffix)
    (root / "style.css").write_text('body {background:url("picture.svg")}')
    (root / "picture.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>' + suffix)
    return root


def order(path, **kw):
    return {"goal": "Audit and package a public site", "input": str(path), "steps": [{"capability": "site.audit"}, {"capability": "site.preview"}], **kw}


def process(root, code):
    code = "from hive import disk_admission as disk;disk.free_bytes=lambda path:8<<30;" + code
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    p = subprocess.run([sys.executable, "-c", code, str(root)], capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_recovery_restart_reuse_and_reopened_artifacts(tmp_path):
    root = tmp_path / "state"
    source = site(tmp_path / "first")
    j = W.submit(root, order(source, save_as="preview"))
    first = process(root, f"import sys,json; from hive.work_orders import run_job; print(json.dumps(run_job(sys.argv[1],{j['job_id']!r},max_steps=1)))")
    assert first["state"] == "PAUSED"
    assert [a["action"] for a in first["steps"][0]["attempts"]] == ["page", "styles"]
    accepted = Path(first["steps"][0]["accepted"])
    modified = accepted.stat().st_mtime_ns
    done = process(root, f"import sys,json; from hive.work_orders import run_job; print(json.dumps(run_job(sys.argv[1],{j['job_id']!r})))")
    assert done["state"] == "VERIFIED", done["blocker"]
    assert accepted.stat().st_mtime_ns == modified
    assert len(done["steps"][0]["attempts"]) == 2
    with zipfile.ZipFile(done["steps"][1]["accepted"]) as z:
        assert z.read("style.css") == (source / "style.css").read_bytes()
        assert set(z.namelist()) == {"index.html", "style.css", "picture.svg"}
    second = site(tmp_path / "second", "different")
    again = W.reuse(root, "preview", str(second))
    result = process(root, f"import sys,json; from hive.work_orders import run_job; print(json.dumps(run_job(sys.argv[1],{again['job_id']!r})))")
    assert result["state"] == "VERIFIED", result["blocker"]
    assert [a["action"] for a in result["steps"][0]["attempts"]] == ["styles"]
    assert W.workflows(root)["preview"]["successful_inputs"] == 2
    assert result["usage"]["model_calls"] == 0


def test_blocked_job_does_not_hold_supervisor_queue(tmp_path):
    root = tmp_path / "state"
    bad = site(tmp_path / "bad")
    first = W.submit(root, order(bad))
    (bad / "index.html").write_text("changed after submit")
    good = W.submit(root, order(site(tmp_path / "good")))
    sv = Supervisor(root, disk_floor=0)
    try:
        assert sv.step() == "ran"
        assert W.inspect(root, first["job_id"])["state"] == "BLOCKED"
        assert sv.step() == "ran"
        assert W.inspect(root, good["job_id"])["state"] == "VERIFIED"
    finally:
        sv.close()


def test_tampered_completed_artifact_blocks_resume(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, order(site(tmp_path / "input")))
    first = W.run_job(root, j["job_id"], max_steps=1)
    Path(first["steps"][0]["accepted"]).write_text("tampered")
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "BLOCKED"
    assert "artifact changed" in done["blocker"]
    assert done["cursor"] == 1


def registry(tmp_path):
    script = tmp_path / "tool.py"
    script.write_text('''import json,sys
from pathlib import Path
p=json.load(sys.stdin)
out=Path(p['artifact'])
if sys.argv[1]=='body':
    out.write_text('ready' if p['last_observation'] and p['previous_attempt'] and p['remaining_attempts'] == 1 else 'draft')
else:
    good=out.read_text()=='ready'
    print(json.dumps({'ok':good,'discrepancy':'' if good else 'finish the draft','facts':{'text':out.read_text()}}))
''', encoding="utf-8")
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"capabilities": {"handoff": {"file": "handoff.txt", "expect": "ready", "actions": {"write": ["{python}", "tool.py", "body"]}, "verify": ["{python}", "tool.py", "verify"], "can_revise": True, "repeat_safe": True}}}))
    return reg


def test_registered_tool_same_action_rework_and_pins(tmp_path):
    root = tmp_path / "state"
    src = site(tmp_path / "input")
    reg = registry(tmp_path)
    c = order(src)
    c["steps"] = [{"capability": "handoff"}]
    j = W.submit(root, c, reg)
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    assert len(done["steps"][0]["attempts"]) == 2
    assert Path(done["steps"][0]["accepted"]).read_text() == "ready"
    src2 = site(tmp_path / "input2")
    queued = W.submit(root, {**c, "input": str(src2)}, reg)
    (tmp_path / "tool.py").write_text("raise Exception('must not run')")
    bad = W.run_job(root, queued["job_id"])
    assert bad["state"] == "BLOCKED"
    assert "registered tool changed" in bad["blocker"]


def test_stop_and_live_lease_prevent_execution(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, order(site(tmp_path / "input")))
    (root / "STOP").touch()
    assert W.run_job(root, j["job_id"])["state"] == "QUEUED"
    (root / "STOP").unlink()
    from hive.storage import _start_token
    s = Store(root)
    r = s.get(W.JOB + j["job_id"])
    r.update(state="RUNNING", lease={"owner": "other", "pid": os.getpid(), "token": _start_token(os.getpid()), "at": 0})
    s.set(W.JOB + j["job_id"], r)
    s.close()
    assert W.next_runnable(root) is None
    assert W.run_job(root, j["job_id"])["steps"] == []


def test_over_budget_observer_cannot_accept(tmp_path, monkeypatch):
    root = tmp_path / "state"
    j = W.submit(root, order(site(tmp_path / "input"), wall_s=1))
    import time
    original = W._invoke
    def delayed(s, name, packet, reg, spec, verify=False):
        result = original(s, name, packet, reg, spec, verify)
        if verify:
            time.sleep(1.05)
        return result
    monkeypatch.setattr(W, "_invoke", delayed)
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "BLOCKED"
    assert "wall budget" in done["blocker"]
    assert done["cursor"] == 0


def test_registry_executable_is_resolved_and_pinned(tmp_path):
    reg = W._registry(registry(tmp_path))
    exe = reg["capabilities"]["handoff"]["actions"]["write"][0]
    assert Path(exe).is_absolute()
    assert exe in reg["pins"]


def test_interrupted_adapter_preserves_unknown_usage_and_evidence(tmp_path):
    root = tmp_path / "state"
    reg = registry(tmp_path)
    spec = json.loads(reg.read_text())
    spec["capabilities"]["handoff"]["timeout_s"] = 1
    reg.write_text(json.dumps(spec))
    (tmp_path / "tool.py").write_text("import time; time.sleep(10)")
    c = order(site(tmp_path / "input"))
    c["steps"] = [{"capability": "handoff"}]
    j = W.submit(root, c, reg)
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "BLOCKED"
    assert done["usage"]["model_calls"] is None
    attempt = done["steps"][0]["attempts"][0]
    assert attempt["state"] == "INTERRUPTED" and attempt["observation_ref"]
    assert done["usage"]["active_s"] == attempt["reserved_s"]
    row = json.loads((root / "workorder-usage.jsonl").read_text().splitlines()[-1])
    assert row["interrupted"] and row["cost_usd"] is None
    assert W.metrics(root)["processed_tokens"] is None


def test_repeated_sequence_is_automatically_named(tmp_path):
    root = tmp_path / "state"
    for name in ("first", "second"):
        j = W.submit(root, order(site(tmp_path / name, name)))
        assert W.run_job(root, j["job_id"])["state"] == "VERIFIED"
    name, flow = next(iter(W.workflows(root).items()))
    assert name.startswith("workflow-")
    assert flow["provenance"] == "repeated-verified-sequence"
    j = W.reuse(root, name, str(site(tmp_path / "third", "third")))
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED"
    assert [a["action"] for a in done["steps"][0]["attempts"]] == ["styles"]


def test_pause_during_body_finishes_current_step(tmp_path, monkeypatch):
    root = tmp_path / "state"
    j = W.submit(root, order(site(tmp_path / "input")))
    original = W._invoke
    def pause(s, name, packet, reg, spec, verify=False):
        result = original(s, name, packet, reg, spec, verify)
        if not verify and packet["action"] == "styles":
            s.set("supervisor/control", {"pause": True})
        return result
    monkeypatch.setattr(W, "_invoke", pause)
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "PAUSED"
    assert done["cursor"] == 1
    assert done["steps"][0]["attempts"][-1]["state"] == "ACCEPTED"


@pytest.mark.parametrize("exit_code", [0, 1])
def test_explicit_adapter_unknown_outcome_interrupts_without_retry(tmp_path, exit_code):
    root = tmp_path / "state"
    reg = registry(tmp_path)
    # Exercise the actual subprocess/JSON transport and the persisted job state.
    (tmp_path / "tool.py").write_text("import json,sys\nfrom pathlib import Path\np=json.load(sys.stdin)\nPath(p['artifact']).write_text('partial native candidate')\nprint(json.dumps({'ok':False,'discrepancy':'native timeout; inspect retained candidate','facts':{'outcome_unknown':True}}))\nsys.exit(" + str(exit_code) + ")\n", encoding="utf-8")
    c = order(site(tmp_path / "input"))
    c["steps"] = [{"capability": "handoff", "attempts": 3}]
    j = W.submit(root, c, reg)
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "BLOCKED" and "outcome unknown" in done["blocker"]
    attempts = done["steps"][0]["attempts"]
    assert len(attempts) == 1 and attempts[0]["state"] == "INTERRUPTED"
    assert attempts[0]["observation"]["facts"]["uncertain"] is True
    assert Path(attempts[0]["artifact"]).read_text() == "partial native candidate"
    assert len(W.run_job(root, j["job_id"])["steps"][0]["attempts"]) == 1


def test_non_json_adapter_failure_preserves_stderr_diagnostic(tmp_path):
    out = tmp_path / "action"
    out.mkdir()
    with pytest.raises(RuntimeError, match="adapter exit 3: retained diagnostic"):
        W._command([sys.executable, "-c", "import sys; print('ordinary non-JSON failure'); print('retained diagnostic',file=sys.stderr); sys.exit(3)"],
                   {"artifact": str(out / "receipt.json")}, {"cwd": str(tmp_path)}, 5, lambda: False)
