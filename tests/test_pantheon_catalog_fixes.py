"""Adversarial catalog/metadata fixtures; no real model paths or inference."""
import copy
import json
import os
from pathlib import Path
import subprocess

import pytest

from hive import pantheon_catalog as C


def candidate(**changes):
    return {"schema": C.SCHEMA, "models": [{"model_id": "fixture/model", "category": "Text",
            "license_hint": "MIT", "parameters_est": 10, **changes}]}


def inventory():
    return C.read_installed_inventory([], machine={"cpu_count": 2, "memory": {"total_bytes": 16},
                                                 "gpu": {"status": "not_probed", "devices": []}})


def test_affirmative_caller_flags_are_not_authenticated_feasibility():
    record = {"model_id": "fixture/model", "installation": "observed", "license_verified": True,
              "runtime_verified": True, "quantization": "Q4_K_M", "profile_fit": "fit", "trust": "verified",
              "conflicted": False, "policy": True, "resource_admission": True, "task_constraints": True}
    result = C.evaluate_fit(record)
    assert result["eligible"] is False
    assert "authenticated_feasibility_not_evaluated" in result["reasons"]
    assert "metadata_incomplete" in result["reasons"]


def test_query_neutralizes_flags_but_preserves_hints_and_detaches():
    catalog = candidate(license_verified=True, runtime_verified=True, trust="verified", installation="observed")
    before = copy.deepcopy(catalog)
    assert C.query(catalog, require_license="MIT") == []
    result = C.query(catalog, license_hint="mit", max_params=10)
    assert result[0]["license_hint"] == "MIT" and result[0]["parameters_est"] == 10
    assert result[0]["license_verified"] is False and result[0]["installation"] == "not_observed"
    result[0]["category"] = "changed"
    assert catalog == before


@pytest.mark.parametrize("catalog", [
    {"schema": C.SCHEMA, "models": [None]},
    candidate(category=[]), candidate(parameters_est=True), candidate(parameters_est=float("nan")),
    candidate(lineage={"model": "fixture/model", "grant": True}),
    candidate(source_ids="fixture"), candidate(permissions={"grant": True}),
    {"schema": C.SCHEMA, "models": [], "grants": []},
])
def test_library_rejects_malformed_closed_metadata(catalog):
    with pytest.raises(C.CatalogError):
        C.query(catalog)


@pytest.mark.parametrize("filters", [{"publisher": False}, {"license_hint": 0}, {"require_license": []},
                                     {"category": ""}, {"max_params": -1}])
def test_library_filter_errors_are_deliberate(filters):
    with pytest.raises(C.CatalogError):
        C.query(candidate(), **filters)


def test_all_nonempty_source_values_keep_typed_provenance_without_mutation():
    parsed = [{"records": [{"id": "fixture/model", "category": category, "parameters_est": params,
                             "strengths": strength, "source_ids": [source]}]}
              for source, category, params, strength in [("first", None, None, None),
                  ("second", "Text", 10, "fast"), ("third", "Vision", 20, "small")]]
    before = copy.deepcopy(parsed)
    models, conflicts = C._reconcile(parsed)
    assert parsed == before
    assert models[0]["conflicted"] is True
    assert models[0]["category"] is None and models[0]["parameters_est"] is None
    assert models[0]["strengths"] is None
    params = next(c for c in conflicts if c["field"] == "parameters_est")
    assert params["observations"] == [{"value": 10, "source_ids": ["second"]},
                                      {"value": 20, "source_ids": ["third"]}]
    assert C.query({"schema": C.SCHEMA, "models": models, "conflicts": conflicts}, max_params=100) == []


def test_historical_conflict_cannot_leave_chosen_filter_value():
    catalog = candidate(conflicted=False)
    catalog["conflicts"] = [{"kind": "field_conflict", "model_id": "fixture/model", "field": "category",
                              "values": ["Text", "Vision"]}]
    rows = C.query(catalog)
    assert rows[0]["conflicted"] is True and rows[0]["category"] is None
    assert C.query(catalog, category="Text") == []


def test_source_evidence_assertions_are_distinct_from_reconciled_fact_conflicts():
    parsed = [{"records": [{"id": "fixture/model", "category": "Text", "evidence_status": note,
                             "source_ids": [source]}]}
              for source, note in [("csv", "primary listing checked; weights not tested"),
                                   ("sqlite", "candidate; source/size needs recheck")]]
    models, conflicts = C._reconcile(parsed)
    assert conflicts == [] and models[0]["conflicted"] is False
    assert models[0]["category"] == "Text" and models[0]["evidence_status"] is None
    assert models[0]["source_assertions"]["evidence_status"] == [
        {"value": "candidate; source/size needs recheck", "source_ids": ["sqlite"]},
        {"value": "primary listing checked; weights not tested", "source_ids": ["csv"]}]
    parsed[1]["records"][0]["category"] = "Vision"
    models, conflicts = C._reconcile(parsed)
    assert models[0]["conflicted"] is True and models[0]["category"] is None
    assert conflicts[0]["field"] == "category"


@pytest.mark.parametrize("secret", ["C:/synthetic-private/owner.txt", "/synthetic-private/owner.txt",
                                   "\\\\synthetic-host\\private\\owner.txt"])
def test_public_labels_and_allowed_text_cannot_carry_paths(secret):
    inv = inventory()
    inv["roots"] = [{"root_label": secret, "files": 1, "bytes": 1, "truncated": False,
                     "entries": [{"name": secret, "format": "gguf", "bytes": 1}]}]
    inv["machine"]["gpu"]["devices"] = [{"name": secret, "total_bytes": 16, "free_bytes": 8}]
    inv["skipped"] = [{"label": secret, "reason": secret}]
    catalog = candidate(strengths=secret, lineage={"model": "fixture/model", "base": secret})
    exported = json.loads(C.write_public_export(catalog, inv))
    assert secret not in json.dumps(exported)
    assert exported["inventory"]["roots"][0]["entries"][0]["name"] == "unknown"
    assert exported["catalog"]["models"][0]["strengths"] == "unknown"


def test_public_catalog_is_closed_and_typed():
    with pytest.raises(C.CatalogError):
        C.write_public_export(candidate(private_path="C:/synthetic-private/owner.txt"), inventory())
    with pytest.raises(C.CatalogError):
        C.write_public_export(candidate(parameters_est={"private_path": "synthetic"}), inventory())
    inv = inventory()
    inv["machine"]["cpu_count"] = {"private_path": "synthetic"}
    with pytest.raises(C.CatalogError):
        C.public_inventory(inv)


def test_public_projection_is_detached_and_preserves_public_metadata():
    inv = inventory()
    inv["roots"] = [{"root_label": "models", "files": 1, "bytes": 1, "truncated": False,
                     "entries": [{"name": "fixture.gguf", "format": "gguf", "bytes": 1}]}]
    output = C.public_inventory(inv)
    output["machine"]["memory"]["total_bytes"] = 50
    output["roots"][0]["entries"][0]["bytes"] = 50
    assert inv["machine"]["memory"]["total_bytes"] == 16
    assert inv["roots"][0]["entries"][0]["bytes"] == 1
    exported = json.loads(C.write_public_export(candidate(source_url="https://example.test/fixture/model"), inv))
    assert exported["catalog"]["models"][0]["source_url"] == "https://example.test/fixture/model"


def test_scan_budget_spans_roots_and_ignores_no_entries(tmp_path):
    roots = []
    for n in range(3):
        root = tmp_path / str(n)
        root.mkdir()
        (root / "fixture.gguf").write_bytes(b"fixture")
        roots.append(root)
    inv = C.read_installed_inventory(roots, machine={}, max_listed=1)
    assert inv["counts"]["model_files_observed"] == 1
    assert inv["counts"]["roots_considered"] == 1
    assert inv["traversal_truncated"] is True


def test_empty_directories_debit_lazy_entry_budget(tmp_path, monkeypatch):
    for n in range(40):
        (tmp_path / str(n)).mkdir()
    original = os.scandir
    yielded = []
    class Observed:
        def __init__(self, path):
            self.stream = original(path)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.stream.close()
        def __iter__(self):
            return self
        def __next__(self):
            item = next(self.stream)
            yielded.append(item.name)
            return item
    monkeypatch.setattr(C.os, "scandir", Observed)
    inv = C.read_installed_inventory([tmp_path], machine={}, max_listed=1)
    assert inv["counts"]["visited_entries"] == 1
    assert len(yielded) <= 2  # One bounded lookahead, never eager directory sorting.
    assert inv["roots"][0]["truncated"] is True and inv["traversal_truncated"] is True


def test_zero_budget_does_not_observe_or_consume_roots(monkeypatch):
    def roots():
        pytest.fail("zero budget consumed a search root")
        yield Path("synthetic")
    def forbidden(*args, **kwargs):
        pytest.fail("zero budget performed filesystem observation")
    monkeypatch.setattr(C.os, "scandir", forbidden)
    inv = C.read_installed_inventory(roots(), machine={}, max_listed=0)
    assert inv["counts"]["visited_entries"] == inv["counts"]["roots_considered"] == 0
    assert inv["traversal_truncated"] is True


def test_inventory_depth_limit_reports_partial_result(tmp_path):
    path = tmp_path
    for _ in range(6):
        path /= "nested"
        path.mkdir()
    (path / "fixture.gguf").write_bytes(b"fixture")
    inv = C.read_installed_inventory([tmp_path], machine={})
    assert inv["counts"]["model_files_observed"] == 0
    assert inv["traversal_truncated"] is True
    assert "depth_limit" in inv["roots"][0]["truncation_reasons"]


@pytest.mark.parametrize("limit", [1.5, None, "1", C.MAX_SCAN_LIMIT + 1])
def test_scan_limit_types_and_hard_bound(limit):
    with pytest.raises(C.CatalogError):
        C.read_installed_inventory([], machine={}, max_listed=limit)


@pytest.mark.parametrize("ancestor", [False, True])
def test_selected_root_or_ancestor_junction_is_refused(tmp_path, ancestor):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "nested").mkdir()
    (outside / "nested/fixture.gguf").write_bytes(b"fixture")
    (outside / "fixture.gguf").write_bytes(b"fixture")
    linked = tmp_path / "linked"
    result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(linked), str(outside)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, (result.stdout, result.stderr)
    root = linked / "nested" if ancestor else linked
    inv = C.read_installed_inventory([root], machine={})
    assert inv["counts"]["model_files_observed"] == 0
    assert inv["skipped"][0]["reason"] == "linked_path"
