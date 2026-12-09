"""Gate P1 driver (Build Path plan section 5): five trivial queued tasks, supervisor killed during task 3, machine rebooted during task 4.
All five must finish with correct verdicts; the only human actions are the kill and the reboot (both logged through hive.run_ledger).

  prepare --store DIR [--dry-run]       fresh store, five work orders, gate launcher; prints the one elevated registration command
  kill-at N --store DIR --ack-kill-supervisor   wait for task N RUNNING, kill ONLY the supervisor pid that leases it (pid + start token checked)
  pre-reboot --store DIR                wait for task 4 RUNNING, write the receipt (LastBootUpTime, leases, queue); prints the reboot command, never runs it
  post-reboot --store DIR               verify boot changed, supervisor came back by itself, five correct verdicts, only two human touches

The driver never runs shutdown/restart and never kills by image name. --dry-run makes task 4 a short task (no reboot hold) to rehearse without rebooting.
Tasks are operator-registry work orders (python adapters, run by the persistent Body), so a stock supervisor runs them with no model, no Docker and no GPU.
Every process that reserves disk must run with HIVE_RESOURCE_FIXTURE=1 (the generated launcher sets it): otherwise reservations land in the live c5d accounting store."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

TASKS, KILL_TASK, REBOOT_TASK = 5, 3, 4
GATE = "gate_p1"
GATE_KILL, GATE_REBOOT = "gate-p1: kill supervisor", "gate-p1: reboot machine"
TERMINAL = ("VERIFIED", "BLOCKED")
HOLD_S = 270  # task 4 holds at most this long (adapter timeout_s is 300); no reboot seen = it just finishes and the gate then fails the boot-time check


def answer(n):
    return hashlib.sha256(f"gate-p1:{n}".encode()).hexdigest()[:16]


def boot_time(run=subprocess.run):
    """Win32_OperatingSystem.LastBootUpTime as an ISO string (the same query the receipt uses before and after the reboot)."""
    r = run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString('o')"], capture_output=True, text=True, timeout=120)
    if r.returncode or not r.stdout.strip():
        raise RuntimeError("cannot read LastBootUpTime: " + (r.stderr or "")[:200])
    return r.stdout.strip()


# ---------------------------------------------------------------- adapters (run as child processes by the supervisor; stdlib only)
def adapter(mode):
    packet = json.load(sys.stdin)
    args, artifact = packet["args"], Path(packet["artifact"])
    if mode == "verify":   # verdict recomputed here; it never trusts the run adapter's claim
        try:
            got = json.loads(artifact.read_text(encoding="utf-8"))
            ok = got == {"task": args["n"], "answer": answer(args["n"])}
        except (OSError, ValueError):
            ok, got = False, None
        print(json.dumps({"ok": ok, "discrepancy": "" if ok else f"task {args['n']}: artifact {got!r} is not the expected answer", "facts": {"task": args["n"]}}))
        return
    artifact.write_text(json.dumps({"task": args["n"], "answer": answer(args["n"])}), encoding="utf-8")
    print(json.dumps({"ok": True}), flush=True)   # result is complete and on disk BEFORE the hold, so the Body's readback can prove it if the machine dies mid-hold
    if args.get("hold"):   # task 4: stay RUNNING until the machine has really rebooted since the pre-reboot receipt was written
        receipt, end = Path(args["hold"]), time.monotonic() + HOLD_S
        while time.monotonic() < end:
            try:
                if json.loads(receipt.read_text(encoding="utf-8"))["boot"] != boot_time():
                    return
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(3)
    else:
        time.sleep(args["sleep_s"])


# ---------------------------------------------------------------- the driver
class Gate:
    def __init__(self, store, run=subprocess.run, boot=boot_time, sleep=time.sleep, clock=time.monotonic):
        self.root, self.run, self.boot, self.sleep, self.clock = Path(store).resolve(), run, boot, sleep, clock
        self.dir = self.root / GATE

    # -- store reads
    def _s(self):
        from hive.storage import Store
        return Store(self.root)

    def plan(self):
        return json.loads((self.dir / "plan.json").read_text(encoding="utf-8"))

    def job(self, n):
        from hive import work_orders as W
        return W.inspect(self.root, self.plan()["tasks"][n - 1]["job_id"])

    def states(self):
        return {n: self.job(n)["state"] for n in range(1, TASKS + 1)}

    def instance(self):
        s = self._s()
        try:
            return s.get("supervisor/instance") or {}
        finally:
            s.close()

    def running(self, n):
        """Task n is really executing: job RUNNING, current step has a RUNNING attempt, lease holder alive."""
        from hive.storage import _lease_alive
        j = self.job(n)
        lease = j.get("lease") or {}
        steps = j.get("steps") or []
        live = steps and steps[-1]["attempts"] and steps[-1]["attempts"][-1]["state"] == "RUNNING"
        return j["state"] == "RUNNING" and bool(live) and bool(lease) and _lease_alive(lease.get("pid"), lease.get("token"), lease.get("at"), time.time(), 1800)

    def wait(self, pred, what, timeout_s, poll_s=0.5):
        end = self.clock() + timeout_s
        while not pred():
            if self.clock() > end:
                raise TimeoutError(f"timed out after {timeout_s}s waiting for {what}")
            self.sleep(poll_s)

    # -- prepare
    def prepare(self, input_dir=None, dry_run=False):
        from hive import supervisor as S, work_orders as W
        if (self.root / "hive.sqlite3").exists():
            raise SystemExit(f"{self.root} already holds a store: gate P1 needs a fresh one")
        inp = Path(input_dir).resolve() if input_dir else self.root.parent / (self.root.name + "-input")
        inp.mkdir(parents=True, exist_ok=True)
        (inp / "input.txt").write_text("gate P1 trivial input\n", encoding="utf-8")
        self.dir.mkdir(parents=True, exist_ok=True)
        s = self._s()
        S.control_flags(s, maintenance_hold=True)   # an idle gate supervisor must never start a maintenance cycle
        s.close()
        script = str(Path(__file__).resolve())
        reg = self.dir / "registry.json"
        reg.write_text(json.dumps({"capabilities": {"gate-p1-task": {
            "file": "result.json", "expect": "result.json holds the task number and its sha256-derived answer",
            "actions": {"run": ["{python}", script, "--adapter", "run"]}, "verify": ["{python}", script, "--adapter", "verify"],
            "timeout_s": 300}}}, indent=1), encoding="utf-8")
        hold = str(self.dir / "pre_reboot.json")
        tasks, rid = [], f"{int(time.time())}"
        for n in range(1, TASKS + 1):
            args = {"n": n, "sleep_s": 25 if n == KILL_TASK and not dry_run else 10 if n == KILL_TASK else 1 if dry_run else 3}
            if n == REBOOT_TASK and not dry_run:
                args = {"n": n, "sleep_s": 1, "hold": hold}
            job = W.submit(self.root, {"goal": f"gate-p1 task {n} of {TASKS} run {rid}", "input": str(inp), "wall_s": 1800,
                                       "steps": [{"capability": "gate-p1-task", "attempts": 5, "args": args}]}, reg)
            tasks.append({"n": n, "job_id": job["job_id"], "expected": "VERIFIED", "answer": answer(n)})
        launcher = self.dir / "run-supervisor-gate.cmd"
        launcher.write_bytes(("@echo off\r\ncd /d " + str(REPO) + "\r\nset PYTHONPATH=" + str(REPO / "src") + "\r\nset PYTHONDONTWRITEBYTECODE=1\r\nset HIVE_RESOURCE_FIXTURE=1\r\n"
                              f"echo START %DATE% %TIME% >> \"{self.dir / 'supervisor.log'}\"\r\n"
                              f"python -B -m hive --store {self.root} supervisor run >> \"{self.dir / 'supervisor.log'}\" 2>&1\r\n"
                              f"echo EXIT %ERRORLEVEL% %DATE% %TIME% >> \"{self.dir / 'supervisor.log'}\"\r\n").encode())
        (self.dir / "plan.json").write_text(json.dumps({"run_id": rid, "store": str(self.root), "dry_run": dry_run, "tasks": tasks, "launcher": str(launcher)}, indent=1), encoding="utf-8")
        return {"tasks": tasks, "launcher": str(launcher), "register": (
            f'powershell -NoProfile -ExecutionPolicy Bypass -File "{REPO / "scripts" / "Register-HiveSupervisor.ps1"}" -Register -AtStartup '
            f'-TaskName HIVE-supervisor-gate-p1 -Launcher "{launcher}" -Store "{self.root}"   (run from an ELEVATED prompt)')}

    # -- kill
    def kill_at(self, n, ack=False, timeout_s=600):
        from hive import run_ledger as RL
        from hive.storage import _alive, _start_token
        if not ack:
            raise SystemExit("refusing: pass --ack-kill-supervisor (kills exactly the supervisor pid that leases the task, by pid)")
        self.wait(lambda: self.running(n), f"task {n} RUNNING", timeout_s)
        j = self.job(n)
        lease, inst = j["lease"], self.instance()
        pid, token = lease["pid"], lease.get("token")
        if not token or _start_token(pid) != token or inst.get("pid") != pid or inst.get("token") != token:
            raise RuntimeError(f"pid {pid} is not the supervisor that leases task {n} (start token / instance mismatch): kill refused")
        r = self.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, text=True)   # by pid only, no /T: the Body runner is a separate guarded process and must survive the Mind
        if r.returncode:
            raise RuntimeError("taskkill failed: " + (r.stdout or r.stderr or "")[:200])
        self.wait(lambda: not _alive(pid), f"supervisor pid {pid} to exit", 30)
        RL.record_intervention(self.root, GATE_KILL, f"Gate P1: supervisor pid {pid} killed during task {n}", task_id=j["job_id"])
        rec = {"task": n, "job_id": j["job_id"], "killed_pid": pid, "token": token, "lease_generation": lease.get("generation")}
        (self.dir / "kill.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
        return rec

    # -- reboot
    def pre_reboot(self, timeout_s=900):
        self.wait(lambda: self.running(REBOOT_TASK), f"task {REBOOT_TASK} RUNNING", timeout_s)
        inst = self.instance()
        rec = {"boot": self.boot(), "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "task": REBOOT_TASK,
               "supervisor": {"pid": inst.get("pid"), "token": inst.get("token")},
               "leases": {n: {"state": j["state"], "generation": (j.get("lease") or {}).get("generation"), "generation_counter": j.get("generation")}
                          for n in range(1, TASKS + 1) for j in [self.job(n)]}}
        (self.dir / "pre_reboot.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
        rec["command"] = 'shutdown /r /t 10 /c "HIVE Gate P1 reboot"'
        return rec   # printed for the founder; never executed here

    def post_reboot(self, wait_s=900):
        from hive import run_ledger as RL
        plan, dry = self.plan(), self.plan()["dry_run"]
        pre = json.loads((self.dir / "pre_reboot.json").read_text(encoding="utf-8")) if not dry else None
        boot_now = None if dry else self.boot()
        done = lambda: all(s in TERMINAL for s in self.states().values())  # noqa: E731
        try:
            self.wait(done, "all five tasks to finish", wait_s, poll_s=2)
        except TimeoutError:
            pass
        what = lambda: [e["what"] for e in RL.interventions(self.root)]  # noqa: E731
        if not dry and boot_now != pre["boot"] and GATE_REBOOT not in what():
            RL.record_intervention(self.root, GATE_REBOOT, f"Gate P1: machine rebooted during task {REBOOT_TASK}", task_id=plan["tasks"][REBOOT_TASK - 1]["job_id"])
        tasks, claims = [], {}
        for t in plan["tasks"]:
            j = self.job(t["n"])
            accepted = [a for st in j["steps"] for a in st["attempts"] if a["state"] == "ACCEPTED"]
            claims[t["n"]] = [(h["lease"]["pid"], h["lease"].get("token")) for h in j["history"] if h.get("lease")]   # one entry per supervisor claim
            try:
                art = json.loads(Path(j["steps"][0]["accepted"]).read_text(encoding="utf-8"))
            except (OSError, ValueError, KeyError, IndexError):
                art = None
            tasks.append({"n": t["n"], "job_id": t["job_id"], "state": j["state"], "expected": t["expected"], "accepted_attempts": len(accepted), "claims": len(claims[t["n"]]),
                          "answer_ok": art == {"task": t["n"], "answer": t["answer"]}, "blocker": j.get("blocker")})
        kill = json.loads((self.dir / "kill.json").read_text(encoding="utf-8")) if (self.dir / "kill.json").exists() else None
        touched = sorted(what())
        want = [GATE_KILL] if dry else sorted([GATE_KILL, GATE_REBOOT])
        def resumed(n, old):   # a later claim by a different process (pid, start token) than the one that died
            return len(claims[n]) >= 2 and claims[n][-1] != old
        checks = {
            "all_five_correct_verdict": all(t["state"] == t["expected"] and t["answer_ok"] and t["accepted_attempts"] == 1 for t in tasks),
            "killed_task_resumed_by_new_supervisor": bool(kill) and resumed(kill["task"], (kill["killed_pid"], kill["token"])),
            "only_human_actions_were_kill_and_reboot": touched == want,
        }
        if not dry:
            checks["boot_time_changed"] = boot_now != pre["boot"]
            checks["supervisor_back_after_reboot_without_human"] = resumed(REBOOT_TASK, (pre["supervisor"]["pid"], pre["supervisor"]["token"]))
        rec = {"gate": "P1", "dry_run": dry, "passed": all(checks.values()), "checks": checks, "boot_before": pre and pre["boot"], "boot_after": boot_now,
               "interventions": touched, "kill": kill, "tasks": tasks, "supervisor_instance": self.instance(), "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        (self.dir / "gate_p1_receipt.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
        return rec


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--adapter", choices=["run", "verify"], help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd")
    for name in ("prepare", "kill-at", "pre-reboot", "post-reboot"):
        c = sub.add_parser(name)
        c.add_argument("--store", required=True, type=Path)
        if name == "prepare":
            c.add_argument("--dry-run", action="store_true", help="task 4 is a short task with no reboot hold (rehearsal without a reboot)")
            c.add_argument("--input", type=Path)
        if name == "kill-at":
            c.add_argument("task", type=int)
            c.add_argument("--ack-kill-supervisor", action="store_true")
            c.add_argument("--timeout-s", type=float, default=600)
        if name == "post-reboot":
            c.add_argument("--wait-s", type=float, default=900)
    a = p.parse_args(argv)
    if a.adapter:
        return adapter(a.adapter)
    if not a.cmd:
        p.error("choose a subcommand")
    g = Gate(a.store)
    if a.cmd == "prepare":
        out = g.prepare(a.input, a.dry_run)
    elif a.cmd == "kill-at":
        out = g.kill_at(a.task, a.ack_kill_supervisor, a.timeout_s)
    elif a.cmd == "pre-reboot":
        out = g.pre_reboot()
    else:
        out = g.post_reboot(a.wait_s)
    print(json.dumps(out, indent=1))
    return 0 if a.cmd != "post-reboot" or out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
