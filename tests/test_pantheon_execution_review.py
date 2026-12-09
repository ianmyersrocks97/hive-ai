"""Independent execution-bridge review. Disposable Stores only; no repairs or live services.

The failing tests are retained acceptance attacks, not expected-failure markers.
Run from C:/hive-work/cmp with PYTHONDONTWRITEBYTECODE=1 and -p no:cacheprovider.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys

import pytest

from hive import disk_admission as DA
from hive import pantheon_contracts as PC
from hive import pantheon_runtime as R
from hive import task_control as TC
from hive import work_orders as W
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setattr(DA, "free_bytes", lambda p: 8 << 30)
    def no_network(*a, **kw):
        pytest.fail("review attempted network access")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(W, "_goal", lambda *a, **kw: pytest.fail("review attempted a model/planner path"))
    site = tmp_path / "public"
    site.mkdir()
    (site / "index.html").write_text('<link rel="stylesheet" href="site.css"><p>independent review</p>', encoding="utf-8")
    (site / "site.css").write_text('body{background:url("logo.svg")}', encoding="utf-8")
    (site / "logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    task = {
        "task_id": "hive:task:independent-execution-review", "task_rev": 1,
        "objective": "Inspect local public references and preserve the exact public source in a ZIP.",
        "family": "hive:family:retrieval@v1", "capability_ids": ["hive:cap:C08"],
        "domain": "slot:domain:D03", "mode": "duty", "activity": "RESEARCH", "constraints": {},
        "acceptance": {"required_outputs": ["audit.md", "audit.json", "preview.zip"]},
        "risk": "R1", "budget": {"input_tokens": 0, "output_tokens": 0, "context_tokens": 0,
                                  "spend": 0, "attempts": 2, "wall_seconds": 120},
    }
    recipe = {
        "template": "hive:rcp:RCP01", "nodes": [
            {"id": "inspect", "operator": "hive:tool:site.audit@1", "operator_kind": "parser",
             "inputs": {"site": "schema:site-dir@v1"}, "outputs": {"report": "schema:site-audit-report@v1"},
             "settings": {"work_order_step": 1}},
            {"id": "archive", "operator": "hive:tool:site.preview@1", "operator_kind": "rules",
             "inputs": {"site": "schema:site-dir@v1"}, "outputs": {"archive": "schema:site-preview-zip@v1"},
             "settings": {"work_order_step": 2}},
        ], "edges": [], "combine": "sequential", "run": "sequential", "verifier": "NONE", "context_policy": {},
    }
    order = {"schema": W.SCHEMA, "goal": "Independent review local audit and preview", "input": str(site),
             "steps": [{"capability": "site.audit", "attempts": 2, "action": "styles"},
                       {"capability": "site.preview", "attempts": 2}], "wall_s": 120}
    return {"root": tmp_path / "state", "site": site, "task": task, "recipe": recipe, "order": order}


def submit(c, intent="review-submit"):
    return R.submit(c["root"], c["task"], c["recipe"], c["order"], intent_id=intent)["job_id"]


def snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def cli(c, *args):
    boot = "from hive import disk_admission as d; d.free_bytes=lambda p:8<<30; from hive.cli import main; import sys; raise SystemExit(main(sys.argv[1:]))"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
               HIVE_RESOURCE_FIXTURE="1", HIVE_RUNTIME_PROFILE="development")
    p = subprocess.run([sys.executable, "-c", boot, "--store", str(c["root"]), *args], cwd=ROOT,
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_supported_scope_has_real_outputs_and_only_obs(case):
    jid = submit(case)
    out = R.run(case["root"], jid)
    assert out["canonical"]["state"] == "VERIFIED", out["canonical"]["blocker"]
    assert out["run"]["model_calls"] == 0 and out["markers"]["issued"] == ["OBS"]
    assert out["qualification"]["status"] == "UNKNOWN" and out["acceptance"]["met"]
    assert "VER" in out["markers"]["withheld"] and "REF" not in out["markers"]["issued"]
    for step in out["steps"]:
        assert step["verified_on_disk"] and step["observation_ok"]
        for output in step["outputs"]:
            assert hashlib.sha256((case["root"] / output["store_path"]).read_bytes()).hexdigest() == output["sha256"]


def test_legacy_runner_cannot_execute_a_stale_bound_task(case):
    jid = submit(case)
    W.amend(case["root"], jid, "Requirements changed; old task contract is stale", "independent reviewer")
    with pytest.raises(R.Refused, match="stale"):
        R.run(case["root"], jid)
    after = W.run_job(case["root"], jid)  # same executor used by hive work and supervisor
    assert after["cursor"] == 0, f"legacy bypass executed {after['cursor']} steps at r{after['requirement_revision']}"


def test_stale_revision_is_flagged_and_never_records_a_bound_result(case):
    jid = submit(case)
    W.amend(case["root"], jid, "Replace the acceptance requirements", "independent reviewer")
    W.run_job(case["root"], jid)
    view = R.inspect_bound(case["root"], jid)
    assert view["stale"] and view["binding"]["requirement_revision"] == 1 and view["canonical"]["requirement_revision"] == 2
    # The shared executor now refuses stale work before any effect/observation.
    assert view["canonical"]["cursor"] == 0 and not view["claims"] and not view["markers"]["issued"]
    s = Store(case["root"])
    try:
        result = R._record_result(s, jid, view)
    finally:
        s.close()
    assert result["recorded"] is False and result["problems"]


def test_amendment_between_bridge_precheck_and_executor_is_refused(case, monkeypatch):
    jid = submit(case)
    real = W.run_job
    def interleave(root, job_id, **kw):
        W.amend(root, job_id, "Concurrent edit after Pantheon freshness check", "independent reviewer")
        return real(root, job_id, **kw)
    monkeypatch.setattr(W, "run_job", interleave)
    try:
        R.run(case["root"], jid)
    except R.Refused:
        pass
    after = W.inspect(case["root"], jid)
    assert after["cursor"] == 0, f"TOCTOU executed {after['cursor']} steps under a stale contract"


def test_submitted_job_is_not_runnable_until_binding_commits(case, monkeypatch):
    real = R._bind
    observed = {}
    def interleave(s, iid, digest, jid, task, recipe):
        observed["queued"] = W.next_runnable(s)
        observed["cursor"] = W.run_job(s, jid)["cursor"]
        return real(s, iid, digest, jid, task, recipe)
    monkeypatch.setattr(R, "_bind", interleave)
    jid = submit(case)
    assert observed["cursor"] == 0, f"unbound window exposed {observed['queued']} and executed {observed['cursor']} steps before binding {jid}"


def test_changed_tool_identity_is_refused_by_existing_dispatch_gate(case, monkeypatch):
    jid = submit(case)
    real = W.builtin_identity
    def changed():
        specs, hashes = real()
        hashes["site.audit"] = {"hive/site_tools.py": "f" * 64}
        return specs, hashes
    monkeypatch.setattr(W, "builtin_identity", changed)
    out = R.run(case["root"], jid)
    assert not out["qualification"]["fingerprint_current"]
    assert out["canonical"]["state"] == "BLOCKED" and "descriptor stale" in out["canonical"]["blocker"]
    assert out["canonical"]["cursor"] == 0 and not out["claims"]
    assert all(not st["attempts"] for st in W.inspect(case["root"], jid)["steps"])


def test_changed_input_replay_keeps_original_identity_and_refuses_execution(case):
    jid = submit(case)
    original = R.inspect_bound(case["root"], jid)["run_fingerprint"]
    (case["site"] / "index.html").write_text("changed after intent committed", encoding="utf-8")
    assert submit(case) == jid
    out = R.run(case["root"], jid)
    assert out["canonical"]["state"] == "BLOCKED" and "input changed" in out["canonical"]["blocker"]
    assert out["run_fingerprint"] == original and not out["claims"]


def test_recipe_change_is_not_rebound_or_executed(case):
    jid = submit(case)
    case["recipe"]["nodes"][0]["operator_kind"] = "rules"
    with pytest.raises(R.Refused, match="already bound"):
        submit(case, "changed-recipe")
    assert W.inspect(case["root"], jid)["steps"] == []
    assert len(R.list_bound(case["root"])) == 1


@pytest.mark.parametrize("attack", ["step-swap", "capability", "bare-task-id", "bare-domain", "model", "risk-r2", "risk-r3", "grant"])
def test_preflight_refusals_create_no_store(case, attack):
    if attack == "step-swap":
        case["recipe"]["nodes"][0]["settings"]["work_order_step"] = 2
        case["recipe"]["nodes"][1]["settings"]["work_order_step"] = 1
    elif attack == "capability":
        case["task"]["capability_ids"] = ["hive:cap:C03"]
    elif attack == "bare-task-id":
        case["task"]["task_id"] = "S05"
    elif attack == "bare-domain":
        case["task"]["domain"] = "D03"
    elif attack == "model":
        case["recipe"]["nodes"][0].update(operator="hive:model:unqualified@1", operator_kind="generative_model", member_config={"base": "artifact:base@1"})
        case["recipe"]["template"] = "hive:rcp:RCP05"
    elif attack.startswith("risk-"):
        case["task"]["risk"] = attack[-2:].upper()
    else:
        case["task"]["grants"] = ["Spend"]
    with pytest.raises((R.Refused, PC.ContractError)):
        submit(case)
    assert not case["root"].exists()


def test_query_paths_are_sqlite_query_only_and_leave_all_bytes_unchanged(case, monkeypatch):
    from hive import selection_pipeline as SP
    jid = submit(case)
    R.run(case["root"], jid)
    real, seen = SP.open_readonly, []
    def checked(root):
        s = real(root)
        # Observe real query APIs without injecting any attempted write into this probe.
        seen.append(s.db.execute("SELECT 1").fetchone()[0] == 1)
        return s
    monkeypatch.setattr(SP, "open_readonly", checked)
    before = snapshot(case["root"])
    R.inspect_bound(case["root"], jid, canonical=True)
    R.list_bound(case["root"])
    R.status(case["root"], jid)
    assert seen == [True, True, True] and snapshot(case["root"]) == before


def test_halt_survives_fresh_process_legacy_run_and_bad_resume(case):
    jid = submit(case)
    cli(case, "pantheon", "halt", jid, "--intent-id", "review-hold", "--stop")
    assert cli(case, "work", "run", "--job", jid)["cursor"] == 0
    with pytest.raises(ValueError, match="stale|held pause"):
        R.resume(case["root"], jid, pause_intent="wrong-hold", clear_stop=True)
    assert (case["root"] / "STOP").exists()
    assert W.inspect(case["root"], jid)["held_pause"] == "review-hold"
    cli(case, "pantheon", "resume", jid, "--pause-intent", "review-hold")
    assert W.run_job(case["root"], jid)["cursor"] == 0
    cli(case, "pantheon", "resume", jid, "--clear-stop")
    assert cli(case, "pantheon", "run", jid)["canonical"]["state"] == "VERIFIED"


def test_invalid_resume_target_must_not_clear_global_stop(case):
    submit(case)
    stop = case["root"] / "STOP"
    stop.write_text("independent operator safety stop", encoding="utf-8")
    with pytest.raises((KeyError, R.Refused)):
        R.resume(case["root"], "wo-nonexistent", clear_stop=True)
    assert stop.exists(), "refused/missing target nevertheless cleared the Store-wide STOP"


def test_explicit_revision_must_not_let_pantheon_halt_unbound_legacy_job(case):
    jid = W.submit(case["root"], case["order"])["job_id"]
    try:
        R.halt(case["root"], jid, expected_revision=1, intent_id="legacy-halt")
    except R.Refused:
        pass
    assert W.inspect(case["root"], jid).get("held_pause") is None, "Pantheon halt changed an unbound job when expected_revision was supplied"


def test_reentrant_legacy_execution_and_replay_do_not_double_effects(case, monkeypatch):
    jid = submit(case)
    real, calls, nested = W._invoke, [], []
    def invoke(s, name, packet, reg, spec, verify=False):
        if not verify:
            calls.append(name)
            if not nested:
                nested.append(W.run_job(case["root"], jid))
        return real(s, name, packet, reg, spec, verify)
    monkeypatch.setattr(W, "_invoke", invoke)
    R.run(case["root"], jid)
    assert nested[0]["cursor"] == 0 and nested[0]["state"] == "RUNNING"
    assert calls == ["site.audit", "site.preview"]
    R.run(case["root"], jid)
    W.run_job(case["root"], jid)
    assert submit(case) == jid and calls == ["site.audit", "site.preview"]


def test_checkpoint_reopen_preserves_first_step_bytes_and_invocations(case):
    jid = submit(case)
    first = cli(case, "pantheon", "run", jid, "--max-steps", "1")
    output = case["root"] / first["steps"][0]["outputs"][0]["store_path"]
    stamp = output.stat().st_mtime_ns
    calls = first["steps"][0]["attempts"]
    done = cli(case, "pantheon", "run", jid)
    assert done["canonical"]["state"] == "VERIFIED" and output.stat().st_mtime_ns == stamp
    assert done["steps"][0]["attempts"] == calls


def test_output_byte_tamper_withholds_only_affected_observations(case):
    jid = submit(case)
    out = R.run(case["root"], jid)
    victim = case["root"] / out["steps"][0]["outputs"][0]["store_path"]
    victim.write_bytes(victim.read_bytes() + b"\nchanged bytes\n")
    check = R.inspect_bound(case["root"], jid)
    assert check["problems"] and not check["steps"][0]["verified_on_disk"]
    assert {c["artifact"] for c in check["claims"]} == {"step-2/preview.zip"}
    assert not R.run(case["root"], jid)["result"]["recorded"]


def test_corrupt_observer_receipt_cannot_continue_issuing_obs(case):
    jid = submit(case)
    out = R.run(case["root"], jid)
    ref = out["steps"][0]["winning_attempt"]["observation_ref"]
    (case["root"] / ref).write_text('{"ok":false,"facts":{},"discrepancy":"tampered observer receipt"}', encoding="utf-8")
    try:
        check = R.inspect_bound(case["root"], jid)
    except ValueError:  # a content-addressed receipt integrity refusal is also safe
        return
    affected = [c for c in check["claims"] if c["artifact"].startswith("step-1/")]
    assert not affected, f"OBS was issued without resolving/rehashing its corrupt observer receipt: {affected}"


def test_wrong_typed_data_edge_is_not_silently_ignored(case):
    recipe = case["recipe"]
    recipe["nodes"][1]["inputs"]["site"] = "schema:site-audit-report@v1"
    recipe["edges"] = [{"source": "inspect", "source_port": "report", "target": "archive", "target_port": "site", "kind": "data"}]
    # The graph is structurally well-typed, but site.preview cannot consume an audit report.
    result = R.support(case["task"], recipe, case["order"])
    packet = None
    if result["executable"]:
        jid = submit(case)
        executed = R.run(case["root"], jid)
        s = Store(case["root"])
        try:
            job = s.get(W.JOB + jid)
            packet = s.read_artifact(job["steps"][1]["attempts"][0]["packet_ref"])["packet"]
        finally:
            s.close()
        assert executed["canonical"]["state"] == "VERIFIED"
    assert not result["executable"], f"report->site edge ignored; preview actually received input={packet['input']} (original directory)"


def test_unimplemented_combine_is_refused_instead_of_reported_as_executed(case):
    case["recipe"]["combine"] = "judge"
    result = R.support(case["task"], case["recipe"], case["order"])
    recorded_combine = None
    if result["executable"]:
        jid = submit(case)
        out = R.run(case["root"], jid)
        s = Store(case["root"])
        try:
            recorded_combine = s.read_artifact(out["result"]["ref"])["combine"]
        finally:
            s.close()
    assert not result["executable"], f"executor ran sequential tools yet immutable result records combine={recorded_combine}"


def test_run_from_another_cwd_uses_the_same_policy(case, monkeypatch, tmp_path):
    jid = submit(case)
    monkeypatch.chdir(tmp_path)  # internal test perturbation; all launched commands use the verified repo cwd
    out = R.run(case["root"], jid)
    assert out["canonical"]["state"] == "VERIFIED", out["canonical"]["blocker"]


def test_editions_do_not_grant_authority_and_butler_ceiling_is_checked(case):
    editions = [R.interface(edition=e) for e in ("edition.butler", "edition.genie", "edition.pantheon")]
    assert editions[0]["authority"] == editions[1]["authority"] == editions[2]["authority"]
    assert all(len(e["controls"]) == 7 for e in editions)
    with pytest.raises(ValueError, match="exceeds"):
        R.interface(edition="edition.butler", level="advanced")
    case["task"]["edition"] = "edition.pantheon"
    with pytest.raises(PC.ContractError, match="unknown"):
        submit(case)
    assert not case["root"].exists()


def test_reported_limitations_are_explicit_without_invented_authority(case):
    a = PC.validate_recipe(case["recipe"])
    other = copy.deepcopy(case["recipe"])
    other["template"] = "hive:rcp:RCP02"
    b = PC.validate_recipe(other)
    assert a["recipe_id"] == b["recipe_id"]  # experiment template label intentionally excluded from executable graph ID
    jid = submit(case)
    out = R.run(case["root"], jid)
    # stronger contract: the executor issued an S08 receipt before each effect, so the gate is receipt-backed ready (never a bare flag)
    assert all(e["risk"] == "R1" and e["gate"]["ready"] and e["gate"]["policy_receipt"] and not e["gate"]["missing"] for e in out["effects"])
    assert out["markers"]["issued"] == ["OBS"] and "S05" in out["markers"]["withheld"]["VER"]


@pytest.mark.parametrize("field,value", [("domain", "slot:domain:S05"), ("slot", "slot:position:D03"), ("domain", "slot:domain:D99")])
def test_namespaced_slot_collisions_are_rejected_before_submission(case, field, value):
    from hive import slot_registry as SR
    with pytest.raises(ValueError):
        SR.validate_reference(value)
    case["task"][field] = value
    try:
        submit(case)
    except (R.Refused, PC.ContractError):
        return
    pytest.fail(f"bridge bound nonexistent/wrong-namespace {field}={value} even though slot registry refuses it")


def test_model_recipe_cannot_gain_locked_or_split_authority(case):
    from hive import slot_registry as SR
    reg = SR.load_registry()
    positions = reg.of_kind("position")
    model = {"topology_class": "SOLO", "nodes": [{"operator_kind": "generative_model", "member_config": {"base": "artifact:review-base@1"}}]}
    for lock in ("locked", "split"):
        slot = next(p.canonical for p in positions if p.lock == lock)
        with pytest.raises(ValueError):
            SR.admit_recipe(slot, model, authority_part=True)
    split = next(p.canonical for p in positions if p.lock == "split")
    assert SR.admit_recipe(split, model, authority_part=False)["topology_class"] == "SOLO"
    for emission in ("VER", "verdict", "grant", "state_change"):
        forbidden = copy.deepcopy(model)
        forbidden["nodes"][0]["emits"] = [emission]
        with pytest.raises(ValueError):
            SR.admit_recipe(split, forbidden, authority_part=False)


def test_output_parent_redirection_cannot_escape_store(case, tmp_path):
    jid = submit(case)
    outside = tmp_path / "outside-store"
    outside.mkdir()
    output = case["root"] / "output"
    output.mkdir(exist_ok=True)
    link = output / "workorders"
    if os.name == "nt":
        p = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(link), str(outside)], cwd=ROOT,
                           capture_output=True, text=True, timeout=15)
        assert p.returncode == 0, p.stderr
    else:
        link.symlink_to(outside, target_is_directory=True)
    out = R.run(case["root"], jid)
    escaped = sorted(str(p.relative_to(outside)) for p in outside.rglob("*") if p.is_file())
    assert not escaped, f"R1 confined-output claim bypassed: wrote outside Store: {escaped}; state={out['canonical']['state']}"


def test_readonly_connection_rejects_sql_write_independently(case):
    from hive.selection_pipeline import open_readonly
    submit(case)
    s = open_readonly(case["root"])
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly|read-only"):
            s.db.execute("DELETE FROM kv WHERE 0")
    finally:
        s.close()
