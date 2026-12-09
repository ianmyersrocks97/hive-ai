"""HIVE v4 runtime bridge: real subprocess CLI against disposable Stores only (never the canonical c5d Store or its locks).
Every CLI call is a fresh process, so reopen/persistence is exercised by construction. Zero model calls."""
import copy
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from hive import pantheon_runtime as R
from hive import work_orders as W
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "configs" / "pantheon-example"
# Pin disk capacity exactly as tests/test_work_orders.py does: these runs exercise tiny deterministic tools, not volume admission.
BOOT = "import sys\nfrom hive import disk_admission as d\nd.free_bytes = lambda p: 8 << 30\nfrom hive.cli import main\nraise SystemExit(main(sys.argv[1:]))\n"


class Cli:
    def __init__(self, tmp):
        self.store = tmp / "state"
        self.cwd = ROOT   # existing behaviour: the context-policy config path (configs/agent_context_policy.yaml) is cwd-relative
        self.env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), HIVE_RESOURCE_FIXTURE="1", HIVE_RUNTIME_PROFILE="development", PYTHONIOENCODING="utf-8")
        assert "c5d" not in str(self.store) and str(tmp) != "C:/hive-work/demo"

    def raw(self, *args):
        p = subprocess.run([sys.executable, "-c", BOOT, "--store", str(self.store), *map(str, args)], cwd=self.cwd, env=self.env,
                           capture_output=True, text=True, timeout=180)
        return p.returncode, p.stdout, p.stderr

    def __call__(self, *args, rc=0):
        code, out, err = self.raw(*args)
        assert code == rc, f"rc {code} != {rc}\nstdout={out[-1500:]}\nstderr={err[-1500:]}"
        return json.loads(out) if rc == 0 else err


@pytest.fixture
def env(tmp_path):
    site = tmp_path / "site"
    shutil.copytree(EXAMPLE / "site", site)
    docs = tmp_path / "docs"
    docs.mkdir()
    files = {n: json.loads((EXAMPLE / f"{n}.json").read_text(encoding="utf-8")) for n in ("task", "recipe", "order")}
    files["order"]["input"] = str(site)
    e = Cli(tmp_path)
    e.site, e.docs, e.files = site, docs, files
    e.write = lambda name, obj=None: _write(docs, name, files[name] if obj is None else obj)
    e.submit_args = lambda **mod: _submit_args(e, **mod)
    return e


def _write(docs, name, obj):
    p = docs / f"{name}-{abs(hash(json.dumps(obj, sort_keys=True))) % 10**8}.json"
    p.write_text(json.dumps(obj), encoding="utf-8")
    return str(p)


def _submit_args(e, task=None, recipe=None, order=None, intent="intent-1"):
    return ["pantheon", "submit", "--task", e.write("task", task), "--recipe", e.write("recipe", recipe), "--order", e.write("order", order), "--intent-id", intent]


def events(store, kind):
    s = Store(store)
    try:
        return s.db.execute("SELECT COUNT(*) FROM events WHERE state=?", (kind,)).fetchone()[0]
    finally:
        s.close()


def kv_digest(store):
    db = sqlite3.connect(Path(store) / "hive.sqlite3")
    try:
        return [tuple(r) for r in db.execute("SELECT key,value FROM kv ORDER BY key")], db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    finally:
        db.close()


def test_registry_interface_and_supported_matrix(env):
    domains = env("pantheon", "registry", "--kind", "domain")
    assert len(domains["slots"]) == 9 and domains["counts"]["position"] >= 20
    ui = env("pantheon", "interface", "--edition", "edition.butler")
    assert [c["id"] for c in ui["controls"]] == ["stop", "permissions", "activity", "memory", "data_export", "limits", "why_result"]
    matrix = env("pantheon", "supported")
    assert matrix["executable"]["templates"] == ["hive:rcp:RCP01", "hive:rcp:RCP02"] and matrix["executable"]["markers"] == ["OBS"]
    assert "VER" in matrix["blocked"]["markers"]
    assert not env.store.exists()   # read-only commands never create a Store


def test_shipped_example_validates_and_is_executable(env):
    out = env("pantheon", "validate", "--task", EXAMPLE / "task.json", "--recipe", EXAMPLE / "recipe.json", "--order", EXAMPLE / "order.json")
    assert out["task"]["valid"] and out["recipe"]["topology_class"] == "RULES"
    assert out["support"] == {**out["support"], "executable": True, "blockers": [], "order_checked": True}


def test_submit_run_inspect_fresh_process_end_to_end(env):
    sub = env(*env.submit_args())
    jid = sub["job_id"]
    assert sub["bound"] and not sub["duplicate"] and [m["capability"] for m in sub["binding"]["mapping"]] == ["site.audit", "site.preview"]
    pre = env("pantheon", "inspect", jid)
    assert pre["canonical"]["state"] == "QUEUED" and pre["markers"]["issued"] == [] and not pre["stale"]
    ran = env("pantheon", "run", jid)
    assert ran["canonical"]["state"] == "VERIFIED" and ran["run"]["model_calls"] == 0 and ran["run"]["advanced_steps"] == 2
    again = env("pantheon", "inspect", jid, "--canonical")   # a different, fresh process
    assert again["canonical"]["state"] == "VERIFIED" and again["canonical"]["projection"]["kind"] == "work_order"
    assert again["problems"] == [] and again["stale"] is False
    # actual tool outputs, re-read from disk, match what the bridge reports
    steps = {s["capability"]: s for s in again["steps"]}
    audit = steps["site.audit"]
    assert [a["action"] for a in audit["attempts"]] == ["page", "styles"] and audit["attempts"][0]["state"] == "REJECTED"   # observer rejection kept as evidence
    by_name = {o["name"]: o for s in again["steps"] for o in s["outputs"]}
    assert set(by_name) == {"audit.md", "audit.json", "preview.zip"}
    for o in by_name.values():
        data = (env.store / o["store_path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == o["sha256"]
    facts = json.loads((env.store / by_name["audit.json"]["store_path"]).read_text(encoding="utf-8"))
    refs = {r["path"]: r["status"] for r in facts["references"]}
    assert refs == {"style.css": "present", "missing.png": "missing", "pic.svg": "present"}
    assert zipfile.ZipFile(env.store / by_name["preview.zip"]["store_path"]).namelist().count("index.html") == 1
    # markers: OBS from re-hashed exact observer receipts; VER is withheld; qualification stays UNKNOWN
    assert again["markers"]["issued"] == ["OBS"] and "VER" in again["markers"]["withheld"]
    assert {c["artifact"] for c in again["claims"]} == {"step-1/audit.md", "step-1/audit.json", "step-2/preview.zip"}
    assert all(c["markers"] == ["OBS"] for c in again["claims"])
    assert again["qualification"]["status"] == "UNKNOWN" and again["qualification"]["fingerprint_current"] and again["qualification"]["evidence"] == []
    assert again["acceptance"]["met"] is True and again["result"]["sha256"]
    # S08: the executor issued an applicable receipt before each effect, so the gate is now receipt-backed ready (it was a bare `false`)
    assert {e["risk"] for e in again["effects"]} == {"R1"} and all(e["gate"]["ready"] and e["gate"]["policy_receipt"] and not e["gate"]["missing"] for e in again["effects"])
    assert pre["effects"] and all(not e["gate"]["ready"] and e["gate"]["missing"] == ["policy"] and e["gate"]["decision"] == "allow" for e in pre["effects"])   # nothing is ready before the executor issues it
    assert str(env.store) not in json.dumps(again)    # the exporter-facing view carries no absolute paths
    assert [j["job_id"] for j in env("pantheon", "list")] == [jid]
    assert env("pantheon", "status", jid)["next"] == "verified: done"
    # a second run is a no-op for the executor and does not rewrite the result manifest
    assert env("pantheon", "run", jid)["run"]["attempted"] is False


def test_same_intent_makes_no_duplicate_work_and_changed_replay_is_rejected(env):
    first = env(*env.submit_args())
    again = env(*env.submit_args())
    other_intent = env(*env.submit_args(intent="intent-2"))
    assert again["job_id"] == other_intent["job_id"] == first["job_id"] and again["duplicate"] and other_intent["duplicate"]
    assert events(env.store, "workorder.submitted") == 1 and len(env("pantheon", "list")) == 1
    # same intent, different contract => refused, nothing changed
    changed = copy.deepcopy(env.files["task"]); changed["task_rev"] = 2
    err = env(*env.submit_args(task=changed), rc=2)
    assert "different contract, recipe or order" in err
    # same job under another intent but a different contract => the association is immutable
    other = copy.deepcopy(env.files["task"]); other["objective"] = "A different objective for the same work order."
    assert "already bound to a different contract" in env(*env.submit_args(task=other, intent="intent-3"), rc=2)
    assert env("pantheon", "inspect", first["job_id"])["task"]["sha256"] == first["binding"]["task_sha256"]
    assert events(env.store, "workorder.submitted") == 1


@pytest.mark.parametrize("name,mutate,code", [
    ("model recipe", lambda f: f["recipe"].update(template="hive:rcp:RCP05", nodes=[{"id": "m", "operator": "hive:model:writer@1", "operator_kind": "generative_model",
                                                   "inputs": {"site": "schema:site-dir@v1"}, "outputs": {"report": "schema:site-audit-report@v1"}, "settings": {"work_order_step": 1},
                                                   "member_config": {"base": "artifact:base@v1"}}]), "model_unsupported"),
    ("goal planner step", lambda f: f["order"]["steps"].append({"capability": "hive.goal"}), "planner_unsupported"),
    ("higher risk", lambda f: f["task"].update(risk="R2"), "risk_unsupported"),
    ("understated risk", lambda f: f["task"].update(risk="R0"), "risk_understated"),
    ("spend", lambda f: f["task"]["budget"].update(spend=5), "budget_unsupported"),
    ("route retention", lambda f: f["order"].update(save_as="keep-this"), "order_field_unsupported"),
    ("verifier claimed", lambda f: f["recipe"].update(verifier="hive:verifier:self@1"), "verifier_unsupported"),
    ("self-declared qualification", lambda f: f["recipe"].update(qualification={"status": "QUALIFIED"}), "qualification_not_grantable"),
    ("capability the tools do not serve", lambda f: f["task"].update(capability_ids=["hive:cap:C03"]), "capability_mismatch"),
    ("label on unrelated step", lambda f: f["recipe"]["nodes"][0]["settings"].update(work_order_step=2), "mapping_mismatch"),
    ("step with no node", lambda f: f["order"]["steps"].append({"capability": "site.audit"}), "mapping_invalid"),
    ("wall budget", lambda f: f["order"].update(wall_s=900), "budget_mismatch"),
    ("unevaluable acceptance", lambda f: f["task"]["acceptance"].update(verdict="accepted"), "acceptance_unsupported"),
    ("experiment", lambda f: f["task"].update(activity="EXPERIMENT"), "activity_unsupported"),
])
def test_unsupported_or_mislabelled_plans_are_blocked_with_a_reason_and_nothing_is_created(env, name, mutate, code):
    f = copy.deepcopy(env.files)
    mutate(f)
    err = env(*env.submit_args(task=f["task"], recipe=f["recipe"], order=f["order"]), rc=2)
    assert "BLOCKED" in err and code in err, name
    assert not env.store.exists() or events(env.store, "workorder.submitted") == 0   # no job, no fake execution


def test_no_caller_can_smuggle_markers_grants_or_verdicts(env):
    for label, bad in {"claims": ("task", {"claims": [{"markers": ["VER"]}]}), "grants": ("task", {"grants": ["Spend"]}),
                       "emits": ("recipe", {"nodes": [{**env.files["recipe"]["nodes"][0], "emits": ["VER"]}, env.files["recipe"]["nodes"][1]]}),
                       "authority": ("recipe", {"authority": {"S05": "verdict"}})}.items():
        f = copy.deepcopy(env.files)
        f[bad[0]].update(bad[1])
        err = env(*env.submit_args(**{bad[0]: f[bad[0]]}), rc=2)
        assert "unknown fields" in err, label
    assert not env.store.exists()


def test_stale_binding_after_amendment_refuses_run_and_is_visible(env):
    jid = env(*env.submit_args())["job_id"]
    env("work", "amend", jid, "--note", "requirements changed", "--by", "tester")
    view = env("pantheon", "inspect", jid)
    assert view["stale"] and any("requirement revision advanced" in p for p in view["problems"])
    assert "stale or unsupported binding" in env("pantheon", "run", jid, rc=2)
    assert env("pantheon", "inspect", jid)["canonical"]["state"] == "QUEUED"   # nothing ran
    assert env("pantheon", "status", jid)["next"].startswith("stale")


def test_checkpoint_interruption_reopens_without_redoing_completed_work(env):
    jid = env(*env.submit_args())["job_id"]
    first = env("pantheon", "run", jid, "--max-steps", "1")
    assert first["canonical"]["state"] == "PAUSED" and first["canonical"]["cursor"] == 1
    accepted = env.store / first["steps"][0]["outputs"][0]["store_path"]
    stamp = accepted.stat().st_mtime_ns
    done = env("pantheon", "run", jid)
    assert done["canonical"]["state"] == "VERIFIED" and accepted.stat().st_mtime_ns == stamp
    assert [a["action"] for a in done["steps"][0]["attempts"]] == ["page", "styles"]


def test_held_halt_persists_across_processes_and_resume_is_explicit(env):
    jid = env(*env.submit_args())["job_id"]
    halted = env("pantheon", "halt", jid, "--reason", "inspect first", "--intent-id", "hold-1")
    assert halted["held_pause"] == "hold-1" and halted["status"]["controls"]["held_pause"] == "hold-1"
    blocked_run = env("pantheon", "run", jid)                      # a different process: the hold survives
    assert blocked_run["run"]["attempted"] is False and blocked_run["canonical"]["state"] == "PAUSED" and blocked_run["canonical"]["cursor"] == 0
    assert env("pantheon", "status", jid)["next"] == "resume --pause-intent hold-1"
    assert "resume is explicit" in env("pantheon", "resume", jid, rc=2)
    assert "stale or does not match the held pause" in env("pantheon", "resume", jid, "--pause-intent", "wrong", rc=2)
    assert env("pantheon", "run", jid)["canonical"]["cursor"] == 0   # a refused resume released nothing
    released = env("pantheon", "resume", jid, "--pause-intent", "hold-1")
    assert released["status"]["controls"]["held_pause"] is None and released["status"]["state"] == "PAUSED"   # resume does not run
    assert env("pantheon", "run", jid)["canonical"]["state"] == "VERIFIED"


def test_stop_file_halts_until_explicitly_cleared(env):
    jid = env(*env.submit_args())["job_id"]
    env("pantheon", "halt", jid, "--intent-id", "hold-2", "--stop")
    assert (env.store / "STOP").exists()
    env("pantheon", "resume", jid, "--pause-intent", "hold-2")       # releasing the pause alone does not lift STOP
    still = env("pantheon", "run", jid)
    assert still["run"]["attempted"] is False and still["canonical"]["cursor"] == 0 and still["controls"]["stop_file"]
    assert env("pantheon", "status", jid)["next"] == "resume --clear-stop"
    env("pantheon", "resume", jid, "--clear-stop")
    assert not (env.store / "STOP").exists()
    assert env("pantheon", "run", jid)["canonical"]["state"] == "VERIFIED"


def test_legacy_orders_are_untouched_and_bound_jobs_stay_readable_by_legacy_commands(env, tmp_path):
    legacy_site = tmp_path / "legacy-site"
    shutil.copytree(EXAMPLE / "site", legacy_site)
    contract = tmp_path / "legacy.json"
    contract.write_text(json.dumps({"goal": "Plain legacy audit", "input": str(legacy_site), "steps": [{"capability": "site.audit"}]}), encoding="utf-8")
    bound = env(*env.submit_args())["job_id"]
    queued = env("work", "submit", "--contract", contract)
    legacy = queued["job_id"] if "job_id" in queued else queued["job"]["job_id"] if "job" in queued else None
    assert legacy and legacy != bound
    before = env("work", "inspect", legacy)
    s = Store(env.store)
    try:
        assert set(s.get(W.JOB + bound)) == set(s.get(W.JOB + legacy))   # the bridge added no field to a job record
    finally:
        s.close()
    view = env("pantheon", "inspect", legacy)
    assert view["bound"] is False and "legacy" in view["reason"] and "task" not in view
    assert "has no Pantheon contract" in env("pantheon", "run", legacy, rc=2)
    assert "has no Pantheon contract" in env("pantheon", "halt", legacy, rc=2)
    assert env("work", "inspect", legacy) == before                      # nothing about the legacy job changed
    assert W.run_job(env.store, legacy)["state"] == "VERIFIED"           # and it still runs on the old path
    assert env("task", "status", bound)["task_id"] == bound
    assert env("work", "inspect", bound)["job_id"] == bound


def test_inspection_and_listing_are_read_only(env):
    jid = env(*env.submit_args())["job_id"]
    env("pantheon", "run", jid)
    before = kv_digest(env.store)
    for cmd in (("inspect", jid), ("inspect", jid, "--canonical"), ("list",), ("status", jid)):
        env("pantheon", *cmd)
    assert kv_digest(env.store) == before
    assert R.inspect_bound(env.store, jid)["canonical"]["state"] == "VERIFIED"   # the exporter-facing API opens the same Store query-only


def test_tampered_output_is_detected_and_loses_its_marker(env):
    jid = env(*env.submit_args())["job_id"]
    ran = env("pantheon", "run", jid)
    victim = env.store / next(o["store_path"] for s in ran["steps"] for o in s["outputs"] if o["name"] == "audit.md")
    victim.write_bytes(victim.read_bytes() + b"\nforged\n")
    view = env("pantheon", "inspect", jid)
    assert any("no longer matches its manifest" in p for p in view["problems"])
    assert {c["artifact"] for c in view["claims"]} == {"step-2/preview.zip"}      # the changed step issues nothing
    assert view["steps"][0]["verified_on_disk"] is False


def test_unbound_or_missing_store_and_job_refuse_cleanly(env):
    assert "no HIVE store" in env("pantheon", "list", rc=2)
    env(*env.submit_args())
    assert "wo-nope" in env("pantheon", "inspect", "wo-nope", rc=2)
