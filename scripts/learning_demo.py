"""B-lane end-to-end demonstration on a NEW, uniquely named FIXTURE store (never c5d, never an existing directory): real git repos, real check commands, real source workflow, fixture
resource accounting on that store, real fresh processes. EVERY model call is a loopback stub (labelled `stub`, booked as fixture usage); no live model is ever called, so nothing
here touches the campaign envelope, and every record is `fixture` data that cannot qualify as campaign work. The script never deletes anything: it refuses a populated path.
Writes build/function-first/receipts/B2_learning_demo_fixture.json (the earlier B_learning_demo.json is history and is left as it was).
Usage: python scripts/learning_demo.py [--store NEW_EMPTY_DIR_WITH_'fixture'_IN_ITS_NAME]"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["HIVE_RESOURCE_FIXTURE"] = "1"  # all accounting on the demo's own store; a live (canonical) lease is impossible from this process or its children
from hive import executable_skills as ES  # noqa: E402
from hive import maintenance as MT  # noqa: E402
from hive import resource_leases as RL  # noqa: E402
from hive import skill_specialist as SS  # noqa: E402
from hive import source_workflow as SW  # noqa: E402
from hive.storage import Store  # noqa: E402

MODEL = "openai/gpt-oss-20b"
FRESH = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hive import executable_skills as E
store, c = sys.argv[2], json.loads(sys.argv[3])
ready = E.retrieve_skills(store, c, limit=3)
out = E.execute_skill(store, ready[0]["skill_id"], dict(c, _stub_endpoint=sys.argv[4]))
print(json.dumps({"pid_note": "fresh interpreter", "retrieved": [r["skill_id"] for r in ready], "state": out["state"], "job": out.get("job_id"), "skill": out["skill_id"], "shadow": ready[0].get("shadow")}))
"""


class Stub:
    def __init__(self):
        self.replies, outer = [], self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _send(self, obj):
                b = json.dumps(obj).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers()
                self.wfile.write(b)

            def do_GET(self): self._send({"data": [{"id": MODEL}]})

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8", "replace")
                self._send({"model": MODEL, "choices": [{"message": {"content": outer.replies.pop(0) if outer.replies else outer.smart(body)}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 150, "completion_tokens": 30}})
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @staticmethod
    def smart(body):
        """Unscripted calls (verification re-runs): a stub editor that does what the objective says. Parses the packet; labelled as a stub in the receipt."""
        import re
        m, o = re.search(r"Rename the title to (\w+)", body), re.search(r"title = (\w+)", body)
        f = re.search(r"(notes\.md|app\.txt)", body)
        return edit(f"title = {o.group(1)}", f"title = {m.group(1)}", f.group(1)) if m and o and f else "{}"

    def close(self): self.srv.shutdown()


def edit(find, rep, f):
    return json.dumps({"edits": [{"file": f, "find": find, "replace": rep}]})


def repo(base, name, fname, old):
    d = base / name
    d.mkdir(parents=True)
    g = lambda *a: subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True)
    g("init", "-q"); g("config", "user.email", "d@d"); g("config", "user.name", "d")
    (d / fname).write_text(f"title = {old}\nline2\nline3\n", encoding="utf-8")
    g("add", "."); g("commit", "-qm", "init")
    return d, subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def contract(base, name, fname, old, new, group, objective):
    d, rev = repo(base, name, fname, old)
    chk = f"import sys;sys.exit(0 if 'title = {new}' in open('{fname}').read().splitlines() else 1)"
    return {"schema": SW.SCHEMA, "objective": objective, "source_group": group, "repository": {"path": str(d), "revision": rev}, "allowed_files": [fname],
            "regions": [{"file": fname, "start": 1, "end": 3}], "behavior": [{"id": "renamed", "kind": "regex", "file": fname, "pattern": f"title = {new}"}],
            "checks": [{"name": "title-check", "argv": [sys.executable, "-c", chk], "cwd": ".", "timeout_s": 60}], "workdir_root": str(base / "jobs"),
            "limits": {"in": 4096, "out": 2048, "max_repairs": 0, "call_timeout_s": 30}}


DEMO_BASE = Path("C:/hive-work/demo")


def pick_store(arg):
    """A new fixture store directory. Never an existing populated path, never the campaign store, never deleted."""
    store = Path(arg) if arg else DEMO_BASE / f"b-learning-fixture-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
    store = store.resolve()
    if "fixture" not in store.name.lower():
        raise SystemExit(f"refusing {store}: a demo store's directory name must contain 'fixture' (so it can never be mistaken for a campaign store)")
    try:
        canon = RL.canonical_root().resolve()
        if store == canon or canon in store.parents or store in canon.parents:
            raise SystemExit(f"refusing {store}: it is, contains or sits inside the canonical campaign store {canon}")
    except RL.Refused:
        pass
    if store.exists() and (not store.is_dir() or any(store.iterdir())):
        raise SystemExit(f"refusing {store}: it already exists and is not empty. This script never deletes; choose a new path.")
    store.mkdir(parents=True, exist_ok=True)
    (store / "FIXTURE_STORE.marker").write_text("HIVE learning demo fixture store: stub model, fixture accounting, not campaign data.\n", encoding="utf-8")
    return store


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default=None)
    store = pick_store(ap.parse_args().store)
    ES.mark_fixture_store(store, "learning_demo: loopback stub model, fixture accounting", note="every record here is demonstration data, never campaign work")
    work = Path(tempfile.mkdtemp(prefix="b-demo-"))
    stub, rcpt = Stub(), {"label": "FIXTURE store: repos/checks are real, EVERY model call is a loopback stub; fixture accounting; not campaign evidence", "store": str(store), "steps": []}
    ES.LOCAL_STUB_ENDPOINT = stub.url
    t0 = time.time()
    try:
        # 1. a normal source job -> verified episode -> skill
        c1 = contract(work, "r0", "app.txt", "Old", "New", "g0", "Rename the title to New")
        stub.replies = [edit("title = Old", "title = New", "app.txt")]
        j1 = SW.run_job(store, SW.submit(store, c1)["job_id"], stub_endpoint=stub.url)
        sid = j1["capture"]["skill_id"]
        rcpt["steps"].append({"step": "captured", "job": j1["job_id"], "outcome": j1["outcome"], "skill": sid, "capture": j1["capture"]["state"]})
        # 2. a fresh process retrieves and invokes the retained procedure on a NEW repo/contract
        c2 = contract(work, "r1", "app.txt", "Old", "Fresh", "g1", "Rename the title to Fresh")
        stub.replies = [edit("title = Old", "title = Fresh", "app.txt")]
        p = subprocess.run([sys.executable, "-I", "-c", FRESH, str(ROOT / "src"), str(store), json.dumps(c2), stub.url], capture_output=True, text=True, timeout=170)
        fresh = json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 else {"error": p.stderr[-400:]}
        jf = SW.get_job(store, fresh["job"]) if fresh.get("job") else {}
        rcpt["steps"].append({"step": "fresh_process_invocation", **fresh, "job_outcome": jf.get("outcome"), "job_skills": jf.get("skills")})
        # 3. more real executions: verified (label 1), executed-but-failing (label 0), justified declines (label 0)
        n_ok = n_bad = n_dec = 0
        for k in range(2, 9):  # verified runs in new source groups
            c = contract(work, f"ok{k}", "app.txt", "Old", f"V{k}", f"g{k % 5}", f"Rename the title to V{k}")
            stub.replies = [edit("title = Old", f"title = V{k}", "app.txt")]
            r = ES.execute_skill(store, sid, dict(c, _stub_endpoint=stub.url)); n_ok += r["state"] == "VERIFIED"
        for k in range(9, 13):  # the skill runs but the project check fails
            c = contract(work, f"bad{k}", "app.txt", "Old", f"B{k}", f"g{k % 5}", f"Rename the title to B{k}")
            stub.replies = [edit("title = Old", "title = Wrong", "app.txt")]
            r = ES.execute_skill(store, sid, dict(c, _stub_endpoint=stub.url)); n_bad += r["state"] == "FAILED"
        for k in range(13, 17):  # the skill declines (different file type): the normal executor does the work; a verified normal episode justifies the decline
            c = contract(work, f"dec{k}", "notes.md", "Draft", f"Final{k}", f"g{k % 5}", f"Rename the title to Final{k}")
            r = ES.execute_skill(store, sid, dict(c, _stub_endpoint=stub.url))
            stub.replies = [edit("title = Draft", f"title = Final{k}", "notes.md")]
            jn = SW.run_job(store, SW.submit(store, dict(c, invoked_skill_id=None))["job_id"], stub_endpoint=stub.url)
            ep = SW.get_job(store, jn["job_id"]).get("episode") or Store(store).get(SW.EPI + jn["job_id"])
            if r["state"] == "DECLINED":
                SS.record_decline_outcome(store, r["inv_id"], ep); n_dec += 1
        rcpt["steps"].append({"step": "executions", "verified_by_skill": n_ok, "failed_by_skill": n_bad, "justified_declines": n_dec})
        # 4. idle maintenance: ONE unit per cycle, lease-gated, status surfaced
        ctx = lambda: {"episodes": [], "queue_waiting": lambda: False, "now": time.time()}
        cycles = []
        for i in range(24):
            out = MT.run_cycle(store, ctx())
            u = out.get("unit") or {}
            cycles.append({"cycle": i, "unit": {k: u.get(k) for k in ("tier", "kind", "id", "did_work", "outcome", "status", "next_action", "detail") if k in u}, "learning_status": out["learning_status"]["status"],
                           "next_action": out["learning_status"]["next_action"]})
            if not u.get("did_work") and out["learning_status"]["status"] in ("NO_NEW_EVIDENCE", "NEEDS_INPUT", "AWAITING_CHECK", "LOCAL_RESOURCE_LIMIT"):
                break
        rcpt["steps"].append({"step": "maintenance_cycles", "cycles": cycles})
        # 4b. leftover development material (fixture: an orphan artifact + a stale temp file, backdated 3 days) -> the idle cycle's cleanup unit quarantines exactly those and writes a receipt
        import os
        s = Store(store)
        orphan = s.put_artifact({"fixture": "orphaned development scratch"})
        s.close()
        tmp = store / "artifacts" / "dead.tmp"
        tmp.write_text("x", encoding="utf-8")
        old = time.time() - 3 * 86400
        for f in (store / orphan, tmp):
            os.utime(f, (old, old))
        out = MT.run_cycle(store, ctx())
        rcpt["steps"].append({"step": "cleanup_cycle", "unit": out.get("unit"), "learning_status": out["learning_status"]["status"]})
        # 5. ranker evidence, then POST-TRAINING shadow decisions: new invocations beside the authoritative prior, each leaving a receipt
        rcpt["ranker"] = SS.status(store)
        if rcpt["ranker"]["state"] == "TRAINED":
            post = []
            for k in range(17, 21):
                c = contract(work, f"post{k}", "app.txt", "Old", f"P{k}", f"g{k % 5}", f"Rename the title to P{k}")
                stub.replies = [edit("title = Old", f"title = P{k}", "app.txt")]
                r = ES.execute_skill(store, sid, dict(c, _stub_endpoint=stub.url, operation_key=f"post-{k}"))
                post.append({"inv": r["inv_id"], "state": r["state"], "data_kind": r["data_kind"], "shadow": {x: (r.get("shadow") or {}).get(x) for x in ("status", "ranker_p", "prior_decision", "final", "checkpoint")}})
            c = contract(work, "post-dec", "notes.md", "Draft", "FinalP", "g1", "Rename the title to FinalP")
            r = ES.execute_skill(store, sid, dict(c, _stub_endpoint=stub.url, operation_key="post-decline"))
            post.append({"inv": r["inv_id"], "state": r["state"], "data_kind": r["data_kind"], "shadow": {x: (r.get("shadow") or {}).get(x) for x in ("status", "ranker_p", "prior_decision", "final", "checkpoint")}})
            rcpt["post_training_invocations"] = post
        s = Store(store)
        try:
            cur = s.get(SS.K_CUR)
            rcpt["ranker_receipt"] = s.get(SS.K_RCPT + cur.split("/")[-1][:16]) if cur else None
        finally:
            s.close()
        rcpt["shadow_report"] = SS.shadow_report(store)
        st = RL.status(store)
        rcpt["leases"] = {"mode": st.get("mode"), "accounting_store": st.get("accounting_store"), **{k: st.get(k) for k in ("ceilings", "settled", "remaining", "throughput", "stub_counters")}}
        rcpt["provenance"] = {"data_kinds": SS.readiness(SS.export_dataset(store), SS.CONFIG, True)["by_kind"], "evidence_class": rcpt["ranker"].get("evidence_class"), "campaign_qualified": rcpt["ranker"].get("campaign_qualified"),
                              "note": "fixture/stub data demonstrates the mechanism only; it is not campaign work and not an untouched held-out gain"}
        rcpt["improvements"] = [{k: i.get(k) for k in ("imp_id", "status", "failure_class", "parent_version", "delta", "resource_delta", "candidate", "continuation")} for i in ES.improvements(store)[:3]]
        rcpt["skill"] = {"id": sid, "stats": ES.get_skill(store, sid)[1]["stats"], "active_version": ES.get_skill(store, sid)[1]["active_version"]}
        rcpt["seconds"] = round(time.time() - t0, 1)
    finally:
        ES.LOCAL_STUB_ENDPOINT = None
        stub.close()
    out_path = ROOT / "build" / "function-first" / "receipts" / "B2_learning_demo_fixture.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rcpt, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: rcpt.get(k) for k in ("provenance", "shadow_report", "seconds")}, default=str)[:1500])
    print("receipt:", out_path)


if __name__ == "__main__":
    main()
