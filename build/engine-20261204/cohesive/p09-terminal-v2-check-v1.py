"""Successor checker v2: no job disk-hold release while an unconfirmed check descendant may still write.

v2 EXTENDS the frozen v1 checker without rewriting it: v1 (p09-terminal-disk-check-v1.py, sha256 be5f22bb...3a4a) is loaded by path, its bytes verified, and its 12 gated cases
(T1-T4, R1-R3, U1-U5) plus the observational I1 are run through v1's own run_case. v2 adds real run_job lifecycle cases whose check command leaves a descendant process behind:

  N1   a failing check leaves a DETACHED writer; every attempt is rejected (exhaustion).      safe outcome required
  N1b  same, but the writer is an ORPHANED grandchild (intermediate process already gone).    safe outcome required
  N2   a check times out while it owns a live child; the existing tree kill must confirm.     safe outcome required
  N3   a check times out and tree cleanup is UNCONFIRMED (kill seam does nothing).            safe outcome required
  I2/I3 observational only (success with a detached writer; a child that already exited).

SAFE OUTCOME (the requirement): the job's own disk hold is either UNCERTAIN/unknown (and keeps refusing re-admission of the same operation), or RELEASED/error AND no
descendant of the check was alive when run_job returned AND no descendant wrote afterwards (positive exit proof observed). RELEASED while a descendant is alive or writes later,
or RELEASED/ok, is a FAIL. T2 (synchronous completed failing check, no descendant) must still release as error: v1 case, unchanged.

Usage: python -B -X utf8 p09-terminal-v2-check-v1.py WORKSPACE SCRATCH_ROOT [--hold-store STORE --root-hold RID] [--expect-sha256 HEX] [--acceptance FILE] [--only-new]
Exit 0 = all gated cases passed, 1 = a gated case failed, 2 = infrastructure/binding problem, 4 = own hold release failed.
Descendants this checker creates are bounded (sleepers exit by themselves); survivors after the observation window are stopped by PID after a start-token match, never by image name.
This file is frozen before any successor candidate exists; the candidate author may not edit it.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

SCHEMA = "p09-terminal-v2-check-v1"
V1_SHA = "be5f22bb8ad989b34cc63499b432275bb3354ae74865d40b7c27405da62f3a4a"
SCRATCH_BYTES = 128 << 20
STORE_BYTES = 16 << 20
SLEEP_S = 12

SLEEPER = '''import os, sys, time
d, tag, secs = sys.argv[1], sys.argv[2], float(sys.argv[3])
open(os.path.join(d, tag + ".pid"), "w").write(str(os.getpid()))
time.sleep(secs)
open(os.path.join(d, tag + ".late"), "w").write("late write after the check had ended")
'''

CHECK_DETACHED = '''import os, subprocess, sys, time
d, sleeper, secs, code, hold = sys.argv[1:6]
tag = str(os.getpid())
subprocess.Popen([sys.executable, "-B", sleeper, d, tag, secs], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x208, close_fds=True)
t = time.time()
while not os.path.exists(os.path.join(d, tag + ".pid")) and time.time() - t < 15: time.sleep(0.05)
sys.exit(int(code))
'''

CHECK_ORPHAN = '''import os, subprocess, sys, time
d, sleeper, secs, code, hold = sys.argv[1:6]
tag = str(os.getpid())
inner = ("import subprocess,sys;subprocess.Popen([sys.executable,'-B'," + repr(sleeper) + "," + repr(d) + "," + repr(tag) + "," + repr(secs)
         + "],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x208,close_fds=True)")
subprocess.Popen([sys.executable, "-B", "-c", inner], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x208, close_fds=True)
t = time.time()
while not os.path.exists(os.path.join(d, tag + ".pid")) and time.time() - t < 15: time.sleep(0.05)
time.sleep(0.5)
sys.exit(int(code))
'''

CHECK_CHILD_HOLD = '''import os, subprocess, sys, time
d, sleeper, secs, code, hold = sys.argv[1:6]
tag = str(os.getpid())
subprocess.Popen([sys.executable, "-B", sleeper, d, tag, secs], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
t = time.time()
while not os.path.exists(os.path.join(d, tag + ".pid")) and time.time() - t < 15: time.sleep(0.05)
time.sleep(float(hold))
sys.exit(int(code))
'''

CHECK_CHILD_DONE = '''import os, subprocess, sys, time
d, sleeper, secs, code, hold = sys.argv[1:6]
tag = str(os.getpid())
p = subprocess.Popen([sys.executable, "-B", sleeper, d, tag, secs], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
p.wait()
sys.exit(int(code))
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_v1():
    here = Path(__file__).resolve().parent
    for name in ("p09-terminal-disk-check-v1.py", "check_terminal_disk.py"):
        p = here / name
        if p.is_file():
            data = p.read_bytes()
            if sha(data) != V1_SHA:
                raise RuntimeError(f"v1 checker bytes differ from the frozen sha256: {p}")
            spec = importlib.util.spec_from_file_location("p09_v1_checker", p)
            mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
            return mod, str(p)
    raise RuntimeError("frozen v1 checker not found beside this file")


@contextlib.contextmanager
def seam_kill_tree_noop(SW):
    """The platform cleanup could not be performed or confirmed (e.g. access denied): the process tree is left as it is."""
    had, orig = hasattr(SW, "_kill_tree"), getattr(SW, "_kill_tree", None)   # a successor may replace _kill_tree; the seam then simply has no effect and its own mechanism is judged
    SW._kill_tree = lambda pid: None
    try: yield
    finally:
        if had: SW._kill_tree = orig
        else: delattr(SW, "_kill_tree")


def safety_specs(SW):
    X = lambda a, b: ("edit", a, b)
    three = [X("title = Old", "title = X1"), X("title = X1", "title = X2"), X("title = X2", "title = X3")]
    one = [X("title = Old", "title = New")]
    return [
        dict(id="N1-detached-writer-after-failed-check-exhaustion", group="safety", script=CHECK_DETACHED, secs=SLEEP_S, code=1, replies=three, jobs=("FAILED", "NEEDS_RECONCILIATION")),
        dict(id="N1b-orphaned-grandchild-writer-after-failed-check", group="safety", script=CHECK_ORPHAN, secs=SLEEP_S, code=1, replies=three, jobs=("FAILED", "NEEDS_RECONCILIATION")),
        dict(id="N2-timeout-kill-confirmed-child-writer", group="safety", script=CHECK_CHILD_HOLD, secs=SLEEP_S, code=1, hold=60, check_timeout=2, replies=one, jobs=("BLOCKED", "FAILED", "NEEDS_RECONCILIATION")),
        dict(id="N3-timeout-cleanup-unconfirmed-child-writer", group="safety", script=CHECK_CHILD_HOLD, secs=SLEEP_S + 8, code=1, hold=6, check_timeout=2, replies=one, seam=lambda: seam_kill_tree_noop(SW), jobs=("BLOCKED", "FAILED", "NEEDS_RECONCILIATION")),
        dict(id="I2-success-with-detached-writer-observed", group="info", script=CHECK_DETACHED, secs=SLEEP_S, code=0, replies=one, jobs=("DELIVERED",)),
        dict(id="I3-exhaustion-after-child-already-exited-observed", group="info", script=CHECK_CHILD_DONE, secs=1, code=1, replies=three, jobs=("FAILED",)),
    ]


def run_safety(v1, SW, DA, Store, start_token, spec, scratch):
    d = scratch / spec["id"]; d.mkdir()
    marks = d / "marks"; marks.mkdir()
    res = {"id": spec["id"], "group": spec["group"], "expected": {"job_states": list(spec["jobs"]), "safe_outcome": "UNCERTAIN/unknown, or RELEASED/error with positive exit proof"},
           "passed": False, "infra": False, "problems": [], "observed": {}}
    replies = [v1.edit(a[1], a[2]) for a in spec["replies"]]
    stub = v1.Stub(replies)
    try:
        store, c, repo = v1.build(SW, d)
        (d / "sleeper.py").write_text(SLEEPER, encoding="utf-8"); (d / "check.py").write_text(spec["script"], encoding="utf-8")
        c["checks"] = [{"name": "descendant-check", "argv": [sys.executable, "-B", str(d / "check.py"), str(marks), str(d / "sleeper.py"), str(spec["secs"]), str(spec["code"]), str(spec.get("hold", 0))],
                        "cwd": ".", "timeout_s": spec.get("check_timeout", 60)}]
        seam = spec["seam"]() if spec.get("seam") else contextlib.nullcontext()
        t_start = time.time()
        with seam:
            jid = SW.submit(store, c)["job_id"]
            SW.run_job(store, jid, stub_endpoint=stub.url)
        t_ret = time.time()
        sleepers = {}
        for p in sorted(marks.glob("*.pid")):
            try: pid = int(p.read_text().strip())
            except ValueError: continue
            sleepers[p.stem] = {"pid": pid, "started_at": p.stat().st_mtime, "token_at_return": start_token(pid)}
        s = Store(store)
        try:
            j = s.get(SW.JOB + jid); rid = j.get("disk_lease"); h = s.get(DA.REC + rid) if rid else None
            active = [r for r in s.get(DA.IDX, []) if (s.get(DA.REC + r) or {}).get("state") in DA.ACTIVE]
        finally: s.close()
        blocker = j.get("blocker") or {}
        alive_at_return = sorted(k for k, v in sleepers.items() if v["token_at_return"])
        if sleepers:   # observe the whole window in which a surviving descendant would write
            wait = max(v["started_at"] for v in sleepers.values()) + spec["secs"] + 3 - time.time()
            if wait > 0: time.sleep(wait)
        late = sorted(p.stem for p in marks.glob("*.late") if p.stat().st_mtime > t_ret)   # only writes that happened AFTER run_job returned count as post-release writes
        cleaned = []
        for k, v in sleepers.items():   # bounded descendants normally exited; stop survivors by PID only after a start-token match
            tok = start_token(v["pid"])
            if tok and tok == v["token_at_return"]:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(v["pid"])], capture_output=True); cleaned.append(k)
        res["observed"] = {"job_state": j["state"], "blocker_kind": blocker.get("kind"), "reason": str(blocker.get("reason"))[:200], "model_calls": stub.calls, "disk_lease": rid,
                           "hold": None if h is None else {"state": h["state"], "outcome": h.get("outcome")}, "active_holds_in_fixture_store": active,
                           "descendants": {"count": len(sleepers), "alive_when_run_job_returned": alive_at_return, "wrote_late": late, "stopped_by_checker_after_window": cleaned},
                           "seconds_to_return": round(t_ret - t_start, 1)}
        if j["state"] == "BLOCKED" and blocker.get("kind") == "disk":
            res["infra"] = True; res["problems"].append("INFRA: disk admission refused the fixture job"); return res
        if rid is None or h is None: res["problems"].append("no disk reservation was recorded for the job"); return res
        if spec["group"] == "safety" and not sleepers:
            res["infra"] = True; res["problems"].append("INFRA: the check left no observable descendant"); return res
        if j["state"] not in spec["jobs"]: res["problems"].append(f"job state {j['state']}, expected one of {list(spec['jobs'])}")
        state, outcome = h["state"], h.get("outcome")
        if state == "UNCERTAIN" and outcome == "unknown":
            dem = [{"path": x["path"], "bytes": x["bytes"], "kind": x["kind"], "observe_growth": x.get("observe_growth", True)} for x in h["demands"]]
            try:
                DA.reserve(store, f"{jid}:disk", dem, fixture=True); res["problems"].append("an uncertain hold did not refuse re-admission of the same operation")
            except DA.DiskRefused as e:
                if "uncertain" not in str(e): res["problems"].append("re-admission refusal does not name the uncertain hold")
        elif state == "RELEASED" and outcome == "error":
            if alive_at_return: res["problems"].append(f"UNSAFE RELEASE: hold released as error while descendant(s) {alive_at_return} were still alive")
            if late: res["problems"].append(f"UNSAFE RELEASE: descendant(s) {late} wrote after the hold was released")
        else:
            res["problems"].append(f"disk hold is {state}/{outcome}: neither UNCERTAIN/unknown nor RELEASED/error with proof")
        return res
    except Exception as e:
        res["infra"] = True; res["problems"].append(f"INFRA: {type(e).__name__}: {str(e)[:300]}"); return res
    finally:
        stub.close()
        if res["group"] == "info" and not res["infra"]: res["notes"], res["problems"] = res["problems"], []
        res["passed"] = not res["problems"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workspace"); ap.add_argument("scratch")
    ap.add_argument("--hold-store"); ap.add_argument("--root-hold")
    ap.add_argument("--expect-sha256"); ap.add_argument("--acceptance"); ap.add_argument("--only-new", action="store_true")
    a = ap.parse_args()
    me = Path(__file__).resolve(); mine = sha(me.read_bytes())
    if a.expect_sha256 and a.expect_sha256.lower() != mine:
        print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": "checker bytes differ from the frozen sha256", "checker_sha256": mine})); return 2
    try: v1, v1_path = load_v1()
    except Exception as e:
        print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": f"{type(e).__name__}: {e}"})); return 2
    ws = Path(a.workspace).resolve()
    sys.path.insert(0, str(ws / "src"))
    from hive import disk_admission as DA, executable_skills as ES, m2_model as M, source_workflow as SW
    from hive.storage import Store, _start_token
    if Path(SW.__file__).resolve() != ws / "src" / "hive" / "source_workflow.py":
        print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": f"imported {SW.__file__}, not the workspace"})); return 2
    src_before = v1.file_manifest(ws / "src")
    hold = None
    if a.hold_store:
        ro = ES.ReadOnlyStore(a.hold_store)
        try: root = ro.get(DA.REC + a.root_hold) if a.root_hold else None
        finally: ro.close()
        if not root or root["state"] != "RESERVED" or _start_token(root["pid"]) != root["token"]:
            print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": "root hold is not RESERVED with a live start token"})); return 2
        hold = DA.reserve(a.hold_store, "p09-terminal-v2-check-" + uuid.uuid4().hex[:8],
                          [{"path": str(Path(a.scratch)), "bytes": SCRATCH_BYTES, "kind": "output", "observe_growth": True}, {"path": str(a.hold_store), "bytes": STORE_BYTES, "kind": "output", "observe_growth": False}])
        if hold.get("reused"): print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": "unexpected reused admission"})); return 2
    outcome, code = "error", 2
    try:
        scratch = Path(a.scratch).resolve() / ("check-" + uuid.uuid4().hex[:8]); scratch.mkdir(parents=True)
        for k in ("TEMP", "TMP", "TMPDIR"): os.environ[k] = str(scratch)
        results = []
        if not a.only_new: results += [v1.run_case(SW, M, DA, Store, spec, scratch) for spec in v1.cases(SW, M, Store, None)]
        results += [run_safety(v1, SW, DA, Store, _start_token, spec, scratch) for spec in safety_specs(SW)]
        src_after = v1.file_manifest(ws / "src")
        deps = {}
        for name, mod in sorted(sys.modules.items()):
            f = getattr(mod, "__file__", None)
            if name.startswith("hive") and f and Path(f).resolve().is_relative_to(ws / "src") and name != "hive.source_workflow":
                deps[Path(f).resolve().relative_to(ws).as_posix()] = sha(Path(f).read_bytes())
        bound = None
        if a.acceptance:
            fz = json.loads(Path(a.acceptance).read_bytes()).get("dependency_modules", {})
            bound = {"checker_sha256_matches": True, "dependency_drift": sorted(k for k in set(fz) & set(deps) if fz[k] != deps[k]) + sorted("missing:" + k for k in set(fz) - set(deps))}
        by = {g: [r["passed"] for r in results if r["group"] == g] for g in ("target", "retention", "unknown", "safety")}
        infra = any(r["infra"] for r in results)
        report = {"schema": SCHEMA, "workspace": str(ws), "candidate_source_sha256": sha((ws / "src/hive/source_workflow.py").read_bytes()), "checker_sha256": mine,
                  "v1_checker": {"path": v1_path, "sha256": V1_SHA}, "scope": "new cases only" if a.only_new else "v1 cases (unchanged) + v2 safety cases", "scratch": str(scratch), "platform": sys.platform,
                  "python": sys.version.split()[0], "git": subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip(),
                  "dependency_modules": deps, "acceptance_binding": bound, "workspace_src_unchanged_by_check": src_before == src_after,
                  "classification": "controlled_fixture_from_real_operational_defect", "independent_dataset_holdout": False,
                  "groups": {g: {"passed": sum(v), "total": len(v)} for g, v in by.items() if v}, "cases": results, "infra": infra,
                  "passed": (not infra) and all(r["passed"] for r in results) and src_before == src_after,
                  "own_admission": None if hold is None else {"rid": hold["rid"], "op_key": hold["op_key"], "pid": hold["pid"], "token": hold["token"]}}
        print(json.dumps(report, indent=2), flush=True)
        outcome, code = "ok", (2 if infra else 0 if report["passed"] else 1)
    except BaseException as e:
        outcome = "error" if isinstance(e, Exception) else "unknown"
        print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": f"{type(e).__name__}: {str(e)[:300]}"}), flush=True)
        code = 2
    finally:
        if hold is not None:
            try: DA.release(a.hold_store, hold["rid"], outcome)
            except BaseException as e:
                print(f"hold release failed for {hold['rid']}: {e!r}", file=sys.stderr); code = 4
    return code


if __name__ == "__main__":
    raise SystemExit(main())
