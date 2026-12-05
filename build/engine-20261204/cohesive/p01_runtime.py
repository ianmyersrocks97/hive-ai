"""P01 local activation receipts through existing operator controls; no force kill/reset."""
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import zipfile

from hive.storage import _alive, _start_token

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = Path("C:/hive-work/demo/c5d")
ENV = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
ENV.pop("HIVE_RESOURCE_FIXTURE", None)
BASE = [sys.executable, "-m", "hive", "--store", str(STORE)]


def save(name, obj):
    (OUT / (name + ".json")).write_text(json.dumps(obj, indent=2), encoding="utf-8")


def read(key, default=None):
    con = sqlite3.connect("file:" + (STORE / "hive.sqlite3").as_posix() + "?mode=ro", uri=True)
    try:
        row = con.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default
    finally: con.close()


def call(name, argv):
    began = time.time()
    p = subprocess.run(argv, cwd=ROOT, env=ENV, capture_output=True, text=True, encoding="utf-8", timeout=35)
    save(name, {"argv": argv, "started": began, "duration_s": time.time()-began,
                "exit_code": p.returncode, "stdout": p.stdout, "stderr": p.stderr})
    if p.returncode: raise RuntimeError(name + ": " + p.stderr[:1000] + p.stdout[:1000])
    return p.stdout


def task(name, action):
    return call(name, ["powershell.exe", "-NoProfile", "-Command", action + "-ScheduledTask -TaskName 'HIVE-supervisor-c5d' | Select-Object TaskName,State | ConvertTo-Json"])


def alive(owner):
    return bool(owner and _alive(owner["pid"]) and _start_token(owner["pid"]) == owner.get("token"))


def stop():
    owner = read("supervisor/instance")
    if not alive(owner): raise RuntimeError("No matching live canonical owner to stop")
    for prefix, index, held in [("workorder/job/", "workorder/jobs", {"VERIFIED", "BLOCKED"}),
                                ("source/job/", "source/jobs", {"DELIVERED", "FAILED", "BLOCKED", "AWAITING_CHECK", "NEEDS_RECONCILIATION"})]:
        active = [j for j in (read(prefix+x) for x in read(index, [])) if j["state"] not in held]
        if active: raise RuntimeError("Wait for existing task work before activation: " + str([j["job_id"] for j in active]))
    leases = [read("resources/lease/"+rid) for rid in read("resources/index", [])]
    if any(x["state"] != "SETTLED" for x in leases): raise RuntimeError("Existing unsettled resource owner; wait/reconcile first")
    control = read("supervisor/control", {})
    if control.get("pause") or control.get("stop"): raise RuntimeError("Pre-existing operator control is held; do not override it")
    save("p01-restart-before", {"at": datetime.now(timezone.utc).isoformat(), "owner": owner, "control": control})
    task("p01-task-disabled", "Disable")
    call("p01-pause", BASE + ["supervisor", "pause"])
    call("p01-stop", BASE + ["supervisor", "stop"])
    print(json.dumps({"stop_requested": owner, "action": "read back old owner exit before start"}))


def start():
    prior = json.loads((OUT / "p01-restart-before.json").read_bytes())["owner"]
    if alive(prior): raise RuntimeError("Old owner still alive: cooperative stop has not completed")
    current = read("supervisor/instance")
    if alive(current): raise RuntimeError("Another live owner appeared; inspect before starting")
    save("p01-old-owner-exited", {"prior": prior, "observed_at": datetime.now(timezone.utc).isoformat(),
                                  "alive": _alive(prior["pid"]), "actual_token": _start_token(prior["pid"])})
    call("p01-resume", BASE + ["supervisor", "resume"])
    task("p01-task-enabled", "Enable")
    task("p01-task-started", "Start")
    print(json.dumps({"requested": "existing scheduled supervisor started"}))


def smoke():
    owner = read("supervisor/instance")
    prior = json.loads((OUT / "p01-restart-before.json").read_bytes())["owner"]
    if not alive(owner) or owner.get("token") == prior.get("token"):
        raise RuntimeError("Fresh matching supervisor not yet observed")
    source = OUT / "smoke-input"
    source.mkdir(exist_ok=True)
    (source / "index.html").write_text('<!doctype html><title>MOM staging receipt</title><link rel="stylesheet" href="main.css"><p>HIVE local storage smoke</p>', encoding="utf-8")
    (source / "main.css").write_text('body { color: #43286d; background: #fff; }', encoding="utf-8")
    order = {"goal": "P01 controlled local smoke: preserve and package this exposed staging page", "input": str(source),
             "steps": [{"capability": "site.audit", "action": "styles"}, {"capability": "site.preview"}], "wall_s": 120}
    contract = OUT / "p01-smoke.order.json"
    save("p01-smoke.order", order)
    previous_submit = OUT / "p01-smoke-submit.json"
    submitted = (json.loads(json.loads(previous_submit.read_bytes())["stdout"]) if previous_submit.exists()
                 else json.loads(call("p01-smoke-submit", BASE + ["work", "submit", "--contract", str(contract)])))
    jid, deadline = submitted["job_id"], time.monotonic() + 90
    while time.monotonic() < deadline:
        result = read("workorder/job/" + jid)
        disk = read("resources/disk/" + result.get("disk_lease", ""))
        if result["state"] == "BLOCKED": raise RuntimeError("smoke blocked: " + str(result.get("blocker")))
        if result["state"] == "VERIFIED" and disk and disk["state"] == "RELEASED": break
        time.sleep(.25)
    else: raise TimeoutError("smoke still pending; inspect same job, never resubmit")
    call("p01-smoke-inspect", BASE + ["work", "inspect", jid])
    call("p01-smoke-resources", BASE + ["work", "resources"])
    assert disk["rid"].startswith("dk-") and not disk["fixture"]
    assert disk["pid"] == owner["pid"] and disk["token"] == owner["token"]
    output = Path(result["steps"][-1]["accepted"])
    members = []
    with zipfile.ZipFile(output) as archive:
        assert sorted(archive.namelist()) == sorted(p.name for p in source.iterdir())
        for name in archive.namelist():
            data = archive.read(name)
            assert data == (source / name).read_bytes()
            members.append({"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    receipt = {"at": datetime.now(timezone.utc).isoformat(), "job_id": jid, "state": result["state"], "owner": owner,
               "output": str(output), "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(), "members": members,
               "disk_reservation": disk, "model_calls": result["usage"]["model_calls"],
               "scope": "ordinary canonical CLI/supervisor on two-file controlled smoke input, zero inference, not the reserved fresh evaluation or bound Blender task"}
    save("p01-live-smoke", receipt)
    print(json.dumps({"job": jid, "state": result["state"], "disk": disk["state"], "members_equal": len(members), "model_calls": receipt["model_calls"]}))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("action", choices=("stop", "start", "smoke"))
    {"stop": stop, "start": start, "smoke": smoke}[p.parse_args().action]()
