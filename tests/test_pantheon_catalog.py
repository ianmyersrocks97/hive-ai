"""Offline catalog-import and inventory regressions; no model, network or runtime."""
import json
import sqlite3
from pathlib import Path

import pytest

from hive.pantheon_catalog import (
    CatalogError, build_catalog, catalog_json, evaluate_fit, parse_sqlite, parse_tsv,
    public_inventory, query, read_installed_inventory,
)

CSV_HEADER = ("id,publisher,category,parameters_est,size_basis,specialization,"
              "strengths,weaknesses,evidence_status,runtime_hint,source_url,"
              "license_hint,catalog_date,acquisition_status")


def csv_bytes(*rows):
    body = "\r\n".join([CSV_HEADER, *rows]) + "\r\n"
    return ("\ufeff" + body).encode("utf-8")


def row(model_id="org/model-a", publisher="Org", category="Text", params="124000000",
        license_hint="", runtime_hint="llama.cpp"):
    return f"{model_id},{publisher},{category},{params},nominal,Encoder,fast,small,C,{runtime_hint},https://example.test/{model_id},{license_hint},2026-12-07,candidate"


def tsv_bytes():
    return (
        "# category|id|params_m|specialization|strength|weakness|evidence|runtime|source (optional)|license (optional)\n"
        "Text|org/model-a|124|Encoder|fast|small|C|llama.cpp|https://example.test/org/model-a|\n"
        "Vision|org/model-b|90|Detector|compact|narrow|V|onnx|https://example.test/org/model-b|MIT\n"
    ).encode("utf-8")


def sqlite_bytes(tmp_path):
    path = tmp_path / "seed.sqlite"
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE specialists (id TEXT PRIMARY KEY, publisher TEXT, category TEXT,"
            " parameters_est INTEGER, specialization TEXT, evidence_status TEXT,"
            " runtime_hint TEXT, source_url TEXT, license_hint TEXT, catalog_date TEXT,"
            " acquisition_status TEXT)")
        conn.execute(
            "CREATE TABLE sources (name TEXT)")
        conn.executemany("INSERT INTO specialists VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         [("org/model-a", "Org", "Text", 124, "Encoder", "C", "llama.cpp",
                           "https://example.test/org/model-a", None, "2026-12-07",
                           "candidate; verify weights, revision, and license")])
        conn.executemany("INSERT INTO sources VALUES (?)", [("Hugging Face",)])
        conn.commit()
    finally:
        conn.close()
    return path.read_bytes()


def test_csv_bom_and_duplicate_are_flagged():
    catalog = build_catalog(csv_bytes=csv_bytes(row(), row()))
    assert catalog["counts"]["models"] == 1
    assert catalog["counts"]["conflicts"] == 1
    assert catalog["sources"][0]["notes"] == ["header carried UTF-8 BOM"]
    conflict = catalog["conflicts"][0]
    assert conflict["kind"] == "duplicate_id_in_source"
    assert catalog["models"][0]["conflicted"] is True


def test_tsv_is_pipe_delimited_not_tab():
    parsed = parse_tsv(tsv_bytes())
    assert parsed["source"]["format"] == "tsv-pipe"
    assert [r["id"] for r in parsed["records"]] == ["org/model-a", "org/model-b"]
    assert parsed["records"][1]["category"] == "Vision"
    assert parsed["records"][1]["license_hint"] == "MIT"
    assert parsed["records"][0]["parameters_est"] == 124_000_000


def test_sqlite_projection_is_read_only_and_fixed(tmp_path):
    parsed = parse_sqlite(sqlite_bytes(tmp_path))
    assert parsed["source"]["format"] == "sqlite"
    assert [r["id"] for r in parsed["records"]] == ["org/model-a"]
    assert "discovery sources: 1" in parsed["source"]["notes"]


def test_cross_source_reconciliation_keeps_license_unverified():
    catalog = build_catalog(csv_bytes=csv_bytes(row()), tsv_bytes=tsv_bytes())
    model = catalog["models"][0]
    assert model["source_ids"] == ["hive_models.csv", "seed.tsv"]
    assert model["parameters_est"] == 124_000_000
    assert catalog["counts"]["conflicts"] == 0
    assert model["license_verified"] is False
    assert evaluate_fit(model)["eligible"] is False
    assert "license_unknown" in evaluate_fit(model)["reasons"]
    assert query(catalog, require_license="MIT") == []
    hinted = query(catalog, license_hint="MIT")
    assert [m["model_id"] for m in hinted] == ["org/model-b"]
    assert hinted[0]["license_verified"] is False
    assert len(query(catalog, category="text")) == 1


def test_budget_filter_fails_closed_on_unknown_size():
    catalog = build_catalog(csv_bytes=csv_bytes(row(params="")))
    assert query(catalog, max_params=10_000) == []


def test_catalog_json_is_deterministic():
    first = catalog_json(build_catalog(csv_bytes=csv_bytes(row()), generated_at="t"))
    second = catalog_json(build_catalog(csv_bytes=csv_bytes(row()), generated_at="t"))
    assert first == second
    assert json.loads(first)["schema"] == "hive-pantheon-model-catalog-v1"


def test_inventory_separates_observed_from_usable_and_redacts_paths(tmp_path):
    root = tmp_path / "models"
    (root / "org" / "model-a").mkdir(parents=True)
    (root / "org" / "model-a" / "weights.gguf").write_bytes(b"0" * 16)
    (root / "loose.safetensors").write_bytes(b"1" * 8)
    machine = {"cpu_count": 4, "memory": {"total_bytes": 8, "available_bytes": 4,
                                          "source": "test"}, "gpu": {"status": "not_probed"}}
    inventory = read_installed_inventory([root, tmp_path / "absent"], machine=machine)
    assert inventory["counts"]["model_files_observed"] == 2
    assert inventory["counts"]["roots_scanned"] == 1
    assert inventory["skipped"][0]["reason"] == "missing_or_not_directory"
    assert inventory["evidence"]["installation_observed"] is True
    assert inventory["evidence"]["usable"] == "unknown"
    assert inventory["evidence"]["qualified"] is False
    public = public_inventory(inventory)
    assert str(tmp_path) not in json.dumps(public)
    assert "loose.safetensors" in json.dumps(public)
    assert "org" in json.dumps(public)


def test_empty_catalog_is_refused():
    with pytest.raises(CatalogError):
        build_catalog()
