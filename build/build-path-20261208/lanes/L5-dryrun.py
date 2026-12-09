"""L5 rehearsal of Gate P1 without a reboot: a temp store, a supervisor THIS script starts (detached child, killed only by its pid via gate_p1 kill-at),
a "watchdog" that restarts it the way Task Scheduler would (HIVE_STARTED_BY=watchdog), then gate_p1 post-reboot in dry-run mode.
Usage: python L5-dryrun.py <fresh-temp-dir>"""
import json, os, subprocess, sys, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GATE = [sys.executable, str(REPO / "scripts" / "gate_p1.py")]
base = Path(sys.argv[1]).resolve()
store = base / "s"
env = dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONDONTWRITEBYTECODE="1", HIVE_RESOURCE_FIXTURE="1")  # fixture: disk accounting stays in the scratch store, never the live c5d store


def gate(*a):
    r = subprocess.run(GATE + list(a), env=env, cwd=REPO, capture_output=True, text=True)
    print(f"$ gate_p1 {' '.join(a)} -> rc {r.returncode}\n{r.stdout[-1500:]}{r.stderr[-800:]}")
    return r


def start(by):
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    log = open(base / f"sup-{by}.log", "ab")
    p = subprocess.Popen([sys.executable, "-B", "-m", "hive", "--store", str(store), "supervisor", "run", "--max-idle-s", "45"],
                         env=dict(env, HIVE_STARTED_BY=by), cwd=REPO, stdout=log, stderr=log, creationflags=flags)
    print("supervisor started by", by, "pid", p.pid)
    return p


base.mkdir(parents=True, exist_ok=True)
assert gate("prepare", "--store", str(store), "--dry-run").returncode == 0
first = start("scheduler")
killer = subprocess.Popen(GATE + ["kill-at", "3", "--store", str(store), "--ack-kill-supervisor"], env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
out, _ = killer.communicate(timeout=300)
print("kill-at 3 ->", killer.returncode, out[-800:])
assert killer.returncode == 0 and first.poll() is not None, "kill failed or supervisor still alive"
time.sleep(3)   # the watchdog notices and restarts it (Task Scheduler repetition trigger in real life)
# the watchdog restart goes through the GENERATED launcher (what Task Scheduler runs), so that file is exercised too
launcher = str(store / "gate_p1" / "run-supervisor-gate.cmd")
second = subprocess.Popen(["cmd", "/c", launcher], env=dict(env, HIVE_STARTED_BY="watchdog"), cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
print("supervisor restarted by watchdog via launcher, cmd pid", second.pid)
r = gate("post-reboot", "--store", str(store), "--wait-s", "240")
subprocess.run([sys.executable, "-m", "hive", "--store", str(store), "supervisor", "stop"], env=env, cwd=REPO, capture_output=True)   # the supervisor's own clean stop, no kill
second.wait(timeout=60)
print("launcher exited with the supervisor; log tail:", (store / "gate_p1" / "supervisor.log").read_text(errors="replace")[-300:])
sys.exit(r.returncode)
