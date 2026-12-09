"""Public synthetic engineering trials on real disposable canonical jobs; no models.

References are handwritten constants. These checks do not use private evaluator
inputs or derive expected answers by executing the producer.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from hive import lineage as L, pantheon_selection_bridge as B
from hive import pantheon_runtime as R, pantheon_verification as V, selection_pipeline as SP, work_orders as W
from hive.run_state import RunStates
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "configs/pantheon-trial-example"


def plan():
    return json.loads((EXAMPLE / "plan.json").read_text(encoding="utf-8"))


def later():
    return json.loads((EXAMPLE / "later-public.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("slot", ["slot:position:S00", "slot:position:S22", "slot:place:P01", "slot:position:S1", "S15"])
def test_trial_binding_rejects_unknown_or_nonposition_slots(slot):
    payload = plan()
    payload["slot"] = slot
    with pytest.raises(ValueError):
        B.validate_plan(payload)


@pytest.fixture(autouse=True)
def fixture_environment(monkeypatch):
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")


def new(tmp_path, payload=None):
    root = tmp_path / "fixture"
    B.initialize(root, label="disposable public synthetic selection fixture")
    trial = B.freeze(root, payload or plan())
    return root, trial


def tree(path):
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(path).rglob("*") if p.is_file()}


def rows(root):
    s = SP.open_readonly(root)
    try:
        return {r[0]: r[1] for r in s.db.execute("SELECT key,value FROM kv")}
    finally:
        s.close()


def reports(s, cid):
    return [s.read_artifact(r) for r in s.get("selection/outcomes/" + cid, [])]


def test_real_comparison_restart_actual_ref_reuse_and_compatible_rollback(tmp_path):
    root, trial = new(tmp_path)
    cid = trial["comparison"]
    pending = B.inspect(root, cid)
    assert pending["no_gain"] is None and all(m["p_correct_completed"] is None for m in pending["metrics"].values())
    s = Store(root)
    try:
        spec, _ = SP.frozen(s, cid)
        frozen = B._seal(s, cid)
        assert spec["independent_dataset_holdout"] is False
        assert not any(k.startswith(V.PREFIX) for k in rows(root))
        methods = {arm: s.read_artifact(L.metadata_of(s, candidate)["candidate_ref"])
                   for arm, candidate in trial["candidates"].items()}
        assert methods["baseline"]["recipe_id"] == methods["challenger"]["recipe_id"]
        assert methods["baseline"]["payload_settings"] == {"method": "naive_substring"}
        assert methods["challenger"]["payload_settings"] == {"method": "tokenized_bm25"}
        assert trial["candidates"]["baseline"] != trial["candidates"]["challenger"]
        bindings = {arm: s.get(R.BIND + jobs["case-trap"]) for arm, jobs in trial["jobs"].items()}
        assert bindings["baseline"]["fingerprints"]["qualification"] == bindings["challenger"]["fingerprints"]["qualification"]
        assert bindings["baseline"]["fingerprints"]["run"] != bindings["challenger"]["fingerprints"]["run"]
        for candidate in trial["candidates"].values():
            meta = L.metadata_of(s, candidate)
            assert meta["output_refs"] == []
            for ref in meta["recipe_case_refs"]:
                row = s.read_artifact(ref)
                assert row["mapping"][0]["node"] == "rank"
                assert len(row["fingerprints"]["run"]) == len(row["fingerprints"]["qualification"]) == 64
                assert all(e["seq"] < frozen["seq"] for e in s.iter_events(row["job_id"]))
    finally:
        s.close()
    result = B.run(root, cid)
    assert result["evaluation"]["decision"] == "SELECTED" and result["evaluation"]["winner"] == trial["candidates"]["challenger"]
    assert result["evaluation"]["effort"]["attempts"] == 4 and result["costs"]["wall_s"] > 0
    assert result["costs"]["model_calls"] == result["costs"]["spend"] == 0
    assert result["costs"]["energy_joules"] is result["costs"]["ram_bytes"] is None
    s = Store(root)
    try:
        actual = reports(s, cid)
        assert len(actual) == 4
        failed = next(r for r in actual if r["candidate"] == trial["candidates"]["baseline"] and r["case_id"] == "case-trap")
        check = s.read_artifact(failed["check_refs"][0])
        assert check["value"] == 0.0 and check["unit"] == B.SCORE_UNIT and check["verdict"] is None
        receipt = s.read_artifact(check["receipt_refs"][0])
        assert V.read_verdict(s, receipt["id"])["claim"]["markers"] == ["REF"]
        assert failed["output_ref"] == receipt["evidence"]["request"]["artifact_ref"]
        assert s.read_artifact(failed["output_ref"])["schema"] == "hive-pantheon-operator-result-v1"
        assert s.read_artifact(trial["source_manifest_ref"])["dirty"] is True
        with pytest.raises(ValueError, match="fixture-only"):
            SP.activate(s, cid, fixture=False)
    finally:
        s.close()
    activated = B.activate(root, cid)
    assert activated["fixture_only"] and activated["promoted"]
    reuse = B.reuse(root, cid, later())
    assert reuse["label"] == "later disjoint public fixture reuse" and reuse["acceptance"]["verified"]
    assert reuse["reuse_kind"] == "deterministic_recipe_replay" and not reuse["model_assisted"]
    assert reuse["qualification"] == "UNKNOWN" and reuse["costs"]["model_calls"] == 0
    envelope = next(o for step in reuse["output_manifest"] for o in step["outputs"] if o["name"] == "envelope.json")
    assert json.loads((root / envelope["store_path"]).read_text())["result"]["method"] == "tokenized_bm25"
    duplicate = dict(plan()["cases"][0]); duplicate.pop("split")
    with pytest.raises(ValueError, match="not disjoint"):
        B.reuse(root, cid, duplicate)
    assert B.freeze(root, plan()) == trial
    assert B.run(root, cid)["evaluation"] == result["evaluation"]
    assert B.reuse(root, cid, later()) == reuse
    assert B.activate(root, cid)["duplicate"]
    saved = rows(root)
    assert sum(k.startswith(R.BIND) for k in saved) == sum(k.startswith(V.PREFIX) for k in saved) == 5
    assert len((root / "workorder-usage.jsonl").read_text().splitlines()) == 5
    before = tree(root), rows(root), tree(root.with_name(root.name + ".trial-inputs"))
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1")
    child = subprocess.run([sys.executable, "-m", "hive.pantheon_trials", "--store", str(root), "inspect", cid], cwd=ROOT,
                           env=env, capture_output=True, text=True, timeout=120)
    assert child.returncode == 0, child.stderr
    assert json.loads(child.stdout)["evaluation"] == result["evaluation"]
    assert (tree(root), rows(root), tree(root.with_name(root.name + ".trial-inputs"))) == before
    with pytest.raises(ValueError, match="stale"):
        B.rollback(root, activated["incumbent_checkpoint"], "artifacts/" + "0" * 64 + ".json")
    assert B.rollback(root, activated["incumbent_checkpoint"], activated["checkpoint"])["active"] == trial["candidates"]["baseline"]
    assert B.inspect(root, cid)["retained_candidate"] == trial["candidates"]["baseline"]


def test_valid_no_gain_retains_incumbent_and_failed_challenger_history(tmp_path):
    p = plan()
    p["cases"][0]["input"] = {"query": "red", "candidates": [{"id": "r", "text": "red"}, {"id": "b", "text": "blue"}]}
    p["cases"][0]["reference"] = {"status": "ok", "result": {"ranking": [{"id": "r", "rank": 1}, {"id": "b", "rank": 2}]}}
    root, trial = new(tmp_path, p)
    result = B.run(root, trial["comparison"])
    assert result["no_gain"] and result["evaluation"]["decision"] == "INCONCLUSIVE" and not result["evaluation"]["unknown"]
    assert result["retained_candidate"] == trial["candidates"]["baseline"]
    with pytest.raises(ValueError, match="SELECTED"):
        B.activate(root, trial["comparison"])
    reuse = {"id": "later-equal", "input": {"query": "boat", "candidates": [{"id": "b", "text": "boat"}, {"id": "c", "text": "car"}]},
             "reference": {"status": "ok", "result": {"ranking": [{"id": "b", "rank": 1}, {"id": "c", "rank": 2}]}}}
    assert B.reuse(root, trial["comparison"], reuse)["candidate"] == trial["candidates"]["baseline"]
    assert B.reuse(root, trial["comparison"], reuse)["acceptance"]["verified"]
    # Separate explicit failing challenger: original conventional method beats a
    # challenger swapped to naive_substring; losing evidence remains in history.
    p = plan()
    p["arms"][0]["payload_settings"]["method"] = "tokenized_bm25"
    p["arms"][1]["payload_settings"]["method"] = "naive_substring"
    other, t = new(tmp_path / "failing", p)
    d = B.run(other, t["comparison"])
    assert d["evaluation"]["decision"] == "KEEP_INCUMBENT" and d["no_gain"]
    s = Store(other)
    try:
        assert RunStates(s).resume(t["candidates"]["challenger"])["state"] == "REJECTED"
        assert len(reports(s, t["comparison"])) == 4
    finally:
        s.close()


def test_fake_receipt_or_caller_verdict_never_accepts(tmp_path):
    root, trial = new(tmp_path)
    cid = trial["comparison"]
    # Execute exactly one assigned job, then attempt to feed its real REF as PASS.
    jid = trial["jobs"]["baseline"]["case-trap"]
    ran = R.run(root, jid)
    s = Store(root)
    try:
        spec, fref = SP.frozen(s, cid)
        rid = ran["verification"]["checks"][0]["receipt_id"]
        body = V.read_verdict(s, rid)
        assert body["receipt"]["outcome"] != "accepted"
        out = body["evidence"]["request"]["artifact_ref"]
        check = SP.make_check(s, comparison=cid, candidate=trial["candidates"]["baseline"], case_id="case-trap", output_ref=out,
            evaluator_sha256=spec["evaluator"]["sha256"], checker=B.CHECKER, independence_key="s05-exact-mechanism", scope="scalar",
            output_type="scalar", value=1.0, unit=B.SCORE_UNIT, receipt_refs=[B._receipt_ref(s, rid)])
        report = {"comparison": cid, "frozen_ref": fref, "candidate": trial["candidates"]["baseline"], "case_id": "case-trap", "attempt": 1,
                  "evaluator": {k: spec["evaluator"][k] for k in ("identity", "version", "sha256")}, "status": "COMPLETED", "output_ref": out,
                  "check_refs": [check], "effort": {"calls": 0, "wall_s": ran["costs"]["wall_s"]}, "detail": {"job_id": jid}}
        with pytest.raises(ValueError, match="authenticated S05"):
            SP.ingest(s, cid, report)
        report["output_ref"] = s.put_artifact({"expected": "caller-supplied result"})
        with pytest.raises(ValueError, match="actual executed output"):
            SP.ingest(s, cid, report)
        # A second observation of the same real execution may not charge its
        # cumulative wall seconds again. The only valid added effort is zero.
        report["output_ref"] = out
        real_check = s.read_artifact(check)
        real_check["value"] = 0.0
        report["check_refs"] = [s.put_artifact(real_check)]
        SP.ingest(s, cid, report)
        report["attempt"] = 2
        with pytest.raises(ValueError, match="report cost"):
            SP.ingest(s, cid, report)
        report["effort"] = {"calls": 0, "wall_s": 0.0}
        SP.ingest(s, cid, report)
        assert SP.evaluate(s, cid)["effort"]["wall_s"] == ran["costs"]["wall_s"]
        fake = copy.deepcopy(body)
        fake["receipt"]["outcome"] = "accepted"
        s.set(V.PREFIX + rid, fake)
        with pytest.raises(ValueError):
            V.read_verdict(s, rid)
        assert SP.evaluate(s, cid)["decision"] == "INCONCLUSIVE"
        assert len(s.get("selection/outcomes/" + cid)) == 2
    finally:
        s.close()


def test_tamper_after_decision_invalidates_evaluation_activation_and_reuse(tmp_path):
    root, trial = new(tmp_path)
    cid = trial["comparison"]
    B.run(root, cid)
    s = Store(root)
    try:
        successful = next(r for r in reports(s, cid) if r["candidate"] == trial["candidates"]["challenger"])
        check = s.read_artifact(successful["check_refs"][0])
        body = s.read_artifact(check["receipt_refs"][0])
        fake = copy.deepcopy(s.get(V.PREFIX + body["id"]))
        fake["claim"]["artifact_digest"] = "0" * 64
        s.set(V.PREFIX + body["id"], fake)
        assert SP.evaluate(s, cid)["decision"] == "INCONCLUSIVE"
    finally:
        s.close()
    with pytest.raises(ValueError, match="no longer reproduces"):
        B.activate(root, cid)
    with pytest.raises(ValueError, match="no longer reproduces"):
        B.reuse(root, cid, later())


def test_source_drift_fails_before_any_effect_and_inspection_writes_nothing(tmp_path, monkeypatch):
    dep = tmp_path / "public-engineering-code-pin.py"
    dep.write_text("VERSION = 1\n")
    monkeypatch.setattr(B, "SOURCE_FILES", (*B.SOURCE_FILES, str(dep)))
    root, trial = new(tmp_path)
    dep.write_text("VERSION = 2\n")
    before = tree(root)
    view = B.inspect(root, trial["comparison"])
    assert view["evaluation"]["decision"] == "INCONCLUSIVE" and view["problems"]
    assert tree(root) == before
    with pytest.raises(ValueError, match="source drift"):
        B.run(root, trial["comparison"])
    assert not any(k.startswith(V.PREFIX) for k in rows(root))


def test_changed_recipe_fingerprint_or_input_invalidates_frozen_binding(tmp_path):
    root, trial = new(tmp_path)
    s = Store(root)
    try:
        jid = trial["jobs"]["challenger"]["case-trap"]
        binding = s.get(R.BIND + jid)
        binding["fingerprints"]["qualification"] = "0" * 64
        s.set(R.BIND + jid, binding)
    finally:
        s.close()
    with pytest.raises(ValueError, match="immutable authority"):
        B.run(root, trial["comparison"])
    assert B.inspect(root, trial["comparison"])["evaluation"]["decision"] == "INCONCLUSIVE"


def test_cannot_retrofit_executed_jobs_or_move_freeze_after_effects(tmp_path):
    root, trial = new(tmp_path)
    cid = trial["comparison"]
    R.run(root, trial["jobs"]["baseline"]["case-trap"])
    s = Store(root)
    try:
        spec, _ = SP.frozen(s, cid)
        # Removing the owner seal cannot turn previously executed jobs into
        # preregistered work, even though all frozen documents still match.
        s.db.execute("DELETE FROM events WHERE job_id=? AND state=?", (cid, B.SEAL_EVENT))
        with pytest.raises(ValueError, match="already-executed"):
            B.validate_freeze(s, spec)
        s.record_evidence(cid, B.SEAL_EVENT, {"comparison": cid, "frozen_ref": f"artifacts/{cid}.json"})
        with pytest.raises(ValueError, match="predates freeze"):
            B.validate_chronology(s, spec)
    finally:
        s.close()


def test_fixture_opt_in_no_relabel_no_theme_authority_and_readonly_missing(tmp_path, monkeypatch):
    unrelated = tmp_path / "unrelated"
    s = Store(unrelated)
    s.set("existing", "unrelated evidence")
    s.close()
    before = tree(unrelated)
    with pytest.raises(ValueError, match="relabel"):
        B.initialize(unrelated, label="fixture")
    assert tree(unrelated) == before
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE")
    missing = tmp_path / "missing"
    with pytest.raises(ValueError, match="HIVE_RESOURCE_FIXTURE"):
        B.initialize(missing, label="fixture")
    assert not missing.exists()
    with pytest.raises(FileNotFoundError):
        B.inspect(missing, "0" * 64)
    assert not missing.exists()
    p = plan()
    key = B.validate_plan(p)
    for slot in ("slot:position:S01", "slot:position:S15"):
        assert B.slot_binding(slot, key, "PRACTICE")["champion_key"] == key
    p["pack"] = "greek"
    with pytest.raises(ValueError, match="unsupported fields"):
        B.validate_plan(p)


def test_refuse_unsupported_recipe_and_reuse_of_comparison_input_before_effects(tmp_path):
    p = plan()
    p["arms"][1]["recipe"]["template"] = "hive:rcp:RCP03"
    root = tmp_path / "fixture"
    B.initialize(root, label="refusal fixture")
    with pytest.raises(ValueError, match="runtime refuses|topology"):
        B.freeze(root, p)
    assert not any(k.startswith(R.BIND) for k in rows(root))
    assert list(root.with_name(root.name + ".trial-inputs").iterdir()) == []


def test_installed_snapshot_resolves_module_and_packaged_config_without_git(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "_SOURCE_LAYOUT", False)
    monkeypatch.setattr(B, "ROOT", tmp_path / "no-repo")
    def no_git(*args, **kwargs):
        pytest.fail("installed snapshot must not invoke repository git")
    monkeypatch.setattr(B.subprocess, "run", no_git)
    snapshot = B.source_snapshot()
    assert snapshot["layout"] == "installed_byte_snapshot"
    assert snapshot["git_commit"] is snapshot["dirty"] is None
    assert snapshot["source_files"]["src/hive/pantheon_runtime.py"] == hashlib.sha256(Path(R.__file__).read_bytes()).hexdigest()
    assert B._source_path("configs/pantheon-verifiers.yaml") == B.config_path("pantheon-verifiers.yaml")


def test_trial_index_cannot_reroute_a_frozen_arm_or_change_method(tmp_path):
    root, trial = new(tmp_path)
    cid = trial["comparison"]
    s = Store(root)
    try:
        forged = copy.deepcopy(trial)
        forged["jobs"]["baseline"]["case-trap"] = trial["jobs"]["challenger"]["case-retain"]
        s.set(B.PREFIX + cid, s.put_artifact(forged))
    finally:
        s.close()
    with pytest.raises(ValueError, match="job routing differs"):
        B.run(root, cid)
    s = Store(root)
    try:
        forged = copy.deepcopy(trial)
        changed = plan()
        changed["arms"][1]["payload_settings"]["method"] = "naive_substring"
        forged["plan_ref"] = s.put_artifact(changed)
        s.set(B.PREFIX + cid, s.put_artifact(forged))
    finally:
        s.close()
    with pytest.raises(ValueError, match="method differs"):
        B.run(root, cid)
    assert not any(k.startswith(V.PREFIX) for k in rows(root))


def test_paused_trial_resumes_existing_jobs_without_duplicate_effects_or_costs(tmp_path):
    root, trial = new(tmp_path)
    cid = trial["comparison"]
    jid = trial["jobs"]["baseline"]["case-trap"]
    pause = R.halt(root, jid, intent_id="trial-pause", reason="public fixture restart check")
    partial = B.run(root, cid)
    assert partial["evaluation"]["decision"] == "INCONCLUSIVE" and partial["evaluation"]["unknown"]
    assert partial["no_gain"] is None and partial["metrics"]["baseline"]["p_correct_completed"] is None
    R.resume(root, jid, pause_intent=pause["held_pause"])
    complete = B.run(root, cid)
    assert complete["evaluation"]["decision"] == "SELECTED"
    assert len((root / "workorder-usage.jsonl").read_text().splitlines()) == 4
    saved = rows(root)
    assert sum(k.startswith(R.BIND) for k in saved) == sum(k.startswith(V.PREFIX) for k in saved) == 4
    actual_wall = sum(R.inspect_bound(root, job)["costs"]["wall_s"] for jobs in trial["jobs"].values() for job in jobs.values())
    assert complete["costs"]["wall_s"] == pytest.approx(actual_wall)


def test_isolated_installed_layout_runs_standalone_and_integrated_cli(tmp_path):
    # Exercise actual relocated modules/defaults, not a monkeypatched positive
    # snapshot. The packaging owner separately builds/verifies the wheel.
    site = tmp_path / "site"
    pkg = site / "hive"
    shutil.copytree(ROOT / "src/hive", pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    data = pkg / "_data"
    data.mkdir(exist_ok=True)
    for name in ("slots.yaml", "pantheon-capabilities.yaml", "pantheon-verifiers.yaml", "agent_context_policy.yaml", "capability_types.json"):
        shutil.copy2(ROOT / "configs" / name, data / name)
    shutil.copytree(EXAMPLE, data / "pantheon-trial-example")
    shutil.copytree(ROOT / "configs/theme-packs", data / "theme-packs")
    root = tmp_path / "installed-fixture"
    env = dict(os.environ, PYTHONPATH=str(site), PYTHONDONTWRITEBYTECODE="1")
    def command(*args, integrated=False):
        base = [sys.executable, "-m", "hive" if integrated else "hive.pantheon_trials", "--store", str(root)]
        if integrated:
            base += ["pantheon", "trials"]
        child = subprocess.run([*base, *args], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=180)
        assert child.returncode == 0, child.stdout + child.stderr
        return json.loads(child.stdout)
    plan_file = str(data / "pantheon-trial-example/plan.json")
    assert command("validate", "--plan", plan_file, integrated=True)["valid"]
    command("init", "--label", "isolated installed public synthetic fixture")
    trial = command("freeze", "--plan", plan_file)
    cid = trial["comparison"]
    result = command("run", cid)
    assert result["evaluation"]["decision"] == "SELECTED"
    activated = command("activate", cid)
    reused = command("reuse", cid, "--case", str(data / "pantheon-trial-example/later-public.json"))
    assert reused["acceptance"]["verified"] and reused["costs"]["model_calls"] == 0
    before = tree(root)
    assert command("inspect", cid, integrated=True)["reuse"][0]["accepted_now"]
    assert tree(root) == before
    assert command("rollback", "--target", activated["incumbent_checkpoint"], "--expected-current", activated["checkpoint"])["active"] == trial["candidates"]["baseline"]
    s = SP.open_readonly(root)
    try:
        source = s.read_artifact(trial["source_manifest_ref"])
        assert source["layout"] == "installed_byte_snapshot" and source["git_commit"] is source["dirty"] is None
        assert source["source_files"]["src/hive/work_orders.py"] == hashlib.sha256(Path(W.__file__).read_bytes()).hexdigest()
    finally:
        s.close()
