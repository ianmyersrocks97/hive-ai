"""Synthetic development fixtures only; real local tools, disposable Stores.

No evaluator holdout, canonical runtime Store, model or network is accessed.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from hive import pantheon_contracts as PC
from hive import pantheon_verification as V
from hive import work_orders as W
from hive.storage import Store


@pytest.fixture
def executed(tmp_path, monkeypatch):
    from hive import disk_admission as disk
    monkeypatch.setattr(disk, "free_bytes", lambda _: 8 << 30)
    source = tmp_path / "synthetic-site"
    source.mkdir()
    (source / "index.html").write_text("<html><body>synthetic verifier fixture</body></html>", encoding="utf-8")
    root = tmp_path / "state"
    job = W.submit(root, {"goal": "Synthetic development JSON report fixture", "input": str(source),
                          "steps": [{"capability": "site.audit"}], "wall_s": 60})
    done = W.run_job(root, job["job_id"])
    assert done["state"] == "VERIFIED", done.get("blocker")
    store = Store(root)
    try:
        yield store, done, source
    finally:
        store.close()


def snapshot(store):
    return ([tuple(r) for r in store.db.execute("SELECT key,value FROM kv ORDER BY key")],
            [tuple(r) for r in store.db.execute("SELECT * FROM events ORDER BY seq")],
            sorted((p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in store.artifacts.iterdir()))


def issue(executed, *, fields=None, reference=None):
    store, job, _ = executed
    refs = []
    if reference is None:
        verifier = V.SUPPORTED[0]
        contract = {"kind": "json-required-fields", "required_fields": fields or ["references"]}
    else:
        verifier = V.SUPPORTED[1]
        refs = [store.put_artifact(reference)]
        contract = {"kind": "exact-json-reference", "reference_ref": refs[0], "reference_kind": "synthetic_fixture"}
    acceptance = store.put_artifact(contract)
    result = V.verify_bound_step(store, job["job_id"], 1, "audit.json", verifier_id=verifier, acceptance_ref=acceptance, input_refs=refs)
    return result


def test_registered_success_refutation_readonly_and_idempotent_restart(executed):
    store, _, _ = executed
    result = issue(executed)
    assert result["claim"]["markers"] == ["VER"]
    assert result["receipt"]["issuer"] == "slot:position:S05"
    assert V.validate_stored_claim(store, result["claim"]) == result["claim"]
    request = result["evidence"]["request"]
    before = snapshot(store)
    assert V.verify(store, **request) == result
    assert V.read_verdict(store, result["id"]) == result
    assert V.status(store)["verdicts"][0]["markers"] == ["VER"]
    assert V.authority(store).resolver(result["id"]) == result["receipt"]
    assert snapshot(store) == before
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    code = ("import json,sys; from hive.storage import Store; from hive import pantheon_verification as v; "
            "s=Store(sys.argv[1]); r=v.read_verdict(s,sys.argv[2]); "
            "assert v.verify(s,**r['evidence']['request'])==r; "
            "assert v.authority(sys.argv[1]).resolver(sys.argv[2])==r['receipt']; "
            "print(json.dumps(r['claim']['markers'])); s.close()")
    proc = subprocess.run([sys.executable, "-c", code, str(store.root), result["id"]], env=env,
                          capture_output=True, text=True, timeout=40)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == ["VER"]
    assert snapshot(store) == before
    false = issue(executed, fields=["definitely_absent_synthetic_field"])
    assert false["receipt"]["outcome"] == "refuted" and false["claim"]["markers"] == ["REF"]
    assert V.read_verdict(store, false["id"])["claim"]["markers"] == ["REF"]


def test_exact_reference_success_and_false_output(executed):
    store, job, _ = executed
    output = json.loads((Path(job["steps"][0]["accepted"]).parent / "audit.json").read_text(encoding="utf-8"))
    assert issue(executed, reference=output)["claim"]["markers"] == ["VER"]
    rejected = issue(executed, reference={"synthetic": "wrong expected report"})
    assert rejected["claim"]["markers"] == ["REF"]
    assert rejected["evidence"]["check"]["details"]["reference_kind"] == "synthetic_fixture"


@pytest.mark.parametrize("fields,marker", [(["references"], "VER"), (["absent_fixture_field"], "REF")])
def test_step_verdict_identity_survives_later_step_observations(tmp_path, monkeypatch, fields, marker):
    from hive import disk_admission as disk
    monkeypatch.setattr(disk, "free_bytes", lambda _: 8 << 30)
    source = tmp_path / "synthetic-site"
    source.mkdir()
    (source / "index.html").write_text("<p>step-local receipt fixture</p>", encoding="utf-8")
    root = tmp_path / "state"
    job = W.submit(root, {"goal": "Stable step verification after checkpoint", "input": str(source),
                          "steps": [{"capability": "site.audit"}, {"capability": "site.audit"}], "wall_s": 60})
    first = W.run_job(root, job["job_id"], max_steps=1)
    assert first["cursor"] == 1
    store = Store(root)
    try:
        before = issue((store, first, source), fields=fields)
        assert before["claim"]["markers"] == [marker]
        done = W.run_job(store, job["job_id"])
        assert done["state"] == "VERIFIED" and done["cursor"] == 2
        frozen = snapshot(store)
        assert issue((store, done, source), fields=fields) == before
        assert V.read_verdict(store, before["id"]) == before
        assert len(V.status(store)["verdicts"]) == 1
        assert snapshot(store) == frozen
    finally:
        store.close()


@pytest.mark.parametrize("edit", [
    lambda c: c.update(markers=["VER"]),
    lambda c: c.update(verification={"verdict_id": "hive:verdict:forged"}),
    lambda c: c.update(scope={"property": "all factual truth"}),
    lambda c: c.update(artifact_digest="0" * 64),
    lambda c: c.update(artifact_revision=2),
    lambda c: c.update(evidence_ids=["hive:evidence:invented"]),
])
def test_forged_claims_cannot_issue(executed, edit):
    store, _, _ = executed
    valid = issue(executed)
    request = copy.deepcopy(valid["evidence"]["request"])
    edit(request["claim"])
    before = snapshot(store)
    with pytest.raises((V.VerificationError, PC.ContractError)):
        V.verify(store, **request)
    assert snapshot(store) == before


def test_forged_receipt_rows_and_mutated_claim_rejected(executed):
    store, _, _ = executed
    valid = issue(executed)
    fake = copy.deepcopy(valid)
    fake["id"] = "hive:verdict:" + "a" * 64
    store.set(V.PREFIX + fake["id"], fake)
    assert V.authority(store).resolver(fake["id"]) is None
    key = V.PREFIX + valid["id"]
    corrupted = store.get(key)
    corrupted["receipt"]["outcome"] = "refuted"
    store.set(key, corrupted)
    with pytest.raises(V.VerificationError, match="immutable"):
        V.read_verdict(store, valid["id"])
    claim = copy.deepcopy(valid["claim"])
    claim["artifact_revision"] += 1
    with pytest.raises(V.VerificationError):
        V.validate_stored_claim(store, claim)


@pytest.mark.parametrize("which", ["output", "input", "acceptance", "snapshot", "reference", "producer_receipt"])
def test_content_source_or_output_drift_invalidates_without_writes(executed, which):
    store, job, source = executed
    result = issue(executed, reference={"synthetic": True}) if which == "reference" else issue(executed)
    request = result["evidence"]["request"]
    if which == "output":
        (Path(job["steps"][0]["accepted"]).parent / "audit.json").write_text('{}', encoding="utf-8")
    elif which == "input":
        (source / "index.html").write_text("source changed", encoding="utf-8")
    else:
        ref = request[{"acceptance": "acceptance_ref", "snapshot": "artifact_ref", "producer_receipt": "producer_receipt_ref"}.get(which, "input_refs")]
        if which == "reference":
            ref = ref[0]
        (store.root / ref).write_text("{}", encoding="utf-8")
    before = snapshot(store)
    assert V.authority(store).resolver(result["id"]) is None
    assert V.status(store, result["id"])["verdicts"][0]["status"] == "invalid"
    assert snapshot(store) == before


def test_revoked_registry_and_verifier_source_drift_fail_closed(executed, tmp_path, monkeypatch):
    store, _, _ = executed
    result = issue(executed)
    reg = yaml.safe_load(V.REGISTRY.read_text(encoding="utf-8"))
    reg["verifiers"][0]["status"] = "revoked"
    path = tmp_path / "revoked.yaml"
    path.write_text(yaml.safe_dump(reg), encoding="utf-8")
    monkeypatch.setattr(V, "REGISTRY", path)
    before = snapshot(store)
    assert V.authority(store).resolver(result["id"]) is None
    with pytest.raises(V.VerificationError):
        V.verify(store, **result["evidence"]["request"])
    assert snapshot(store) == before
    reg["verifiers"][0]["status"] = "active"
    reg["implementation_sha256"] = "0" * 64
    path.write_text(yaml.safe_dump(reg), encoding="utf-8")
    assert V.authority(store).resolver(result["id"]) is None


def test_missing_producer_pins_counterfeit_execution_and_same_checker_fail_closed(executed, monkeypatch):
    store, _, _ = executed
    result = issue(executed)
    request = copy.deepcopy(result["evidence"]["request"])
    # A caller's superficially plausible producer mapping has no canonical event.
    request["producer_receipt_ref"] = store.put_artifact({"job_id": "forged", "steps": [], "producer_lineage": "producer:other"})
    with pytest.raises(V.VerificationError):
        V.verify(store, **request)
    original = W._selected
    monkeypatch.setattr(W, "_tools_now", lambda *args: None)
    for pins in ({}, {V.__file__: hashlib.sha256(Path(V.__file__).read_bytes()).hexdigest()}):
        def selected(*args, pins=pins):
            projection, descriptor = original(*args)
            return projection, dict(descriptor, source_pins=pins)
        monkeypatch.setattr(W, "_selected", selected)
        with pytest.raises(V.VerificationError):
            V.verify(store, **result["evidence"]["request"])


def test_inventory_unknown_states_and_no_store_creation(tmp_path):
    catalog = V.list_verifiers()
    assert len(catalog["verifiers"]) == 3 and set(V.SUPPORTED) == {v["id"] for v in catalog["verifiers"]}
    assert catalog["unsupported"]["C03_broad_source_behavior"] == "UNKNOWN"
    assert catalog["unsupported"]["C20_semantic_recognition"] == "UNKNOWN"
    assert V.describe_verifier(V.SUPPORTED[0])["method"] == "exact_scoped"
    with pytest.raises(V.VerificationError):
        V.describe_verifier("verifier:unknown@v1")
    target = tmp_path / "absent"
    assert V.authority(target).resolver("hive:verdict:" + "a" * 64) is None
    assert not target.exists()
    with pytest.raises(V.VerificationError):
        V.authority({"forged": "mapping"})


def test_counterfeit_outcome_even_with_consistent_owner_row_and_event_is_rejected(executed):
    store, _, _ = executed
    valid = issue(executed)
    fake = copy.deepcopy(valid)
    fake["id"] = "hive:verdict:" + "b" * 64
    fake["receipt"].update(id=fake["id"], outcome="refuted")
    fake["claim"]["verification"]["verdict_id"] = fake["id"]
    fake["claim"]["markers"] = ["REF"]
    key = V.PREFIX + fake["id"]
    store.db.execute("BEGIN IMMEDIATE")
    store.commit_in_txn(key, fence=None, event_id="counterfeit-fixture", event_type=V.EVENT,
                        mutate=lambda row: row.update(fake), job_id=key, create=True)
    store.db.execute("COMMIT")
    before = snapshot(store)
    with pytest.raises(V.VerificationError, match="counterfeit"):
        V.read_verdict(store, fake["id"])
    assert V.authority(store).resolver(fake["id"]) is None
    assert snapshot(store) == before


def test_current_code_fingerprint_drift_and_producer_descriptor_drift(executed, monkeypatch):
    store, _, _ = executed
    result = issue(executed)
    original = V._code_pins
    changed = original()
    changed[0]["sha256"] = "f" * 64
    monkeypatch.setattr(V, "_code_pins", lambda: changed)
    before = snapshot(store)
    assert V.authority(store).resolver(result["id"]) is None
    monkeypatch.setattr(V, "_code_pins", original)
    original_current = W.current_snapshot

    def changed_descriptor(*args, **kwargs):
        snap = original_current(*args, **kwargs)
        # Simulate fresh observed source drift, not an acceptance caller flag.
        snap["tools"]["site.audit"]["source_pins"]["hive/site_tools.py"] = "e" * 64
        return snap

    monkeypatch.setattr(W, "current_snapshot", changed_descriptor)
    assert V.authority(store).resolver(result["id"]) is None
    assert snapshot(store) == before


def test_scoped_revision_cannot_be_relabelled(executed):
    store, _, _ = executed
    result = issue(executed)
    changed = copy.deepcopy(result["claim"])
    changed["artifact_revision"] += 1
    with pytest.raises(V.VerificationError):
        V.validate_stored_claim(store, changed)
    for changed in (dict(result["claim"], scope="broader truth"), dict(result["claim"], claim_id="hive:claim:other")):
        with pytest.raises(PC.ContractError):
            PC.validate_claim(changed, authority=V.authority(store))


def test_actual_registered_producer_source_drift(tmp_path, monkeypatch):
    from hive import disk_admission as disk
    monkeypatch.setattr(disk, "free_bytes", lambda _: 8 << 30)
    source = tmp_path / "synthetic-input"
    source.mkdir()
    (source / "input.txt").write_text("synthetic development case", encoding="utf-8")
    script = tmp_path / "synthetic_producer.py"
    script.write_text("""import json,sys
from pathlib import Path
p=json.load(sys.stdin)
if sys.argv[1]=='produce':
    Path(p['artifact']).write_text(json.dumps({'synthetic':42}))
else:
    print(json.dumps({'ok':True,'discrepancy':'','facts':{'synthetic_fixture':True}}))
""", encoding="utf-8")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"capabilities": {"synthetic": {
        "file": "output.json", "expect": "synthetic fixture only", "repeat_safe": True,
        "actions": {"produce": ["{python}", script.name, "produce"]},
        "verify": ["{python}", script.name, "observe"]}}}), encoding="utf-8")
    root = tmp_path / "state"
    job = W.submit(root, {"goal": "Synthetic source drift fixture", "input": str(source),
                          "steps": [{"capability": "synthetic"}], "wall_s": 60}, registry)
    done = W.run_job(root, job["job_id"])
    assert done["state"] == "VERIFIED", done.get("blocker")
    store = Store(root)
    try:
        acceptance_ref = store.put_artifact({"kind": "json-required-fields", "required_fields": ["synthetic"]})
        result = V.verify_bound_step(store, job["job_id"], 1, "output.json", verifier_id=V.SUPPORTED[0], acceptance_ref=acceptance_ref)
        assert result["claim"]["markers"] == ["VER"]
        script.write_text(script.read_text(encoding="utf-8") + "\n# source changed\n", encoding="utf-8")
        before = snapshot(store)
        assert V.authority(store).resolver(result["id"]) is None
        assert snapshot(store) == before
    finally:
        store.close()
