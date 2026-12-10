"""Phase 3 project-run driver (Build Path P3): runs a project packet through HIVE's own OpenCode builder until the frozen tests pass or a cap parks it.

  python scripts/project_run.py --project tub-flight --run-type recreation [--stamp S] [--store D:/hive-work/store-p3] [--hot D:/hive-work/tasks]

One iteration = one HA.OpenCodeRoute invocation (packet = spec + last verifier result) + an INDEPENDENT verdict: the exit code of the frozen tests, run by this driver.
Durable: <run>/state.json is checkpointed after every iteration; the same command (same --stamp) resumes. Parks (diagnosis.json) on: wall-clock 48 h,
150 invocations, 8 iterations in a row with no new passing test. One run_ledger row at the end or on park. The packet's reference/ folder is never read here
except for run_type reassembly (Experiment A, not run yet). Reuses: harness_adapter (request, OpenCodeRoute, edits), harness_proxy.ResourceAdmission,
resource_leases (reserve_harness, via the admission), test_freeze (freeze/changed), run_ledger, task_budget (diagnosis schema, wall check). Exit: 0 PASS, 3 parked, 2 failed (tamper)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from hive import harness_adapter as HA  # noqa: E402
from hive import harness_proxy as HP  # noqa: E402
from hive import run_ledger as RLG  # noqa: E402
from hive import run_record as RR  # noqa: E402
from hive import task_budget as TB  # noqa: E402
from hive import test_freeze as TF  # noqa: E402

PROJECTS = Path("C:/hive-work/projects")
ALLOWED = ("build/index.html", "build/game.js", "build/style.css", "build/audio.js")
CHECK = "python check.py"  # the one declared check command the builder may run (wrapper below sets the browser cache path the isolated env hides)
CAPS = {"wall_clock_s": 48 * 3600, "invocations": 150, "stall_iterations": 8}
MODEL_ID, VERIFIER = "openai/gpt-oss-20b", "frozen-tests-exit-code"
SDK_ROOT = "C:/hive-tools"
SCHEMA = TB.SCHEMA
COPY = ("spec.md", "assets.json", "screenshots", "tests")  # packet.json and REFERENCE_RUN.md are withheld
HEAD = """# Task
Build the game described in `spec.md` (in the workspace root) as static files in the `build/` folder. Edit ONLY: {files}. They already exist and are empty or hold your earlier work.
FIRST read `spec.md` (the game), then the build files. Entry point is build/index.html. The frozen acceptance tests are in tests/ (read-only; read them to see exactly what is checked) and screenshots/ shows the target look.
`{check}` is the ONLY command you can run: pytest or any other command is denied and every edit of this iteration is thrown away.
Run `{check}` ONCE, after build/game.js holds real code (it takes minutes while the game is incomplete); fix what fails. A whole working game is several hundred lines of game.js: a stub or placeholder fails every test, so keep writing real code until the spec is covered. Write it in pieces of at most ~2500 tokens per tool call, because one reply is capped at 4096 tokens.
You can do this, one small step at a time. Nobody can answer questions: never stop to ask for clarification, never say the task is too large, never reply without editing files.
Work incrementally: this iteration, make real progress and leave the files runnable (first the small index.html + style.css shell, then game.js in several edits, then audio.js). Later iterations continue from what is on disk and the verifier feedback.
File tools: type workspace-relative paths exactly as listed (build/game.js, spec.md, tests/t02_input_starts_run.py); never copy or retype a long absolute path (a mistyped one is denied and wastes a turn). Hidden folders are not searchable.
To fill an empty file or replace a whole file use the write tool with the full content (edit cannot replace empty text; edit needs an oldString that exists exactly, so read the file first). Run the check after your edits.
Do not create other files. Finish with a one-paragraph summary.

"""


def iso(t=None):
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).isoformat(timespec="seconds")


def _rw(func, path, _exc=None):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def save(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _git(ws, *a):
    subprocess.run(["git", "-C", str(ws), "-c", "user.name=hive", "-c", "user.email=hive@example.test", *a], capture_output=True, timeout=120)


def pid_alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    return f'"{pid}"' in out


# ---------------------------------------------------------------- workspace
def make_workspace(run, packet, run_type, reference=None):
    """<run>/workspace (git repo): packet spec/screenshots/assets/tests (tests read-only) + empty build files + check.py. Nothing from reference/ unless reassembly."""
    ws = run / "workspace"
    ws.mkdir(parents=True)
    for name in COPY:
        src = packet / name
        if src.is_dir():
            shutil.copytree(src, ws / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copyfile(src, ws / name)
    (ws / "build").mkdir()
    allowed = list(ALLOWED)
    for rel in allowed:
        (ws / rel).write_bytes(b"")
    if run_type == "reassembly":  # Experiment A (later): seed build/ from the reference run
        for f in sorted(Path(reference).rglob("*")):
            if f.is_file():
                t = ws / "build" / f.relative_to(reference)
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, t)
                rel = t.relative_to(ws).as_posix()
                if rel not in allowed:
                    allowed.append(rel)
    pw = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    (ws / "check.py").write_text("import os, subprocess, sys\n" + (f"os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', {str(pw)!r})\n" if pw.is_dir() else "")
                                 + "sys.exit(subprocess.call([sys.executable, '-W', 'ignore', 'tests/run_all.py', os.path.abspath('build')]))\n", encoding="utf-8", newline="\n")
    for f in (ws / "tests").rglob("*"):
        if f.is_file():
            os.chmod(f, stat.S_IREAD)
    _git(ws, "init", "-q")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "packet + empty build")
    return ws, allowed


def tests_intact(ws, manifest):
    return TF.changed(ws / "tests", manifest)


# ---------------------------------------------------------------- verifier (independent verdict = exit code of the frozen tests)
def run_tests(ws, cmd=None, timeout=1500):
    cmd = cmd or [sys.executable, "-W", "ignore", "tests/run_all.py", str((Path(ws) / "build").resolve())]  # absolute: run_all runs each test with cwd=tests/
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        r = subprocess.run(cmd, cwd=ws, timeout=timeout, capture_output=True, text=True, env=env, errors="replace")
        code, out = r.returncode, r.stdout + "\n" + r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        code, out = -1, f"verifier did not finish: {type(e).__name__}"
    names = sorted(p.stem for p in (ws / "tests").glob("t[0-9][0-9]_*.py"))
    passed = names if code == 0 else sorted(set(re.findall(r"^PASS (t\d\d_\w+)", out, re.M)) & set(names))  # exit 0 = all pass, whatever the text says
    lines = [ln[:200] for ln in out.splitlines() if ln.strip() and not ln.startswith("PASS ") and not ln.lstrip().startswith("File ")]
    return {"exit_code": code, "passed": passed, "failed": [n for n in names if n not in passed], "total": len(names), "tail": "\n".join(lines[-25:])[-2500:]}


def verifier_text(v, focus=None):
    if not v:
        return ("No verifier result yet: this is the first iteration and the build files are empty. Focus: write build/index.html (the page shell with the canvas, Pause button, dialog, "
                "start prompt), build/style.css, and then build/game.js: the whole game loop and every behaviour in spec.md. game.js is the bulk of the work; the shell alone passes almost nothing.")
    keep = (f"Your build already passes {len(v['passed'])} tests: keep that code. Read build/game.js and ADD the missing part with small edits; never rewrite a file from scratch "
            "(a full rewrite fills your context window, scores worse and is thrown away).\n" if v["passed"] else "")
    focus = focus or (v["failed"][0] if v["failed"] else None)
    return (f"Focus for this iteration: make `{focus}` pass (read tests/{focus}.py first) and keep every test that already passes.\n" if v["failed"] else "") + keep + (
        f"Last independent verifier run (exit code {v['exit_code']}): {len(v['passed'])}/{v['total']} tests pass.\nPassing: {', '.join(v['passed']) or 'none'}\n"
            f"Failing: {', '.join(v['failed']) or 'none'}\nOutput tail:\n{v['tail']}")


# ---------------------------------------------------------------- store / leases (dedicated HIVE store, never c5d)
def ensure_store(store):
    from hive import resource_leases as RL
    from hive.storage import Store
    store = Path(store)
    cfgp = store / "resource_amendment.json"
    if not cfgp.is_file():
        Store(store).close()
        cfg = json.loads((REPO / "configs" / "resource_amendment.json").read_text(encoding="utf-8-sig"))
        cid = "p3-tub-flight-20261209"
        cfg.update(campaign_id=cid, authority="L14 Phase 3 project-run store (local only, paid_runtime false)")
        cfg["accounting"] = {"mode": "canonical", "canonical_store": store.as_posix(), "campaign_id": cid, "rule": "dedicated Phase 3 run store; never the c5d store"}
        cfg["carry_forward"] = dict(cfg["carry_forward"], campaign_file=(store / "campaign.json").as_posix())
        (store / "campaign.json").write_text(json.dumps({"limits": {"processed_input_tokens": 2_000_000_000, "output_tokens": 500_000_000, "active_compute_s": 400000},
                                                         "operating_window": {"end": "2099-01-01T00:00:00Z"}}), encoding="utf-8")
        cfgp.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        RL.AMEND_FILE = cfgp
        RL.migrate(campaign_file=store / "campaign.json")
    RL.AMEND_FILE = cfgp  # every lease and disk reservation of this process books in store-p3
    return store


def recover_holds(store, log):
    """After a driver kill: a dead owner leaves an UNKNOWN harness lease (holds the GPU slot) and an UNCERTAIN disk hold. Release them only when the model is observed idle."""
    from hive import disk_admission as DA
    from hive import resource_leases as RL
    from hive.storage import Store
    idle = "IDLE" in subprocess.run(["lms", "ps"], capture_output=True, text=True).stdout
    RL.reconcile(store)
    s = Store(store)
    try:
        leases = [s.get(RL.LIVE.LEASE + r) for r in s.get(RL.LIVE.IDX, [])]
        disk = [s.get(DA.REC + r) for r in s.get(DA.IDX, [])]
    finally:
        s.close()
    for rec in [x for x in leases if x and x.get("state") == "UNKNOWN" and x.get("category") == "coding_harness"]:
        if idle:
            RL.reconcile_harness(store, rec["rid"], evidence="driver restart: previous owner dead, `lms ps` shows the resident model IDLE")
            log(f"reconciled harness lease {rec['rid']}")
    for rec in [x for x in disk if x and x.get("state") in DA.ACTIVE and (x["pid"], x["token"]) != DA._me()]:
        if idle:
            DA.confirm_released(store, rec["rid"], "project_run driver", "previous driver pid dead, native tree under a Job Object, model idle")
            log(f"released disk hold {rec['rid']}")


def harness_root(run):
    """Short path on purpose: gpt-oss mangles long absolute paths (an external_directory rejection ends the whole invocation)."""
    return Path(os.environ.get("PROJECT_RUN_HARNESS", "D:/h")) / re.sub(r"[^A-Za-z0-9]", "", run.name.split("-")[-1])[:12]


def real_route_factory(run, store):
    def make(packet_text):
        adm = HP.ResourceAdmission(str(store), model_id=HA.MODEL_ID, context_length=32768, fixture=False, sdk_root=SDK_ROOT)
        return HA.OpenCodeRoute(state_root=str(harness_root(run)), admission=adm, packet_text=packet_text, check_commands=(CHECK,), disk=(str(store), False), tolerate_denied_reads=True, tolerate_context_full=True)
    return make


# ---------------------------------------------------------------- ledger + diagnosis
def free_bytes(p):
    return shutil.disk_usage(p).free


def write_ledger(store, st, outcome, ws_tests_total):
    last = (st["history"] or [{}])[-1]
    row = {f: None for f in RLG.FIELDS}
    row.update(task_id=st["task_id"], project_id=st["project"], family="F1", run_type=st["run_type"], cards_available=0, cards_used=0, builder_model=MODEL_ID, verifier_model=VERIFIER,
               start=iso(st["started_at"]), end=iso(), wall_clock_s=round(time.time() - st["started_at"], 1), compute_s=round(st["builder_s"], 1),
               interventions=0, intervention_reasons=[], retries=st["invocations"], tokens_in_local=st["tokens_in"], tokens_out_local=st["tokens_out"], tokens_in_paid=0, tokens_out_paid=0,
               paid_cost=0, tests_passed=len(st["best_passed"]), tests_total=ws_tests_total, disk_before=st["disk_before"], disk_peak=st["disk_peak"], disk_after=free_bytes(st["run_dir"]),
               vram_peak=None, outcome=outcome)
    row["extra"] = {"iterations": len(st["history"]), "stall": st["stall"], "tokens_coverage": st["tokens_coverage"], "last_status": last.get("status"), "run_dir": st["run_dir"],
                    "units": {"retries": "builder invocations", "tokens_*": "gateway sum of known per-request usage"}}
    return RLG.append_row(store, row)


def park(run, st, limit, measured, allowed, why):
    """Written diagnosis in task_budget's shape (schema, limit, measured vs allowed, attempts, next step)."""
    rows = [{"iteration": h["n"], "status": h["status"], "passed": len(h["passed"]), "failed": h["failed"], "note": h.get("note", "")[:200]} for h in st["history"]]
    nxt = {"wall_clock_s": "Raise the wall-clock cap or split the project; resume with the same command.",
           "invocations": "Change the method (model/packet), not the cap; resume with the same command after raising --max-invocations.",
           "stall_iterations": "The builder is not converging: read the last verifier tail, simplify or fix the spec, then resume with the same command.",
           "fingerprint_exhausted": "Every failing test was retried twice with the same failure; change the method (model, packet or tool), not the cap.",
           "checkpoint_no_progress": "No new verified progress and no new focus or failure since the previous checkpoint; change the method (model, packet or tool), not the cap."}[limit]
    text = (f"Task {st['task_id']} parked: {why}. Limit {limit}: measured {measured} against allowed {allowed}. {len(rows)} iteration(s), best {len(st['best_passed'])} tests. "
            f"Last verifier tail: {(st.get('last_verifier') or {}).get('tail', '')[-300:]!r}. Next step: {nxt}")
    d = {"schema": SCHEMA, "job_id": st["task_id"], "goal": f"{st['project']} {st['run_type']} until frozen tests pass", "limit": limit, "measured": measured, "allowed": allowed,
         "attempts": rows, "suggested_next_step": nxt, "text": text, "at": time.time()}
    save(run / "diagnosis.json", d)
    return d


def thin_note(ws, allowed):
    """Name the build files that are still (nearly) empty: the model tends to stop after the small page shell and never writes game.js."""
    small = lambda r: (Path(ws) / r).stat().st_size < 400
    thin = [r for r in allowed if r != "build/audio.js" and small(r)] or [r for r in allowed if small(r)]
    return (f"\nStill empty or tiny: {', '.join(thin)}. Write real content into them FIRST (build/game.js is the bulk of the work); do not run the check or finish before it holds the game.\n" if thin else "")


def next_focus(failed, exhausted, cur=None):
    """Adaptive focus: keep `cur` while it still fails and is not exhausted, else the next failing test (after cur, wrapping) that is not exhausted; None = all exhausted."""
    if cur in failed and cur not in exhausted:
        return cur
    i = failed.index(cur) + 1 if cur in failed else 0
    return next((t for t in failed[i:] + failed[:i] if t not in exhausted), None)


def checkpoint(run, st, allowed, clock):
    """Adaptive checkpoint: write <run>/checkpoints/c<n>.json; True = continue (new verified progress, or a focus/fingerprint not seen up to the previous checkpoint)."""
    win, seen = st["win"], st["seen"]
    foci, fps = sorted(set(win["foci"])), sorted(set(win["fps"]))
    progress = len(st["passed_ever"]) > seen["passed"]
    novel = bool(set(foci) - set(seen["foci"]) or set(fps) - set(seen["fps"]))
    best = Path(run) / "best"
    hashes = {r: hashlib.sha256((best / r).read_bytes()).hexdigest() for r in allowed if (best / r).is_file()}
    n = st["invocations"]
    (Path(run) / "checkpoints").mkdir(exist_ok=True)
    save(Path(run) / "checkpoints" / f"c{n}.json", {"n": n, "policy": st["policy"], "best_passed": st["best_passed"], "passed_ever": st["passed_ever"], "focus": st["focus"], "exhausted": st["exhausted"],
                                                     "fingerprints_since_last": fps, "foci_since_last": foci, "new_progress": progress, "new_route": novel, "tokens_in": st["tokens_in"],
                                                     "tokens_out": st["tokens_out"], "elapsed_s": round(clock() - st["started_at"], 1), "best_sha256": hashes})
    st["seen"] = {"passed": len(st["passed_ever"]), "foci": sorted(set(seen["foci"]) | set(foci)), "fps": sorted(set(seen["fps"]) | set(fps))}
    st["win"] = {"foci": [], "fps": []}
    return progress or novel, progress, novel


def keep_best(run, ws, allowed, st, v):
    """Snapshot the build when it passes at least as many tests as the best so far; if it passes fewer, put the best build back. Returns True when restored."""
    best = Path(run) / "best"
    if len(v["passed"]) >= len(st["best_passed"]) or not best.is_dir():
        shutil.rmtree(best, ignore_errors=True)
        for r in allowed:
            (best / r).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ws / r, best / r)
        st["best_verifier"] = v
        return False
    for r in allowed:
        shutil.copyfile(best / r, ws / r)
    return True


# ---------------------------------------------------------------- the loop
def run_project(project, run_type, run, packet, route_factory, *, caps=None, deadline_s=1200, store=None, test_cmd=None, reference=None, clock=time.time, log=print, recover=None, policy="fixed", checkpoint_every=10):
    """Create or resume <run>. route_factory(packet_text) -> route callable (req, source_dir=...) -> result. Returns the final state dict."""
    caps = {**CAPS, **(caps or {})}
    run = Path(run)
    sp = run / "state.json"
    manifest = json.loads((packet / "packet.json").read_text(encoding="utf-8"))["test_freeze"]["manifest"]
    if sp.is_file():
        st = json.loads(sp.read_text(encoding="utf-8"))
        if st["state"] in ("passed", "parked", "failed") and not st.get("reopen"):
            if st["state"] == "parked":
                st["state"] = "running"  # a re-run of a parked run resumes (caps may have been raised); caps are re-checked below
            else:
                return st
        if st.get("driver_pid") not in (None, os.getpid()) and pid_alive(st["driver_pid"]):
            raise SystemExit(f"another driver (pid {st['driver_pid']}) is running this task")
        ws = run / "workspace"
        allowed = st["allowed"]
        if st.get("in_flight"):
            st["history"].append({"n": st["in_flight"], "status": "INTERRUPTED", "passed": [], "failed": [], "note": "driver died during this invocation; counted, edits lost"})
            st["in_flight"] = None
            if recover:
                recover(log)
        log(f"resuming {st['task_id']} at iteration {len(st['history']) + 1}")
    else:
        run.mkdir(parents=True, exist_ok=True)
        ws, allowed = make_workspace(run, packet, run_type, reference)
        st = {"task_id": run.name, "project": project, "run_type": run_type, "run_dir": str(run), "started_at": clock(), "state": "running", "allowed": allowed,
              "manifest": manifest, "invocations": 0, "history": [], "best_passed": [], "passed_ever": [], "stall": 0, "tokens_in": 0, "tokens_out": 0, "tokens_coverage": "complete",
              "builder_s": 0.0, "last_verifier": None, "in_flight": None, "disk_before": free_bytes(run), "disk_peak": free_bytes(run), "pending_note": ""}
    st["driver_pid"] = os.getpid()
    adaptive = st.setdefault("policy", policy) == "adaptive"  # a resumed run keeps its stored policy (runs from before the flag stay fixed)
    if adaptive:
        st.setdefault("focus", None), st.setdefault("exhausted", {}), st.setdefault("last_fp", None), st.setdefault("last_focus", None)
        st.setdefault("win", {"foci": [], "fps": []}), st.setdefault("seen", {"passed": 0, "foci": [], "fps": []})
    total = len([k for k in manifest if re.match(r"t\d\d_", k)])
    save(sp, st)

    def finish(state, outcome):
        st["state"] = state
        st["ended_at"] = clock()
        save(sp, st)
        if store:
            write_ledger(store, st, outcome, total)
        return st

    while True:
        if TF.changed(ws / "tests", manifest):
            return finish("failed", "TAMPERED")
        elapsed = clock() - st["started_at"]
        b = TB.check(TB.TaskBudget(wall_clock_s=caps["wall_clock_s"], retries=caps["invocations"]), {"wall_clock_s": elapsed})
        if b:
            park(run, st, "wall_clock_s", round(elapsed), caps["wall_clock_s"], TB.WHAT["wall_clock_s"])
            return finish("parked", "PARKED_WALL_CLOCK")
        if st["invocations"] >= caps["invocations"]:
            park(run, st, "invocations", st["invocations"], caps["invocations"], "invocation cap reached")
            return finish("parked", "PARKED_INVOCATIONS")
        if st["stall"] >= caps["stall_iterations"]:
            park(run, st, "stall_iterations", st["stall"], caps["stall_iterations"], f"{st['stall']} iterations in a row without a new passing test")
            return finish("parked", "PARKED_STALL")
        n = st["invocations"] + 1
        lv = st["last_verifier"]
        if adaptive:
            st["focus"] = next_focus(lv["failed"] if lv else [], st["exhausted"], st["focus"])
        focus = st["focus"] if adaptive else (lv["failed"][0] if lv and lv["failed"] else None)
        text = HEAD.format(files=", ".join(allowed), check=CHECK) + "\n# Verifier feedback\n" + verifier_text(lv, focus) + (
            "\n" + st["pending_note"] if st["pending_note"] else "") + thin_note(ws, allowed)
        st["invocations"], st["in_flight"] = n, n
        save(sp, st)  # counted before dispatch: a kill mid-invocation still costs the invocation
        base = {r: (ws / r).read_bytes().decode("utf-8") for r in allowed}
        t0 = clock()
        res = {"status": "FAILED", "diagnostics": [], "usage": {}}
        try:
            req = HA.request_from_source(task_id=st["task_id"], requirement_revision="r1", operation_id=f"i{n}", invocation_id=f"i{n}-{harness_root(run).name}", source_dir=ws, allowed_files=allowed,
                                         packet_ref=f"packet/iter{n}", packet_text=text, route="opencode-local", fence={"owner": "project_run", "generation": 1},
                                         deadline_ts=time.time() + deadline_s)
            res = route_factory(text)(req, source_dir=ws)
        except Exception as e:  # a route failure is one failed iteration, never a crashed run
            res = {"status": "FAILED", "diagnostics": [f"{type(e).__name__}: {str(e)[:300]}"], "usage": {}}
        st["builder_s"] += clock() - t0
        if TF.changed(ws / "tests", manifest):  # builder touched the frozen tests: fail the run (P1-5)
            st["history"].append({"n": n, "status": "TAMPERED", "passed": [], "failed": [], "note": "tests changed during the builder invocation"})
            st["in_flight"] = None
            return finish("failed", "TAMPERED")
        note = "; ".join(map(str, res.get("diagnostics") or []))
        if res.get("status") == "OK" and res.get("edits"):
            for r, text_ in HA.apply_edits(base, res["edits"]).items():
                (ws / r).write_bytes(text_.encode("utf-8"))
        u = res.get("usage") or {}
        st["tokens_in"] += u.get("known_in") or 0
        st["tokens_out"] += u.get("known_out") or 0
        if u.get("coverage") != "complete":
            st["tokens_coverage"] = "partial"
        v = run_tests(ws, test_cmd)  # the verdict: exit code of the frozen tests, not the builder's claim
        if TF.changed(ws / "tests", manifest):
            st["history"].append({"n": n, "status": "TAMPERED", "passed": [], "failed": [], "note": "tests changed during verification"})
            return finish("failed", "TAMPERED")
        restored = keep_best(run, ws, allowed, st, v)  # a regression never becomes the base of the next iteration
        actual, v = v, (st["best_verifier"] if restored else v)  # history keeps what the build really scored; the next packet shows the restored best
        new = set(v["passed"]) - set(st["passed_ever"])
        st["passed_ever"] = sorted(set(st["passed_ever"]) | set(v["passed"]))
        st["stall"] = 0 if new else st["stall"] + 1
        fp = RR.failure_fingerprint(v)  # of the carried-forward verdict: a restored best build is not new evidence
        if adaptive:
            if new:
                st["exhausted"] = {}
            elif fp and focus and fp == st["last_fp"] and focus == st["last_focus"]:
                st["exhausted"][focus] = fp  # two identical failures in a row under the same focus
            st["last_fp"], st["last_focus"] = fp, focus
            st["win"]["foci"] += [focus] if focus else []
            st["win"]["fps"] += [fp] if fp else []
            st["focus"] = next_focus(v["failed"], st["exhausted"], focus)
        st["best_passed"] = max(st["best_passed"], v["passed"], key=len)
        st["last_verifier"] = v
        st["pending_note"] = (f"Your last invocation ended {res.get('status')}: {note[:300]}" if res.get("status") != "OK" else "")
        st["history"].append({"n": n, "status": res.get("status"), "claim": (res.get("final_text") or "")[:160], "exit_code": actual["exit_code"], "passed": actual["passed"], "failed": actual["failed"],
                              "elapsed_s": round(clock() - t0, 1), "tokens_in": u.get("known_in"), "tokens_out": u.get("known_out"), "note": note[:300], "restored_best": restored,
                              "focus": focus, "fingerprint": fp, "tail": actual["tail"][-600:]})
        st["in_flight"] = None
        st["disk_peak"] = min(st["disk_peak"], free_bytes(run))
        save(sp, st)  # checkpoint
        _git(ws, "add", "-A")
        _git(ws, "commit", "-q", "-m", f"iter {n}: {len(v['passed'])}/{v['total']}")
        log(f"iter {n}: builder {res.get('status')}, verifier exit {v['exit_code']}, {len(v['passed'])}/{v['total']} pass, stall {st['stall']}")
        if v["exit_code"] == 0 and not v["failed"]:
            return finish("passed", "PASS")
        if adaptive and v["failed"] and st["focus"] is None:
            park(run, st, "fingerprint_exhausted", len(st["exhausted"]), len(v["failed"]), "every failing test was retried twice with the same failure")
            return finish("parked", "PARKED_FINGERPRINT")
        if adaptive and checkpoint_every and n % checkpoint_every == 0:
            go, progress, novel = checkpoint(run, st, allowed, clock)
            log(f"checkpoint c{n}: progress {progress}, new route {novel}, focus {st['focus']}, exhausted {sorted(st['exhausted'])}")
            if not go:
                park(run, st, "checkpoint_no_progress", n, checkpoint_every, f"checkpoint c{n}: no new verified progress and no new route since the previous checkpoint")
                return finish("parked", "PARKED_CHECKPOINT")
            save(sp, st)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--run-type", default="recreation", choices=("recreation", "reassembly"))
    ap.add_argument("--stamp", default=time.strftime("%Y%m%d-%H%M%S"), help="same stamp = resume the same run")
    ap.add_argument("--hot", default="D:/hive-work/tasks")
    ap.add_argument("--store", default="D:/hive-work/store-p3")
    ap.add_argument("--packet", default=None)
    ap.add_argument("--deadline-s", type=int, default=1200)
    ap.add_argument("--policy", default="fixed", choices=("fixed", "adaptive"), help="adaptive: reroute focus after 2 identical failures, checkpoint every N invocations, 30 invocations, stall cap = round cap")
    ap.add_argument("--checkpoint-every", type=int, default=10)
    ap.add_argument("--max-invocations", type=int, default=None, help="default 150 (fixed) / 30 (adaptive)")
    ap.add_argument("--max-wall-s", type=int, default=CAPS["wall_clock_s"])
    ap.add_argument("--max-stall", type=int, default=None, help="default 8 (fixed) / the round cap (adaptive)")
    a = ap.parse_args(argv)
    inv = a.max_invocations if a.max_invocations is not None else (30 if a.policy == "adaptive" else CAPS["invocations"])
    stall = a.max_stall if a.max_stall is not None else (inv if a.policy == "adaptive" else CAPS["stall_iterations"])
    os.environ.pop("HIVE_RESOURCE_FIXTURE", None)
    os.environ.setdefault("HIVE_LMSTUDIO_SDK_ROOT", SDK_ROOT)
    packet = Path(a.packet) if a.packet else PROJECTS / a.project / "packet"
    run = Path(a.hot) / f"{a.project}-{a.run_type}-{a.stamp}"
    store = ensure_store(a.store)

    def log(msg):
        line = f"{iso()} {msg}"
        print(line, flush=True)
        if (run / "run.log").parent.is_dir():
            with open(run / "run.log", "a", encoding="utf-8") as f:
                f.write(line + "\n")

    st = run_project(a.project, a.run_type, run, packet, real_route_factory(run, store),
                     caps={"invocations": inv, "wall_clock_s": a.max_wall_s, "stall_iterations": stall}, deadline_s=a.deadline_s, store=store, policy=a.policy, checkpoint_every=a.checkpoint_every,
                     reference=PROJECTS / a.project / "reference" / "run", log=log, recover=lambda lg: recover_holds(store, lg))
    log(f"final state {st['state']}: best {len(st['best_passed'])} tests, {st['invocations']} invocations")
    return {"passed": 0, "parked": 3, "failed": 2}.get(st["state"], 1)


if __name__ == "__main__":
    sys.exit(main())
