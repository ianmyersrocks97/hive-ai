"""Source workflow: real git repo, real isolated snapshot, real check commands; only the model endpoint is a loopback stub (no LM Studio, no spend)."""
import json, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from hive import resource_leases as RL
from hive import source_workflow as SW
from hive.storage import Store

MODEL = "openai/gpt-oss-20b"


class Stub:
    def __init__(self, replies, delay=0.0):
        self.replies, self.delay, self.calls = list(replies), delay, 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _send(self, obj):
                b = json.dumps(obj).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers()
                try: self.wfile.write(b)
                except OSError: pass
            def do_GET(self): self._send({"data": [{"id": MODEL}]})
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0))); outer.calls += 1
                time.sleep(outer.delay)
                txt = outer.replies.pop(0) if outer.replies else "{}"
                self._send({"model": MODEL, "choices": [{"message": {"content": txt}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 700, "completion_tokens": 90}})
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H); self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self): self.srv.shutdown()


def edit(find, rep, f="app.txt"): return json.dumps({"edits": [{"file": f, "find": find, "replace": rep}]})


@pytest.fixture
def env(tmp_path): return make(tmp_path)


def make(tmp_path, nl="\n"):
    repo = tmp_path / "repo"; repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (repo / "app.txt").write_text("title = Old\nline2\nline3\n", encoding="utf-8"); (repo / "other.txt").write_text("keep\n", encoding="utf-8")
    g("add", "."); g("commit", "-qm", "init")
    rev = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    store = tmp_path / "store"
    contract = {"schema": SW.SCHEMA, "objective": "Rename the title to New", "source_group": "test-layout", "repository": {"path": str(repo), "revision": rev},
                "allowed_files": ["app.txt"], "constraints": ["keep line2"], "regions": [{"file": "app.txt", "start": 1, "end": 3}],
                "behavior": [{"id": "renamed", "kind": "regex", "file": "app.txt", "pattern": "title = New"}, {"id": "old-gone", "kind": "absent", "file": "app.txt", "pattern": "title = Old"}],
                "checks": [{"name": "assert-title", "argv": [sys.executable, "-c", "import sys;sys.exit(0 if 'title = New' in open('app.txt').read().splitlines() else 1)"], "cwd": ".", "timeout_s": 60}],
                "workdir_root": str(tmp_path / "jobs"), "artifacts": {"how_to_run": "n/a"}, "limits": {"in": 4096, "out": 2048, "max_repairs": 2, "call_timeout_s": 5}}
    return store, contract, tmp_path


def run(store, contract, stub, **kw):
    j = SW.submit(store, contract)
    return SW.run_job(store, j["job_id"], stub_endpoint=stub.url, **kw)


def test_delivers_verified_patch_with_receipts_and_episode(env):
    store, contract, tmp = env
    stub = Stub([edit("title = Old", "title = New")])
    try: j = run(store, contract, stub)
    finally: stub.close()
    assert j["state"] == "DELIVERED" and j["outcome"] == "VERIFIED", j["blocker"]
    dv = tmp / "jobs" / j["job_id"] / "deliver"
    assert "title = New" in (dv / "final" / "app.txt").read_text() and (dv / "change.patch").read_text().startswith("--- a/app.txt")
    assert (dv / "rollback.patch").exists() and (dv / "README.md").exists() and (dv / "manifest.json").exists()
    s = Store(store); ev = s.read_artifact(j["artifact_refs"]["evidence_ref"]); ep = s.get(SW.EPI + j["job_id"]); s.close()
    assert ev["patch_applies_to_pristine"] and ev["rollback_restores_original"] and ev["changed_files"] == ["app.txt"]
    assert ep["outcome"] == "VERIFIED" and ep["allowed_files"] == ["app.txt"] and ep["resource_usage"]["calls"] == 1
    assert all(j["steps"][k]["state"] == "DONE" and j["steps"][k]["op_key"] for k in j["steps"])
    st = RL.status(store)
    assert st["settled"]["in"] == 700 and st["settled"]["out"] == 90 and st["reserved"]["in"] == 0
    assert SW.submit(store, contract)["job_id"] == j["job_id"] and len(SW.list_jobs(store)) == 1   # same contract: no duplicate job
    assert SW.run_job(store, j["job_id"])["state"] == "DELIVERED"                                  # a finished job is never re-run
    assert SW.rollback(store, j["job_id"], "test rollback")["state"] == "ROLLED_BACK"


def test_repair_after_failed_check_uses_diagnostic_and_same_job(env):
    store, contract, _ = env
    stub = Stub([edit("title = Old", "title = Newer"), edit("title = Newer", "title = New")])
    try: j = run(store, contract, stub)
    finally: stub.close()
    assert j["state"] == "DELIVERED" and stub.calls == 2 and j["steps"]["check#1"]["receipt"]["passed"] is False and j["steps"]["check#2"]["receipt"]["passed"]
    pk = Store(store).read_artifact(j["steps"]["packet#2"]["receipt"]["packet_ref"])["messages"][1]["content"]
    assert "LAST DIAGNOSTIC" in pk and "assert-title" in pk


def test_oversize_missing_and_bad_edit_are_precise_not_model_failures(env):
    store, contract, _ = env
    big = dict(contract, objective="x " * 9000)
    stub = Stub([])
    try:
        j = run(store, big, stub)
        assert j["state"] == "PREPARATION_REPAIRABLE" and "over the 4096" in j["blocker"]["reason"] and stub.calls == 0 and j["blocker"]["items"] and "narrow the contract" in j["next_action"]
        miss = dict(contract, allowed_files=["app.txt", "nope.txt"])
        j2 = run(store, miss, stub)
        assert j2["state"] == "PREPARATION_REPAIRABLE" and "nope.txt" in j2["blocker"]["reason"] and stub.calls == 0
        stub.replies += [edit("no such text", "x"), edit("title = Old", "title = New", f="other.txt"), edit("title = Old", "title = New")]
        j3 = run(store, contract, stub)
        assert j3["state"] == "DELIVERED" and stub.calls == 3          # two rejected edits (not found / outside the boundary) then success, one job
    finally: stub.close()


def test_model_timeout_and_tool_missing_block_with_next_action(env):
    store, contract, _ = env
    stub = Stub([edit("title = Old", "title = New")], delay=3)
    c = dict(contract, limits=dict(contract["limits"], call_timeout_s=1))
    try:
        j = run(store, c, stub)
        assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "model-timeout" and "LM Studio" in j["next_action"]
        st = RL.status(store)
        assert st["reserved"]["in"] == 0 and st["settled"]["calls"] == 1 and st["settled"]["out"] == 2048   # timeout is charged at the worst case, nothing left reserved
    finally: stub.close()
    tm = dict(contract, checks=[{"name": "nothing", "argv": ["definitely-not-a-binary-xyz"], "timeout_s": 5}])
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j2 = run(store, tm, stub)
        assert j2["state"] == "PREPARATION_REPAIRABLE" and "definitely-not-a-binary-xyz" in j2["blocker"]["reason"]
    finally: stub.close()


def test_fresh_process_resumes_completed_steps_and_reconciles_interrupted_apply(env):
    store, contract, tmp = env
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = SW.submit(store, contract)
        p = SW.run_job(store, j["job_id"], stub_endpoint=stub.url, until="check#1")
        assert p["state"] == "PAUSED" and p["steps"]["apply#1"]["state"] == "DONE" and "check#1" not in p["steps"]
        calls = stub.calls
        # simulate a crash inside check#1: the step is STARTED with no receipt; checks are re-runnable so a fresh process runs it again
        s = Store(store); jj = s.get(SW.JOB + j["job_id"]); jj["steps"]["check#1"] = {"op_key": "x", "state": "STARTED", "tries": 1}; jj["state"] = "RUNNING"; jj["lease"].update(owner="dead", pid=2**22 - 1, token="none"); s.set(SW.JOB + j["job_id"], jj); s.close()
        done = SW.run_job(store, j["job_id"], stub_endpoint=stub.url)
        assert done["state"] == "DELIVERED" and stub.calls == calls                      # no second model call, no second lease
        assert done["steps"]["propose#1"]["op_key"] == p["steps"]["propose#1"]["op_key"] and RL.status(store)["settled"]["calls"] == 1
        assert done["steps"]["check#1"]["tries"] == 2
    finally: stub.close()


def test_interrupted_apply_with_unknown_state_needs_reconciliation(env):
    store, contract, tmp = env
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = SW.submit(store, contract)
        SW.run_job(store, j["job_id"], stub_endpoint=stub.url, until="apply#1")
        jd = tmp / "jobs" / j["job_id"]
        (jd / "work" / "app.txt").write_text("title = Half\n")                             # neither the planned pre- nor post-state
        s = Store(store); jj = s.get(SW.JOB + j["job_id"])
        jj["steps"]["apply#1"] = {"op_key": "y", "state": "STARTED", "tries": 1, "planned": {"pre": {"app.txt": "0" * 64}, "post": {"app.txt": "1" * 64}}}; jj["state"] = "QUEUED"; s.set(SW.JOB + j["job_id"], jj); s.close()
        out = SW.run_job(store, j["job_id"], stub_endpoint=stub.url)
        assert out["state"] == "NEEDS_RECONCILIATION" and "restore" in out["next_action"]
        assert SW.reconcile_step(store, j["job_id"], "apply#1", "redo")["state"] == "QUEUED"
    finally: stub.close()


def test_resource_gate_blocks_before_any_model_call(env):
    store, contract, _ = env
    RL.ensure_amendment(store)
    s = Store(store); u = s.get(RL.FX.USAGE); u["settled"]["active_s"] = 900; s.set(RL.FX.USAGE, u); s.close()   # calibration seconds spent
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = run(store, contract, stub)
        assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "resource" and stub.calls == 0 and "grant" in j["next_action"]
    finally: stub.close()


def test_crlf_source_keeps_its_line_endings_and_the_patch_applies(tmp_path):
    store, contract, tmp = make(tmp_path, nl="\r\n")
    stub = Stub([edit("title = Old", "title = New")])
    try: j = run(store, contract, stub)
    finally: stub.close()
    assert j["state"] == "DELIVERED", j["blocker"]
    fin = (tmp / "jobs" / j["job_id"] / "deliver" / "final" / "app.txt").read_bytes()
    assert fin == b"title = New\r\nline2\r\nline3\r\n"


def test_skill_reuse_dispatches_the_same_executor_with_a_current_contract(env):
    """Learning lane integration: a delivered job is captured as a skill; execute_skill dispatches create_job/run_job with the CURRENT spec (no patch replay)."""
    from hive import executable_skills as ES
    store, contract, tmp = env
    stub = Stub([edit("title = Old", "title = New"), edit("title = Old", "title = New")])
    try:
        j = run(store, contract, stub)
        assert j["state"] == "DELIVERED" and j["capture"]["state"] == "CAPTURED" and j["episode"]["outcome"] == "VERIFIED"
        sid = j["capture"]["skill_id"]
        spec = {"objective": "Rename the title to New in app.txt", "repository": contract["repository"]["path"], "allowed_files": ["app.txt"], "source_revision": contract["repository"]["revision"],
                "source_group": "test-layout", "operation_key": "reuse-1"}
        got = ES.retrieve_skills(store, spec, limit=3)
        assert got and got[0]["skill_id"] == sid
        def dispatch(store_root, sp):
            jid = SW.create_job(store_root, dict(sp, workdir_root=str(tmp / "jobs2")))
            return jid, SW.run_job(store_root, jid, stub_endpoint=stub.url)
        r = ES.execute_skill(store, sid, spec, dispatch=dispatch)
        assert r["state"] == "VERIFIED" and r["capture"]["state"] == "EVIDENCE_ADDED" and r["grounded"] is False   # a loopback stub is synthetic data (learning lane), never grounded; attributed to the skill by the caller, not double-captured
        j2 = SW.get_job(store, r["job_id"])
        assert j2["skills"]["invoked"] == sid and j2["capture"]["state"] == "left to execute_skill" and j2["steps"]["prepare"]["receipt"]["revision"] == j["steps"]["prepare"]["receipt"]["revision"]
        pk = Store(store).read_artifact(j2["steps"]["packet#1"]["receipt"]["packet_ref"])["messages"][1]["content"]
        assert "discovered by keyword match" in pk and "title = Old" in pk                                      # regions were rediscovered, not replayed
    finally: stub.close()
