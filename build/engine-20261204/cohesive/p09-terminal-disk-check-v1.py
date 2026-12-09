"""Independent whole-flow check: terminal synchronous source failures must not leave the job's disk hold UNCERTAIN.

Usage: python -B -X utf8 p09-terminal-disk-check-v1.py WORKSPACE SCRATCH_ROOT
           [--hold-store STORE --root-hold RID]   (standalone: own admission before any temp/log/mkdir)
           [--expect-sha256 HEX]                  (refuse to run if this file's bytes differ)
           [--acceptance FILE]                    (record dependency drift against the frozen acceptance)

It imports WORKSPACE/src, then drives the real source_workflow.run_job (submit -> _run_claimed -> _drive) against a real
throw-away git repo, real git/check subprocesses, a fixture Store and a loopback stub model. Nothing external is called.
The verdict reads the actual disk reservation record the flow leaves behind; no source constant is mirrored.

Groups:
  target     completed deterministic failures (model rejection, edit rejection, failed check, completed git failure)
             -> the hold must be RELEASED with outcome "error" (no writer can remain).
  retention  paths that already worked -> unchanged (success=ok, repairable/blocked=error).
  unknown    failures where a writer may remain (unclassified model/native exception, native harness exception,
             needs-reconciliation, fenced late writer, timed-out subprocess) -> hold stays UNCERTAIN/unknown.
Exit 0 = every case passed, 1 = a case failed, 2 = infrastructure/binding problem (no verdict), 4 = hold release failed.
This file is frozen before any candidate exists; the candidate author may not edit it.
"""
import argparse
import contextlib
import hashlib
import json
import os
import platform
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "openai/gpt-oss-20b"
SCHEMA = "p09-terminal-disk-check-v1"
SCRATCH_BYTES = 128 << 20
STORE_BYTES = 16 << 20


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Stub:
    """Loopback OpenAI-style endpoint that replays a fixed reply list. Bound to 127.0.0.1 only."""
    def __init__(self, replies, delay=0.0):
        self.replies, self.delay, self.calls = list(replies), delay, 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _send(self, obj):
                b = json.dumps(obj).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers()
                try: self.wfile.write(b)
                except OSError: pass
            def do_GET(self): self._send({"data": [{"id": MODEL}]})
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0))); outer.calls += 1
                time.sleep(outer.delay)
                txt = outer.replies.pop(0) if outer.replies else "{}"
                self._send({"model": MODEL, "choices": [{"message": {"content": txt}, "finish_reason": "stop"}],
                            "usage": {"prompt_tokens": 700, "completion_tokens": 90}})
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown(); self.srv.server_close()


def edit(find, rep, f="app.txt"):
    return json.dumps({"edits": [{"file": f, "find": find, "replace": rep}]})


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()


def build(SW, d, *, base_patch_text=None, harness=None, allowed="app.txt", call_timeout=5, behavior="title = New"):
    """Real git repo + contract in case dir d -> (store_dir, contract, repo)."""
    repo = d / "repo"; repo.mkdir()
    git(repo, "init", "-q"); git(repo, "config", "core.autocrlf", "false")
    git(repo, "config", "user.email", "fixture@local.invalid"); git(repo, "config", "user.name", "terminal disk fixture")
    (repo / "app.txt").write_bytes(b"title = Old\nline2\nline3\n"); (repo / "other.txt").write_bytes(b"keep\n")
    git(repo, "add", "."); git(repo, "commit", "-qm", "frozen terminal-disk fixture")
    c = {"schema": SW.SCHEMA, "objective": "Rename the title to New", "source_group": "p09-terminal-disk-fixture",
         "repository": {"path": str(repo), "revision": git(repo, "rev-parse", "HEAD")},
         "allowed_files": [allowed], "constraints": ["keep line2"], "regions": [{"file": "app.txt", "start": 1, "end": 3}],
         "behavior": [{"id": "renamed", "kind": "regex", "file": "app.txt", "pattern": behavior}],
         "checks": [{"name": "assert-title", "argv": [sys.executable, "-B", "-c",
                                                      "import sys;sys.exit(0 if 'title = New' in open('app.txt').read().splitlines() else 1)"],
                     "cwd": ".", "timeout_s": 60}],
         "workdir_root": str(d / "jobs"), "artifacts": {"how_to_run": "n/a"},
         "limits": {"in": 4096, "out": 2048, "max_repairs": 2, "call_timeout_s": call_timeout}}
    if base_patch_text is not None:
        pf = d / "base.patch"; pf.write_bytes(base_patch_text.encode())
        c["base_patch"] = {"path": str(pf), "sha256": sha(pf.read_bytes())}
    if harness:
        c["harness"] = harness
    return d / "store", c, repo


NON_APPLYING = "--- a/app.txt\n+++ b/app.txt\n@@ -1,3 +1,3 @@\n-this line is not in the repository\n+x\n line2\n line3\n"


# ---------------------------------------------------------------- controlled seams (each restores on exit)
@contextlib.contextmanager
def seam_source_call(M, replacement):
    orig = M.source_call
    M.source_call = lambda *a, **k: replacement(orig, *a, **k)
    try: yield
    finally: M.source_call = orig


@contextlib.contextmanager
def seam_git_apply_timeout():
    orig = subprocess.run

    def run(argv, *a, **k):
        if isinstance(argv, (list, tuple)) and argv and argv[0] == "git" and "apply" in argv:
            raise subprocess.TimeoutExpired(argv, 60)
        return orig(argv, *a, **k)
    subprocess.run = run
    try: yield
    finally: subprocess.run = orig


@contextlib.contextmanager
def seam_harness(SW, module):
    orig = SW._harness_module
    SW._harness_module = lambda: module
    try: yield
    finally: SW._harness_module = orig


class NativeTurnFails:
    """Stands in for a native harness whose turn raised after dispatch: whether its child still runs is unknown."""
    @staticmethod
    def propose(s, req): raise TimeoutError("native turn deadline exceeded; the harness child may still be running")
    @staticmethod
    def recover(s, ident): return None


def corrupt_blob(repo):
    """Delete one file's blob object: the revision still resolves, but git archive cannot complete (non-zero exit)."""
    t = git(repo, "rev-parse", "HEAD:other.txt")
    p = Path(repo) / ".git" / "objects" / t[:2] / t[2:]
    if not p.is_file(): raise RuntimeError("fixture needs a loose blob object")
    os.chmod(p, 0o666); p.unlink()


# ---------------------------------------------------------------- cases
def cases(SW, M, Store, ctx):
    """Each case: id, group, build kwargs, replies, expected job states, expected hold (state, outcome), seam, extra assertions."""
    def kinds(j, names):
        out = []
        for n in names:
            r = (j["steps"].get(n) or {}).get("receipt") or {}
            out.append((r.get("diagnostic") or {}).get("kind"))
        return out

    def x_reply_exhaustion(j, o):
        p = []
        if o["calls"] != 3: p.append(f"expected 3 model calls, saw {o['calls']}")
        if kinds(j, ["apply#1", "apply#2", "apply#3"]) != ["MODEL_REPLY"] * 3: p.append(f"attempt diagnostics {kinds(j, ['apply#1', 'apply#2', 'apply#3'])}")
        if "no verified change" not in str((j.get("blocker") or {}).get("reason")): p.append("failure reason lost the exhausted-attempts diagnostic")
        return p

    def x_mixed(j, o):
        p = []
        got = [kinds(j, ["apply#1"])[0], kinds(j, ["check#2"])[0], kinds(j, ["apply#3"])[0]]
        if got != ["EDIT_REJECTED", "CHECK_FAILED", "NO_CHANGE"]: p.append(f"attempt diagnostics {got}")
        if o["calls"] != 3: p.append(f"expected 3 model calls, saw {o['calls']}")
        if "no verified change" not in str((j.get("blocker") or {}).get("reason")): p.append("failure reason lost the exhausted-attempts diagnostic")
        return p

    def x_prepare_git(j, o):
        p = []
        pr = j["steps"].get("prepare") or {}
        if pr.get("state") not in ("FAILED", "FAILED_RETRYABLE"): p.append(f"prepare step is {pr.get('state')}")
        if o["calls"] != 0: p.append("model was called before preparation completed")
        if not str((j.get("blocker") or {}).get("reason")).strip(): p.append("failure reason is empty")
        return p

    def x_success(j, o):
        return [] if j.get("outcome") == "VERIFIED" else [f"outcome {j.get('outcome')}"]

    def x_blocked_model(j, o):
        k = (j.get("blocker") or {}).get("kind")
        return [] if k == "model-timeout" else [f"blocker kind {k}"]

    def x_late_writer(j, o):
        lz = j.get("lease") or {}
        p = []
        if lz.get("owner") != "checker-takeover": p.append(f"late writer disturbed the newer owner's lease: {lz.get('owner')}")
        if j["state"] in ("FAILED", "DELIVERED"): p.append(f"late writer parked the job {j['state']}")
        return p

    def takeover(orig, s, out_dir, messages, op, *a, **k):
        jid = op.split(":")[0]
        def f(x): x["lease"] = dict(x["lease"], owner="checker-takeover", generation=x["lease"]["generation"] + 1)
        s.commit_record(SW.JOB + jid, fence=None, event_id=uuid.uuid4().hex, event_type="checker.takeover", mutate=f)
        return orig(s, out_dir, messages, op, *a, **k)

    def boom(orig, *a, **k): raise RuntimeError("unclassified model-client failure after the request was dispatched")
    def reconcile(orig, *a, **k): raise SW.NeedsReconciliation("the model call may have been sent and no reply was recovered", "inspect then reconcile")

    A = "app.txt"
    return [
        dict(id="T1-model-rejection-exhaustion", group="target", replies=["no json here"] * 3, jobs=("FAILED",), hold=("RELEASED", "error"), extra=x_reply_exhaustion),
        dict(id="T2-edit-rejection-failed-check-no-change", group="target",
             replies=[edit("no such text", "x"), edit("title = Old", "title = Newer"), edit("title = Newer", "title = Newer")],
             jobs=("FAILED",), hold=("RELEASED", "error"), extra=x_mixed),
        dict(id="T3-prepare-completed-git-apply-failure", group="target", kw=dict(base_patch_text=NON_APPLYING), jobs=("FAILED", "PREPARATION_REPAIRABLE"),
             hold=("RELEASED", "error"), extra=x_prepare_git),
        dict(id="T4-prepare-completed-git-archive-failure", group="target", pre=corrupt_blob, jobs=("FAILED", "PREPARATION_REPAIRABLE"),
             hold=("RELEASED", "error"), extra=x_prepare_git),
        dict(id="R1-success-release-ok", group="retention", replies=[edit("title = Old", "title = New")], jobs=("DELIVERED",), hold=("RELEASED", "ok"), extra=x_success),
        dict(id="R2-preparation-repairable-release-error", group="retention", kw=dict(allowed="missing.txt"), jobs=("PREPARATION_REPAIRABLE",), hold=("RELEASED", "error")),
        dict(id="R3-model-timeout-blocked-release-error", group="retention", replies=[edit("title = Old", "title = New")], delay=3, kw=dict(call_timeout=1),
             jobs=("BLOCKED",), hold=("RELEASED", "error"), extra=x_blocked_model),
        dict(id="U1-unclassified-model-exception-stays-uncertain", group="unknown", seam=lambda: seam_source_call(M, boom), jobs=("FAILED",), hold=("UNCERTAIN", "unknown")),
        dict(id="U2-native-harness-exception-stays-uncertain", group="unknown",
             kw=dict(harness={"route": "t3-claude", "model": "claude-sonnet-5-5", "context_length": 32768, "max_out": 4096, "sdk_root": "C:/hive-tools",
                              "state_root": "{case}/harness", "timeout_s": 1800, "call_timeout_s": 180}),
             seam=lambda: seam_harness(SW, NativeTurnFails), jobs=("FAILED",), hold=("UNCERTAIN", "unknown")),
        dict(id="U3-needs-reconciliation-stays-uncertain", group="unknown", seam=lambda: seam_source_call(M, reconcile), jobs=("NEEDS_RECONCILIATION",), hold=("UNCERTAIN", "unknown")),
        dict(id="U4-fenced-late-writer-stays-uncertain", group="unknown", replies=[edit("title = Old", "title = New")], seam=lambda: seam_source_call(M, takeover),
             jobs=("RUNNING", "PAUSED"), hold=("UNCERTAIN", "unknown"), extra=x_late_writer),
        dict(id="U5-prepare-subprocess-timeout-stays-uncertain", group="unknown", kw=dict(base_patch_text=NON_APPLYING), seam=seam_git_apply_timeout,
             jobs=("FAILED",), hold=("UNCERTAIN", "unknown")),
        # Not gated: a completed read-only behaviour evaluation also leaves no writer, but the root's target does not require it. Observed for the report only.
        dict(id="I1-behavior-evidence-failure-observed", group="info", gate=False, replies=[edit("title = Old", "title = New")], kw=dict(behavior="title = Newest"),
             jobs=("FAILED",), hold=("RELEASED", "error")),
    ]


def run_case(SW, M, DA, Store, spec, scratch):
    d = scratch / spec["id"]; d.mkdir()
    res = {"id": spec["id"], "group": spec["group"], "expected": {"job_states": list(spec["jobs"]), "hold": list(spec["hold"])}, "passed": False, "infra": False, "problems": [], "observed": {}}
    stub = Stub(spec.get("replies", []), delay=spec.get("delay", 0.0))
    try:
        kw = dict(spec.get("kw") or {})
        if kw.get("harness"):
            kw["harness"] = dict(kw["harness"], state_root=kw["harness"]["state_root"].replace("{case}", str(d).replace("\\", "/")))
        store, c, repo = build(SW, d, **kw)
        if spec.get("pre"): spec["pre"](repo)
        seam = spec["seam"]() if spec.get("seam") else contextlib.nullcontext()
        with seam:
            jid = SW.submit(store, c)["job_id"]
            SW.run_job(store, jid, stub_endpoint=stub.url)
        s = Store(store)
        try:
            j = s.get(SW.JOB + jid); rid = j.get("disk_lease"); h = s.get(DA.REC + rid) if rid else None
            active = [r for r in s.get(DA.IDX, []) if (s.get(DA.REC + r) or {}).get("state") in DA.ACTIVE]
        finally: s.close()
        blocker = j.get("blocker") or {}
        res["observed"] = {"job_state": j["state"], "job_outcome": j.get("outcome"), "blocker_kind": blocker.get("kind"), "reason": str(blocker.get("reason"))[:240],
                           "model_calls": stub.calls, "disk_lease": rid, "hold": None if h is None else {"state": h["state"], "outcome": h.get("outcome"), "uncertain": h.get("uncertain"), "bytes": sum(x["bytes"] for x in h["demands"])},
                           "active_holds_in_fixture_store": active, "step_states": {k: v["state"] for k, v in j["steps"].items()}}
        if j["state"] == "BLOCKED" and blocker.get("kind") == "disk" and "disk" not in str(spec["jobs"]):
            res["infra"] = True; res["problems"].append("INFRA: disk admission refused the fixture job: " + str(blocker.get("reason"))[:200]); return res
        if rid is None or h is None:
            res["problems"].append("no disk reservation was recorded for the job"); return res
        if j["state"] not in spec["jobs"]: res["problems"].append(f"job state {j['state']}, expected one of {list(spec['jobs'])}")
        if (h["state"], h.get("outcome")) != tuple(spec["hold"]): res["problems"].append(f"disk hold is {h['state']}/{h.get('outcome')}, expected {spec['hold'][0]}/{spec['hold'][1]}")
        if spec["hold"][0] == "RELEASED" and active: res["problems"].append(f"active holds remain in the job's accounting store: {active}")
        if spec["hold"][0] == "UNCERTAIN":
            if rid not in active: res["problems"].append("uncertain hold is not active in the accounting index")
            dem = [{"path": x["path"], "bytes": x["bytes"], "kind": x["kind"], "observe_growth": x.get("observe_growth", True)} for x in h["demands"]]
            try:
                DA.reserve(store, f"{jid}:disk", dem, fixture=True); res["problems"].append("an uncertain hold did not refuse re-admission of the same operation")
            except DA.DiskRefused as e:
                if "uncertain" not in str(e): res["problems"].append("re-admission refusal does not name the uncertain hold: " + str(e)[:160])
        if spec.get("extra"): res["problems"] += spec["extra"](j, {"calls": stub.calls})
        return res
    except Exception as e:
        res["infra"] = True; res["problems"].append(f"INFRA: {type(e).__name__}: {str(e)[:300]}"); return res
    finally:
        stub.close()
        if spec.get("gate", True) is False and not res["infra"]: res["notes"], res["problems"] = res["problems"], []   # observed, never gating
        res["passed"] = not res["problems"]


def file_manifest(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts: out[p.relative_to(root).as_posix()] = sha(p.read_bytes())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workspace"); ap.add_argument("scratch")
    ap.add_argument("--hold-store"); ap.add_argument("--root-hold")
    ap.add_argument("--expect-sha256"); ap.add_argument("--acceptance")
    a = ap.parse_args()
    me = Path(__file__).resolve(); mine = sha(me.read_bytes())
    if a.expect_sha256 and a.expect_sha256.lower() != mine:
        print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": "checker bytes differ from the frozen sha256", "checker_sha256": mine})); return 2
    ws = Path(a.workspace).resolve()
    sys.path.insert(0, str(ws / "src"))
    from hive import disk_admission as DA, executable_skills as ES, m2_model as M, source_workflow as SW
    from hive.storage import Store, _start_token
    if Path(SW.__file__).resolve() != ws / "src" / "hive" / "source_workflow.py":
        print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": f"imported {SW.__file__}, not the workspace"})); return 2
    src_before = file_manifest(ws / "src")
    hold = None
    if a.hold_store:   # own admission BEFORE any temp/log/mkdir; the root hold must be live
        ro = ES.ReadOnlyStore(a.hold_store)
        try: root = ro.get(DA.REC + a.root_hold) if a.root_hold else None
        finally: ro.close()
        if not root or root["state"] != "RESERVED" or _start_token(root["pid"]) != root["token"]:
            print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": "root hold is not RESERVED with a live start token"})); return 2
        scratch_root = Path(a.scratch)
        hold = DA.reserve(a.hold_store, "p09-terminal-disk-check-" + uuid.uuid4().hex[:8],
                          [{"path": str(scratch_root), "bytes": SCRATCH_BYTES, "kind": "output", "observe_growth": True},
                           {"path": str(a.hold_store), "bytes": STORE_BYTES, "kind": "output", "observe_growth": False}])
        if hold.get("reused"): print(json.dumps({"schema": SCHEMA, "passed": False, "infra": True, "error": "unexpected reused admission"})); return 2
    outcome, code = "error", 2
    try:
        scratch = Path(a.scratch).resolve() / ("check-" + uuid.uuid4().hex[:8]); scratch.mkdir(parents=True)
        for k in ("TEMP", "TMP", "TMPDIR"): os.environ[k] = str(scratch)   # stray temp files stay inside the admitted scratch
        results = [run_case(SW, M, DA, Store, spec, scratch) for spec in cases(SW, M, Store, None)]
        src_after = file_manifest(ws / "src")
        deps = {}
        for name, mod in sorted(sys.modules.items()):
            f = getattr(mod, "__file__", None)
            if name.startswith("hive") and f and Path(f).resolve().is_relative_to(ws / "src") and name != "hive.source_workflow":
                deps[Path(f).resolve().relative_to(ws).as_posix()] = sha(Path(f).read_bytes())
        drift, bound = [], None
        if a.acceptance:
            fz = json.loads(Path(a.acceptance).read_bytes()).get("dependency_modules", {})
            drift = sorted(k for k in set(fz) & set(deps) if fz[k] != deps[k]) + sorted("missing:" + k for k in set(fz) - set(deps))
            bound = {"checker_sha256_matches": True, "dependency_drift": drift}
        by = {g: [r["passed"] for r in results if r["group"] == g] for g in ("target", "retention", "unknown")}
        infra = any(r["infra"] for r in results)
        git_v = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip()
        report = {"schema": SCHEMA, "workspace": str(ws), "candidate_source_sha256": sha((ws / "src/hive/source_workflow.py").read_bytes()),
                  "checker_sha256": mine, "scratch": str(scratch), "platform": sys.platform, "python": sys.version.split()[0], "git": git_v,
                  "requirements": {"stdlib_only": True, "workspace_hive_modules": len(deps), "pytest": False},
                  "dependency_modules": deps, "acceptance_binding": bound, "workspace_src_unchanged_by_check": src_before == src_after,
                  "classification": "controlled_fixture_from_real_operational_defect", "independent_dataset_holdout": False,
                  "groups": {g: {"passed": sum(v), "total": len(v)} for g, v in by.items()}, "cases": results,
                  "infra": infra, "passed": (not infra) and all(r["passed"] for r in results) and src_before == src_after,
                  "own_admission": None if hold is None else {"rid": hold["rid"], "op_key": hold["op_key"], "pid": hold["pid"], "token": hold["token"]}}
        print(json.dumps(report, indent=2), flush=True)   # stdout is produced while the admission is still held
        outcome, code = "ok", (2 if infra else 0 if report["passed"] else 1)
    except BaseException as e:
        outcome = "error" if isinstance(e, Exception) else "unknown"   # every child here is synchronous and already reaped; an interrupt is not proven so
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
