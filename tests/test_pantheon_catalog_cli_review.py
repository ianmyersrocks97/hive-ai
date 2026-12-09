"""Independent correctness regressions; synthetic fixtures, no external operations.

Expected contracts deliberately remain ordinary assertions: unresolved defects fail.
"""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from hive import pantheon_catalog as C
from hive.selection_pipeline import open_readonly
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "configs/pantheon-example"
PUBLIC = ROOT / "build/unified-v4-20261208/public-evidence"
BOOT = "from hive import disk_admission as d; d.free_bytes=lambda p: 8<<30; from hive.cli import main; raise SystemExit(main())"


def env():
    return dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1",
                PYTHONIOENCODING="utf-8", HIVE_RESOURCE_FIXTURE="1", HIVE_RUNTIME_PROFILE="development")


def call(store, *args, cwd=ROOT):
    return subprocess.run([sys.executable, "-B", "-c", BOOT, "--store", str(store), "pantheon", *map(str, args)],
                          cwd=cwd, env=env(), capture_output=True, text=True, timeout=120)


def ok(store, *args):
    p = call(store, *args)
    assert p.returncode == 0, (p.stdout, p.stderr)
    return json.loads(p.stdout)


def write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


def imported(category="Text", tsv_category=None):
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=C.CSV_REQUIRED)
    w.writeheader()
    w.writerow(dict.fromkeys(C.CSV_REQUIRED, "") | {"id": "fixture/model", "category": category,
                "publisher": "Fixture", "parameters_est": "10", "license_hint": "MIT"})
    tsv = None if tsv_category is None else ("# category|id|params_m\n" + tsv_category + "|fixture/model|0.00001\n").encode()
    return C.build_catalog(csv_bytes=buf.getvalue().encode(), tsv_bytes=tsv)


@pytest.mark.parametrize("change", [
    {"license_verified": "false"}, {"runtime_verified": "false"},
    {"quantization": None}, {"quantization": ""}, {"profile_fit": False},
    {"profile_fit": None}, {"trust": "unknown"}, {"trust": "quarantined"}, {"conflicted": True},
])
def test_fit_rejects_unproven_or_failed_gates(change):
    record = {"model_id": "fixture/model", "installation": "observed", "license_verified": True,
              "runtime_verified": True, "quantization": "Q4_K_M", "profile_fit": "fit", "trust": "verified", "conflicted": False}
    result = C.evaluate_fit(record | change)
    assert result["eligible"] is False, result


def test_cross_source_disagreement_marks_model_conflicted():
    catalog = imported(tsv_category="Vision")
    assert catalog["conflicts"][0]["field"] == "category"
    assert catalog["models"][0]["conflicted"] is True


def test_later_sources_disagreement_survives_empty_primary():
    # Directly exercise reconciliation using exactly the parsed row shape; no DB is necessary.
    parsed = []
    for source, value in [("csv", None), ("tsv", "Text"), ("sqlite", "Vision")]:
        parsed.append({"records": [{"id": "fixture/model", "category": value, "source_ids": [source]}]})
    _, conflicts = C._reconcile(parsed)
    assert any(c.get("field") == "category" for c in conflicts), conflicts


@pytest.mark.parametrize("kwargs", [{"max_params": True}, {"max_params": 1.5}, {"category": 17}])
def test_library_filters_require_strict_types(kwargs):
    with pytest.raises((C.CatalogError, TypeError, ValueError)):
        C.query(imported(), **kwargs)


def test_library_license_filter_requires_boolean_evidence():
    catalog = imported()
    catalog["models"][0]["license_verified"] = "false"
    assert C.query(catalog, require_license="MIT") == []


@pytest.mark.parametrize("exporter", [C.public_inventory, lambda i: json.loads(C.write_public_export(imported(), i))["inventory"]])
def test_public_inventory_projects_nested_fields(exporter):
    i = C.read_installed_inventory([], machine={"cpu_count": 1})
    secret = "C:/synthetic-private-fixture/owner-secret.txt"
    i["machine"]["private_path"] = secret
    i["counts"]["private_path"] = secret
    i["evidence"]["private_path"] = secret
    i["unknown_counts"]["private_path"] = secret
    i["skipped"] = [{"label": "absent", "reason": "missing_or_not_directory", "private_path": secret}]
    i["roots"] = [{"root_label": "models", "files": 1, "bytes": 1, "truncated": False,
                   "entries": [{"name": "fixture.gguf", "format": "gguf", "bytes": 1, "private_path": secret}]}]
    assert secret not in json.dumps(exporter(i))


def test_inventory_file_budget_is_shared_across_directories(tmp_path):
    root = tmp_path / "models"
    for n in range(3):
        d = root / str(n)
        d.mkdir(parents=True)
        for m in range(3):
            (d / f"{m}.gguf").write_bytes(b"fixture")
    inv = C.read_installed_inventory([root], machine={}, max_listed=2)
    assert inv["counts"]["model_files_observed"] <= 2, inv


@pytest.mark.parametrize("limit", [-1, True])
def test_inventory_requires_positive_integer_limit(tmp_path, limit):
    (tmp_path / "fixture.gguf").write_bytes(b"fixture")
    with pytest.raises((C.CatalogError, TypeError, ValueError)):
        C.read_installed_inventory([tmp_path], machine={}, max_listed=limit)


def test_inventory_zero_budget_observes_nothing(tmp_path):
    (tmp_path / "fixture.gguf").write_bytes(b"fixture")
    inv = C.read_installed_inventory([tmp_path], machine={}, max_listed=0)
    assert inv["counts"]["model_files_observed"] == 0, inv


@pytest.mark.parametrize("nested", [False, True])
def test_inventory_does_not_follow_disposable_junction(tmp_path, nested):
    root, outside = tmp_path / "models", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "fixture.gguf").write_bytes(b"synthetic weights only")
    parent = root / "publisher" if nested else root
    parent.mkdir(exist_ok=True)
    linked = parent / "linked"
    p = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(linked), str(outside)],
                       cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert p.returncode == 0, (p.stdout, p.stderr)
    assert linked.lstat().st_file_attributes & 0x400
    inv = C.read_installed_inventory([root], machine={})
    assert inv["counts"]["model_files_observed"] == 0, inv


def test_metadata_scan_never_opens_weight_bytes(tmp_path, monkeypatch):
    (tmp_path / "fixture.gguf").write_bytes(b"synthetic")
    original = Path.open
    def guarded(path, *args, **kwargs):
        assert path.suffix not in C.MODEL_SUFFIXES, "weight content opened"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", guarded)
    assert C.read_installed_inventory([tmp_path], machine={})["counts"]["model_files_observed"] == 1


def test_catalog_sort_and_unknowns_stay_stable():
    catalog = imported()
    record = catalog["models"][0]
    assert record["installation"] == "not_observed" and record["trust"] == "unknown"
    assert record["license_verified"] is False and record["runtime_verified"] is False
    assert C.query(catalog, max_params=0) == []
    assert C.catalog_json(catalog) == C.catalog_json(catalog)
    parsed = [{"records": [{"id": key, "source_ids": ["fixture"]} for key in ["z/model", "a/model"]]}]
    assert [r["model_id"] for r in C._reconcile(parsed)[0]] == ["a/model", "z/model"]


def test_cli_untrusted_catalog_cannot_claim_verified_license(tmp_path):
    catalog = imported()
    catalog["models"][0].update(license_verified=True, installation="observed", runtime_verified=True,
                                  trust="verified", eligible=True, arbitrary_authority={"grant": "fixture"})
    path = write(tmp_path / "catalog.json", catalog)
    p = call(tmp_path / "absent", "catalog", "query", "--path", path, "--require-license", "MIT")
    # A metadata-only path may refuse claimed authority or keep it unverified, never authenticate it by echo.
    assert p.returncode == 2 or (p.returncode == 0 and json.loads(p.stdout)["models"] == []), (p.stdout, p.stderr)
    assert not (tmp_path / "absent").exists()


def test_cli_unknown_fields_rejected_in_catalog(tmp_path):
    path = write(tmp_path / "catalog.json", {"schema": C.SCHEMA, "models": [
        {"model_id": "fixture/model", "license_verified": False, "permissions": {"grant": True}}]})
    p = call(tmp_path / "absent", "catalog", "list", "--path", path)
    assert p.returncode == 2, p.stdout


def test_installed_defaults_ignore_unrelated_site_packages_configs(tmp_path):
    site = tmp_path / "site-packages"
    package = site / "hive"
    (package / "_data").mkdir(parents=True)
    (package / "__init__.py").write_text("")
    shutil.copyfile(ROOT / "src/hive/resources.py", package / "resources.py")
    (package / "_data/fixture.json").write_text('{"origin":"packaged"}')
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/fixture.json").write_text('{"origin":"unrelated"}')
    e = env() | {"PYTHONPATH": str(site)}
    p = subprocess.run([sys.executable, "-B", "-c", "from hive.resources import config_path; print(config_path('fixture.json').read_text())"],
                       cwd=tmp_path, env=e, capture_output=True, text=True, timeout=10)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["origin"] == "packaged", p.stdout


def test_cli_defaults_ignore_unrelated_cwd_and_readonly_missing_store(tmp_path):
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/pantheon-model-catalog.json").write_text("not JSON")
    p = call(tmp_path / "absent", "catalog", "list", cwd=tmp_path)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["count"] == 338
    for args in [("list",), ("guide", "--job", "absent"), ("verifier", "status")]:
        assert call(tmp_path / "absent", *args).returncode == 2
    assert not (tmp_path / "absent").exists()


def test_cli_existing_store_readers_do_not_touch_any_file(tmp_path):
    store = tmp_path / "state"
    order = json.loads((EXAMPLE / "order.json").read_text())
    order["input"] = str(EXAMPLE / "site")
    job = ok(store, "submit", "--task", EXAMPLE / "task.json", "--recipe", EXAMPLE / "recipe.json",
             "--order", write(tmp_path / "order.json", order), "--intent-id", "independent-readonly")["job_id"]
    before = snapshot(store)
    for args in [("inspect", job, "--canonical"), ("list",), ("status", job), ("guide", "--job", job), ("verifier", "status")]:
        ok(store, *args)
        assert snapshot(store) == before, args
    acceptance = write(tmp_path / "acceptance.json", {"kind": "json-required-fields", "required_fields": ["references"]})
    p = call(store, "verify", job, "--step", 1, "--output-name", "audit.json", "--verifier", "verifier:json-required-fields@v1", "--acceptance", acceptance)
    assert p.returncode == 2, p.stdout
    assert snapshot(store) == before
    assert ok(store, "status", job)["state"] == "QUEUED"


def test_readonly_snapshot_reads_committed_wal_without_source_side_effects(tmp_path):
    store = Store(tmp_path / "wal-state")
    try:
        store.db.execute("PRAGMA wal_autocheckpoint=0")
        store.set("synthetic-snapshot", {"generation": 2})
        assert (store.root / "hive.sqlite3-wal").stat().st_size > 0
        before = snapshot(store.root)
        reader = open_readonly(store.root)
        try:
            assert reader.get("synthetic-snapshot") == {"generation": 2}
        finally:
            reader.close()
        assert snapshot(store.root) == before
    finally:
        store.close()


def test_projection_validation_failure_preserves_destination(tmp_path):
    output = tmp_path / "projection.json"
    output.write_bytes(b"previous output")
    p = call(tmp_path / "absent", "projection", "export", "--output", output,
             "--public-evidence-root", PUBLIC, "--source-head", "invalid")
    assert p.returncode == 2 and output.read_bytes() == b"previous output", (p.stdout, p.stderr)
    assert not (tmp_path / "absent").exists()

@pytest.mark.parametrize("raw", [
    '{"schema":"hive-pantheon-model-catalog-v1","schema":"hive-pantheon-model-catalog-v1","models":[]}',
    '{"schema":"hive-pantheon-model-catalog-v1","models":[{"model_id":"fixture/model","parameters_est":NaN}]}',
    '{"schema":"hive-pantheon-model-catalog-v1","models":[{"model_id":"fixture/model","parameters_est":true}]}',
])
def test_cli_malformed_catalog_is_refused_before_store_creation(tmp_path, raw):
    path = tmp_path / "bad.json"
    path.write_text(raw)
    p = call(tmp_path / "absent", "catalog", "list", "--path", path)
    assert p.returncode == 2, (p.stdout, p.stderr)
    assert not (tmp_path / "absent").exists()


def test_cli_catalog_byte_bound_is_enforced(tmp_path):
    path = tmp_path / "oversized.json"
    path.write_bytes(b" " * (16 * 1024 * 1024 + 1))
    p = call(tmp_path / "absent", "catalog", "list", "--path", path)
    assert p.returncode == 2 and "bounded input limit" in p.stderr, (p.stdout, p.stderr)
    assert not (tmp_path / "absent").exists()
