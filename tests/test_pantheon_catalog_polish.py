"""Offline metadata and synthetic traversal regressions for catalog P3 repairs."""
import json
from collections import Counter

import pytest

from hive import pantheon_catalog as C
from hive.resources import config_path


def exported_model(**fields):
    catalog = {"schema": C.SCHEMA, "models": [{"model_id": "fixture/model", **fields}]}
    inventory = C.read_installed_inventory([], machine={})
    return json.loads(C.write_public_export(catalog, inventory))["catalog"]["models"][0]


@pytest.mark.parametrize("path", [
    "//synthetic-host/private/owner.txt", "note: //host/share/private.txt",
    "~/private/owner.txt", "~owner/private/owner.txt", "../private/owner.txt",
    "./private/owner.txt", "$HOME/private/owner.txt", "${HOME}/private/owner.txt",
    "read ($HOME/private/owner.txt)", "path:../private/owner.txt", "[//host/share/file]",
    "path:~/private/owner.txt", "%2f%2fhost%2fshare%2fowner.txt",
    "%7e%2fprivate%2fowner.txt", "%2e%2e%2fprivate%2fowner.txt",
    "%24HOME%2fprivate%2fowner.txt", "%252f%252fhost%252fshare%252fowner.txt",
    "C%3a%2fprivate%2fowner.txt", "note: %00private",
])
def test_public_export_sanitizes_local_path_spellings(path):
    assert exported_model(strengths=path)["strengths"] == C.UNKNOWN


@pytest.mark.parametrize("url", [
    "http://192.168.1.7/models", "https://10.1.2.3/models", "http://172.16.1.2/models",
    "http://169.254.1.2/models", "http://127.0.0.2/models", "http://0.0.0.0/models",
    "http://192.0.2.1/models", "http://224.0.0.1/models", "https://[fc00::1]/models",
    "http://[fe80::1]/models", "http://[::1]/models", "http://[2001:db8::1]/models",
    "http://localhost/models", "http://localhost./models", "http://a.localhost/models",
    "http://workstation/models", "http://models.local/models", "http://models.lan/models",
    "http://models.internal/models", "http://models.home.arpa/models",
    "http://127.1/models", "http://2130706433/models", "http://0x7f.0.0.1/models",
    "http://%31%39%32.168.1.7/models", "http://user:secret@example.com/models",
    "https://example.com/?local=C%3a%2fprivate%2fowner.txt",
    "https://example.com/?local=%2fprivate%2fowner.txt",
    "https://example.com/?local=%24HOME%2fprivate%2fowner.txt",
    "https://example.com/?local=..%2fprivate%2fowner.txt",
])
def test_public_export_sanitizes_nonpublic_url_syntax_without_dns(url):
    model = exported_model(source_url=url, strengths=f"source {url}")
    assert model["source_url"] == C.UNKNOWN and model["strengths"] == C.UNKNOWN


@pytest.mark.parametrize("url", [
    "https://huggingface.co/org/model", "https://example.test/fixture/model",
    "https://example.com/models/a%20b?revision=main#metadata", "https://8.8.8.8/models",
    "https://example.com/models/../model//metadata",
    "https://[2606:4700:4700::1111]/models",
])
def test_public_metadata_links_and_candidate_ids_are_retained(url):
    model = exported_model(source_url=url, strengths=f"See {url}",
                           runtime_hint="transformers; candidate only", license_hint="Apache-2.0")
    assert model["source_url"] == url and model["strengths"] == f"See {url}"
    assert model["model_id"] == "fixture/model" and model["license_hint"] == "Apache-2.0"
    assert model["runtime_verified"] is False and C.evaluate_fit(model)["eligible"] is False


@pytest.mark.parametrize("code,expected", [("V", C.SEED_EVIDENCE["V"]), ("C", C.SEED_EVIDENCE["C"]),
                                          ("UNRECOGNIZED", "UNRECOGNIZED"), ("v", "v"), ("", None)])
def test_seed_evidence_is_a_documented_label_not_runtime_verification(code, expected):
    data = f"# category|id|evidence\nlanguage|fixture/model|{code}\n".encode()
    parsed = C.parse_tsv(data)
    assert parsed["records"][0]["evidence_status"] == expected
    assert parsed["source"]["sha256"] == C._sha256(data)
    model = C.build_catalog(tsv_bytes=data)["models"][0]
    assert model["runtime_verified"] is False and model["installation"] == "not_observed"
    assert C.evaluate_fit(model)["eligible"] is False


def test_shared_traversal_budget_bounds_output_without_an_output_truncation_claim(tmp_path):
    roots = [tmp_path / "a", tmp_path / "b"]
    for root in roots:
        root.mkdir()
        for number in range(4):
            (root / f"fixture{number}.gguf").write_bytes(b"synthetic")
    inventory = C.read_installed_inventory(roots, machine={}, max_listed=3)
    assert inventory["counts"]["visited_entries"] == 3
    assert inventory["counts"]["model_files_observed"] == 3
    assert inventory["counts"]["model_entries_observed"] == 3
    assert inventory["traversal_truncated"] is True and inventory["output_truncated"] is False
    assert inventory["roots"][0]["truncation_reasons"] == ["global_budget"]
    assert inventory["roots"][0]["output_truncated"] is False


def test_regenerated_artifact_retains_metadata_counts_provenance_and_normal_queries():
    catalog = json.loads(config_path("pantheon-model-catalog.json").read_text(encoding="utf-8"))
    assert len(catalog["models"]) == 338
    statuses = {C.SEED_EVIDENCE["V"]: 120, C.SEED_EVIDENCE["C"]: 218}
    assert Counter(m["evidence_status"] for m in catalog["models"]) == statuses
    assert catalog["counts"]["evidence_status"] == statuses
    assert not any("evidence_status" in m.get("source_assertions", {}) for m in catalog["models"])
    assert [(c["field"], c["model_id"]) for c in catalog["conflicts"]] == [
        ("category", "lyuwenyu/RT-DETR:r18")]
    assert all(m["source_ids"] == ["hive_models.csv", "hive_models.sqlite", "seed.tsv"] for m in catalog["models"])
    assert all(not m["runtime_verified"] and not m["license_verified"] and m["installation"] == "not_observed"
               and not C.evaluate_fit(m)["eligible"] for m in catalog["models"])
    assert len(C.query(catalog, publisher="liquidai")) == 23
    assert len(C.query(catalog, license_hint="apache-2.0")) == 1
    assert len(C.query(catalog, max_params=8_000_000_000)) == 260
    assert len(C.query(catalog, category="language", max_params=1_000_000_000)) == 40
    assert C.query(catalog, require_license="Apache-2.0") == []
