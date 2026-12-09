"""Coverage is a pure association report, not an admission or readiness path."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from hive import pantheon_coverage as C

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "build/unified-v4-20261208/public-evidence/implementation/cohesive-20261206/capability-inventory.json"
INVENTORY_SHA = "3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b"


@pytest.fixture(scope="module")
def report():
    return C.reconcile()


def inventory():
    return C.read_json(PUBLIC)[0]


def links(**changes):
    return {"schema": C.MAPPING_SCHEMA, "authority_ref": "note:synthetic-associations",
            "inventory_links": [], "catalog_links": [], "registry_links": [], **changes}


def version(n, body=None, contract=None, provenance=None):
    return {"version": n, "statement_sha256": str(n) * 64,
            "impl_sha256": body or str(n) * 64, "contract_sha256": contract or str(n) * 64,
            "provenance": copy.deepcopy(provenance)}


def cap(name, current=3, versions=None, revoked=None):
    return {"cap_id": "registry:cap:" + name, "current_version": current,
            "versions": versions if versions is not None else [version(1), version(2), version(3)],
            "chain_revoked_versions": revoked or []}


def snapshot(caps=None, revoked=None):
    return {"schema": C.SNAPSHOT_SCHEMA, "as_of": "2026-12-08", "store_id": "synthetic-fixture",
            "capabilities": caps if caps is not None else [cap("alpha")], "revocations": revoked or []}


def revocation(version=3, scope="global", store_id=None, statement=None, body=None):
    return {"cap_id": "registry:cap:alpha", "version": version, "scope": scope,
            "store_id": store_id, "statement_sha256": statement, "impl_sha256": body}


def test_complete_scope_defaults_are_unknown(report):
    rows = report["coverage_rows"]
    assert len(rows) == 37
    assert {r["id"] for r in rows} == C.CAP_IDS | C.SYS_IDS
    assert all(r["readiness"] == r["registry_readiness"] == r["qualification"] == "UNKNOWN" and r["verifier"] == "NONE" for r in rows)
    assert report["inventory"]["counts"] is None
    assert report["inventory"]["rows"] is None
    assert report["registry"]["revocation_count"] is None
    assert report["registry"]["capabilities"] is None
    assert report["catalog"]["installation_observed_count"] is None
    assert report["authority"] == "NONE"


def test_all_catalog_candidates_retained_without_promotion(report):
    catalog = report["catalog"]
    assert catalog["candidate_count"] == 338 and catalog["conflict_count"] == 1
    models = catalog["candidates"]
    assert len({m["model_id"] for m in models}) == 338
    assert all(not m["eligible"] and m["installation"] == "not_observed" and m["qualification"] == "UNKNOWN" for m in models)
    assert all(not m["license_verified"] and not m["runtime_verified"] for m in models)
    conflicted = [m for m in models if m["conflicted"]]
    assert len(conflicted) == 1 and conflicted[0]["metadata_hint_target"] is None
    assert catalog["unmapped_category_count"] > 0
    assert all(m["registry_association"] == "not_reconciled" for m in models)
    assert all(m["metadata_hint_target"] is None for m in models if m["category"] == "reasoning")


def test_narrow_verifiers_and_fixture_registration_are_not_broad_qualification(report):
    implemented = [r for r in report["coverage_rows"] if r["tools"]]
    assert {r["id"] for r in implemented} == {"hive:cap:C02", "hive:cap:C03", "hive:cap:C07", "hive:cap:C08", "hive:cap:C09", "hive:cap:C20"}
    for r in implemented:
        assert len(r["tools"]) == len(r["fixtures"]) == 1
        assert len(r["scoped_verifier_candidates"]) == 3
        assert r["fixtures"][0]["case_count"] > 0 and not r["fixtures"][0]["executed"]
        for v in r["scoped_verifier_candidates"]:
            assert v["method"] == "exact_scoped" and v["supported_scope"]
            assert v["allowed_promotion_scope"].startswith("NONE") and v["calibration"] is None
            assert v["applies_to"] == [r["tools"][0]["tool_id"]]
        assert r["verifier"] == "NONE" and r["readiness"] == "UNKNOWN"
    assert all(not r["scoped_verifier_candidates"] for r in report["coverage_rows"] if not r["tools"])


def test_historical_inventory_distinct_namespaces_and_exact_file_pin():
    data, sha = C.read_json(PUBLIC)
    assert sha == INVENTORY_SHA
    p = C.reconcile(inventory=data, inventory_sha256=sha)
    inv = p["inventory"]
    assert inv["as_of"] == "2026-12-06" and inv["sha256"] == INVENTORY_SHA
    assert inv["counts"] == {"capability_rows": 48, "principle_rows": 15, "objective_rows": 12, "conditional_extensions": 3}
    assert {r["id"] for r in inv["rows"]} == C.INV_IDS
    assert all(r["association"] == "UNMAPPED" and r["target"] is None for r in inv["rows"])
    assert not (C.INV_IDS & (C.CAP_IDS | C.SYS_IDS))
    # C20 exists in BOTH source documents but never joins by the bare string.
    assert "inv:cap:C20" in C.INV_IDS and not any(r["inventory_refs"] for r in p["coverage_rows"])
    assert "historical_baseline_cells" not in json.dumps(p)


def test_explicit_links_only_associate_and_do_not_promote(report):
    mid = report["catalog"]["candidates"][0]["model_id"]
    mapping = links(inventory_links=[{"source": "inv:cap:C20", "target": "hive:cap:C03"}],
                    catalog_links=[{"model_id": mid, "target": "hive:sys:SYS05"}],
                    registry_links=[{"model_id": mid, "cap_id": "registry:cap:alpha"}])
    original = copy.deepcopy(mapping)
    p = C.reconcile(inventory=inventory(), links=mapping, registry_snapshot=snapshot())
    c03 = next(r for r in p["coverage_rows"] if r["id"] == "hive:cap:C03")
    c20 = next(r for r in p["coverage_rows"] if r["id"] == "hive:cap:C20")
    assert c03["inventory_refs"] == ["inv:cap:C20"] and not c20["inventory_refs"]
    assert p["catalog"]["candidates"][0]["registry_cap_id"] == "registry:cap:alpha"
    assert all(r["readiness"] == "UNKNOWN" for r in p["coverage_rows"])
    assert all(not m["eligible"] for m in p["catalog"]["candidates"])
    assert mapping == original


@pytest.mark.parametrize("source,target", [("C20", "hive:cap:C20"), ("inv:cap:C03", "hive:cap:C03"),
    ("inv:cap:C20", "C03"), ("inv:cap:C20", "hive:cap:C27"), ("inv:cap:C20", "hive:sys:SYS12"),
    ("inv:cap:C20", "inv:cap:C20")])
def test_short_ids_ranges_and_wrong_namespace_links_refused(source, target):
    with pytest.raises(C.CoverageError):
        C.reconcile(inventory=inventory(), links=links(inventory_links=[{"source": source, "target": target}]))


def test_missing_inventory_registry_targets_and_ambiguous_links_refused(report):
    row = {"source": "inv:cap:A01", "target": "hive:cap:C01"}
    for mapping in (links(inventory_links=[row]),
                    links(registry_links=[{"model_id": report["catalog"]["candidates"][0]["model_id"], "cap_id": "registry:cap:absent"}]),
                    links(catalog_links=[{"model_id": "invented/model", "target": "hive:cap:C01"}])):
        with pytest.raises(C.CoverageError):
            C.reconcile(links=mapping)
    for second in (row, {**row, "target": "hive:sys:SYS01"}):
        with pytest.raises(C.CoverageError):
            C.reconcile(inventory=inventory(), links=links(inventory_links=[row, second]))
    with pytest.raises(C.CoverageError):
        C.reconcile(links={"schema": C.MAPPING_SCHEMA})


def test_inventory_duplicate_foreign_and_missing_rows_refused():
    for mutate in (lambda d: d["capability_rows"].pop(),
                   lambda d: d["capability_rows"].__setitem__(0, d["capability_rows"][1]),
                   lambda d: d["capability_rows"][0].update(id="hive:cap:C01"),
                   lambda d: d["objective_rows"][0].update(id="P01")):
        d = inventory()
        mutate(d)
        with pytest.raises(C.CoverageError):
            C.validate_inventory(d)


def test_invented_catalog_authority_flags_cannot_promote():
    catalog = C.read_json(ROOT / "configs/pantheon-model-catalog.json")[0]
    for m in catalog["models"]:
        m.update(license_verified=True, runtime_verified=True, installation="observed", trust="verified", profile_fit="fit", quantization="Q4_K_M")
    p = C.reconcile(catalog=catalog)
    assert all(not m["eligible"] and not m["license_verified"] and m["installation"] == "not_observed" for m in p["catalog"]["candidates"])
    catalog["models"][0]["eligible"] = True
    with pytest.raises(ValueError):
        C.reconcile(catalog=catalog)


def test_snapshot_revocations_rollback_and_duplicate_bookkeeping():
    s = snapshot([cap("alpha", versions=[version(1), version(2), version(3, body="2" * 64)]),
                  cap("beta", current=1, versions=[version(1)]),
                  cap("gamma", current=1, versions=[version(1)])],
                 [revocation(version=2, body="2" * 64)])
    original = copy.deepcopy(s)
    p = C.registry_bookkeeping(s)
    a = p["capabilities"][0]
    assert a["reported_revoked_versions"] == [2, 3]
    assert a["reported_unrevoked_current_version"] is None
    assert a["reported_rollback_candidate"] == 1
    assert p["duplicate_groups"] == [{"cap_ids": ["registry:cap:beta", "registry:cap:gamma"], "match": "contract_sha256", "authority": "UNVERIFIED"}]
    assert p["authority"] == "UNVERIFIED" and all(not r["eligible"] for r in p["capabilities"])
    assert s == original


def test_store_revocation_scope_and_copied_statement_semantics():
    # A foreign Store's version alone does not revoke ours; exact statement
    # lineage does, even if copied. Same-body revocations remain cap-specific.
    s = snapshot(revoked=[revocation(scope="store", store_id="elsewhere")])
    a = C.registry_bookkeeping(s)["capabilities"][0]
    assert a["reported_unrevoked_current_version"] == 3 and a["reported_rollback_candidate"] == 2
    s["revocations"][0]["statement_sha256"] = "3" * 64
    a = C.registry_bookkeeping(s)["capabilities"][0]
    assert a["reported_unrevoked_current_version"] is None and a["reported_rollback_candidate"] == 2
    s["revocations"][0]["store_id"] = "synthetic-fixture"
    s["capabilities"].append(cap("beta"))
    s["revocations"][0]["impl_sha256"] = "3" * 64
    assert C.registry_bookkeeping(s)["capabilities"][1]["reported_unrevoked_current_version"] == 3


def test_complete_exact_provenance_duplicate_and_privacy():
    provenance = {"repo": "C:/private/credential-source", "revision": "token=never-print-this", "tree_sha256": "e" * 64}
    s = snapshot([cap("alpha", 1, [version(1, provenance=provenance)]),
                  cap("beta", 2, [version(2, provenance=provenance)])])
    p = C.registry_bookkeeping(s)
    assert p["duplicate_groups"][0]["match"] == "provenance"
    assert "private" not in json.dumps(p) and "never-print" not in json.dumps(p)
    s["capabilities"][1]["versions"][0]["provenance"]["revision"] = "different"
    assert not C.registry_bookkeeping(s)["duplicate_groups"]


@pytest.mark.parametrize("change", [lambda s: s["revocations"].append(revocation(scope="invented")),
    lambda s: s["capabilities"][0].update(current_version=999),
    lambda s: s["capabilities"].append(s["capabilities"][0]),
    lambda s: s["capabilities"][0].update(chain_revoked_versions=[999]),
    lambda s: s.update(eligible=True), lambda s: s.update(as_of="2026-02-30")])
def test_snapshot_unknown_malformed_and_invented_authority_fail_closed(change):
    s = snapshot()
    change(s)
    with pytest.raises(C.CoverageError):
        C.registry_bookkeeping(s)


def test_json_bound_duplicates_constants_and_missing_files(tmp_path):
    for raw in (b'{"schema":1,"schema":2}', b'{"x": NaN}', b'[' * 100 + b']' * 100,
                b'"' + b'a' * C.MAX_BYTES + b'"'):
        p = tmp_path / "input.json"
        p.write_bytes(raw)
        with pytest.raises(C.CoverageError):
            C.read_json(p)
    with pytest.raises(C.CoverageError):
        C.read_json(tmp_path / "not-present.json")


def test_catalog_paths_and_credentials_do_not_cross_public_output():
    catalog = C.read_json(ROOT / "configs/pantheon-model-catalog.json")[0]
    catalog["models"] = [{"model_id": "C:/private/secret-model", "category": "token=private-value", "source_ids": [], "conflicted": False}]
    catalog["conflicts"] = []
    catalog.pop("counts")
    p = C.reconcile(catalog=catalog)
    text = json.dumps(p)
    assert "C:/private" not in text and "secret-model" not in text and "private-value" not in text
    assert p["catalog"]["candidates"][0]["model_id"].startswith("redacted:sha256:")


def test_no_registry_authority_store_scan_or_process_execution(monkeypatch):
    from hive import capability_registry as registry
    from hive.storage import Store
    def forbidden(*args, **kwargs):
        raise AssertionError("coverage entered a mutating/probing execution path")
    for name in ("eligible_discovered", "find_duplicate", "rollback_target", "revocations", "record_revocation"):
        monkeypatch.setattr(registry, name, forbidden)
    monkeypatch.setattr(Store, "__init__", forbidden)
    monkeypatch.setattr(sqlite3, "connect", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(C.C, "read_installed_inventory", forbidden)
    p = C.reconcile(inventory=inventory(), registry_snapshot=snapshot())
    assert len(p["coverage_rows"]) == 37 and p["registry"]["authority"] == "UNVERIFIED"


def run_cli(tmp_path, *args, module="hive"):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1", HIVE_RESOURCE_FIXTURE="1", HIVE_RUNTIME_PROFILE="development", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", module, *map(str, args)], cwd=tmp_path,
                          env=env, capture_output=True, text=True, timeout=60)


def test_fresh_cli_default_ignores_global_store_and_preserves_every_byte(tmp_path):
    store = tmp_path / "explicit-fixture-store"
    store.mkdir()
    db = sqlite3.connect(store / "hive.sqlite3")
    db.execute("CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT)")
    db.execute("INSERT INTO kv VALUES ('fixture', 'unchanged')")
    db.commit()
    db.close()
    (store / "hive.sqlite3-wal").write_bytes(b"synthetic-sidecar")
    (store / "hive.sqlite3-shm").write_bytes(b"synthetic-shared-memory")
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in store.iterdir()}
    p = run_cli(tmp_path, "--store", store, "pantheon", "coverage")
    assert p.returncode == 0, p.stderr
    d = json.loads(p.stdout)
    assert len(d["coverage_rows"]) == 37 and d["registry"]["status"] == "unknown"
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in store.iterdir()}
    assert {p.name for p in tmp_path.iterdir()} == {store.name}


def test_fresh_cli_historical_inventory_mapping_and_standalone(tmp_path):
    p = run_cli(tmp_path, "pantheon", "coverage", "--inventory", PUBLIC)
    assert p.returncode == 0, p.stderr
    d = json.loads(p.stdout)
    assert d["inventory"]["sha256"] == INVENTORY_SHA and len(d["inventory"]["rows"]) == 48
    standalone = run_cli(tmp_path, "--inventory", PUBLIC, module="hive.pantheon_coverage")
    assert standalone.returncode == 0 and json.loads(standalone.stdout) == d
    mapping = tmp_path / "links.json"
    registry = tmp_path / "registry.json"
    mid = d["catalog"]["candidates"][0]["model_id"]
    mapping.write_text(json.dumps(links(inventory_links=[{"source": "inv:cap:C20", "target": "hive:cap:C03"}],
                                      registry_links=[{"model_id": mid, "cap_id": "registry:cap:alpha"}])))
    registry.write_text(json.dumps(snapshot()))
    linked = run_cli(tmp_path, "pantheon", "coverage", "--inventory", PUBLIC,
                     "--mapping", mapping, "--registry-snapshot", registry)
    assert linked.returncode == 0, linked.stderr
    linked = json.loads(linked.stdout)
    assert next(r for r in linked["coverage_rows"] if r["id"] == "hive:cap:C03")["inventory_refs"] == ["inv:cap:C20"]
    assert linked["catalog"]["candidates"][0]["registry_association"] == "reported_link"
    assert linked["registry"]["authority"] == "UNVERIFIED"
    for args in (("--mapping", tmp_path / "missing.json"), ("--inventory", tmp_path / "missing.json"), ("--registry-store", tmp_path / "absent")):
        p = run_cli(tmp_path, "pantheon", "coverage", *args)
        assert p.returncode == 2 and not p.stdout
    assert not (tmp_path / ".hive").exists()
