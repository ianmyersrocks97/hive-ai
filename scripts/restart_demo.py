"""B4/B8 integration demonstration on the real c5d store: submit a (related) source job, let the running supervisor start it, kill that supervisor by PID while the project
build (check step) is running, restart it exactly as the unattended launcher does, and record that the SAME job resumed: completed steps kept, no second model call,
the resource ledger continuous. Writes a JSON receipt. Usage: python scripts/restart_demo.py <store> <contract.json> <receipt.json>"""
import json, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hive import resource_leases as RL, source_workflow as SW
from hive.storage import Store

store, contract, out = sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")), Path(sys.argv[3])
LAUNCH = r"C:\hive-work\cmp\build\campaign-5d\ops\run-supervisor.cmd"


def sup_pid():
    s = Store(store); st = s.get("supervisor/instance") or {}; s.close(); return st.get("pid")


def snap(jid):
    j = SW.get_job(store, jid); r = RL.status(store)
    return {"state": j["state"], "steps": {k: {"state": v["state"], "op_key": v["op_key"], "tries": v["tries"]} for k, v in j["steps"].items()}, "usage": j["usage"], "lease_owner_pid": j["lease"].get("pid"),
            "resources": {"settled": r["settled"], "reserved": r["reserved"], "remaining": r["remaining"]}}


rec = {"supervisor_before": sup_pid()}
job = SW.submit(store, contract); jid = job["job_id"]; rec["job_id"] = jid
t0 = time.time()
while time.time() - t0 < 600:                       # the live supervisor claims the job and runs it
    j = SW.get_job(store, jid)
    if j["steps"].get("check#1", {}).get("state") == "STARTED": break
    if j["state"] in SW.TERMINAL or j["state"] in ("BLOCKED", "FAILED", "PREPARATION_REPAIRABLE"): sys.exit(f"job ended before the build started: {j['state']} {j['blocker']}")
    time.sleep(1)
else: sys.exit("check#1 never started")
rec["before_kill"] = snap(jid); pid = sup_pid(); rec["killed_supervisor_pid"] = pid
subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)   # by PID: the supervisor that owns the build, never by image name
time.sleep(3)
rec["after_kill"] = snap(jid)
rec["after_kill"]["note"] = "job still RUNNING under a dead owner; check#1 STARTED with no receipt"
subprocess.run(["powershell", "-NoProfile", "-Command", f"Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='cmd.exe /c {LAUNCH}'; CurrentDirectory='C:\hive-work\cmp'}} | Out-Null"], check=True)
rec["restart"] = "run-supervisor.cmd started detached (what the OS task would do)"
t0 = time.time()
while time.time() - t0 < 900:
    j = SW.get_job(store, jid)
    if j["state"] in SW.TERMINAL or j["state"] in ("BLOCKED", "NEEDS_RECONCILIATION", "PREPARATION_REPAIRABLE"): break
    time.sleep(2)
rec["supervisor_after"] = sup_pid(); rec["after_resume"] = snap(jid)
b, a = rec["before_kill"]["steps"], rec["after_resume"]["steps"]
rec["checks"] = {"completed_steps_kept": all(a[k]["op_key"] == v["op_key"] and a[k]["tries"] == v["tries"] for k, v in b.items() if v["state"] == "DONE"),
                 "no_second_model_call": rec["after_resume"]["usage"]["calls"] == rec["before_kill"]["usage"]["calls"] == 1 and rec["after_resume"]["resources"]["settled"]["calls"] == rec["before_kill"]["resources"]["settled"]["calls"],
                 "check_rerun_after_restart": a["check#1"]["tries"] == b["check#1"]["tries"] + 1, "new_supervisor_pid": rec["supervisor_after"] != rec["supervisor_before"],
                 "tokens_continuous": rec["after_resume"]["resources"]["settled"]["in"] == rec["before_kill"]["resources"]["settled"]["in"]}
out.write_text(json.dumps(rec, indent=1), encoding="utf-8"); print(json.dumps(rec["checks"]), rec["after_resume"]["state"])
