"""Independent recheck gaps for the catalog artifact and the twelve-act guide.

Read-only: the committed catalog JSON and registry only; synthetic strings, no model files.
"""
import json

import pytest

from hive import pantheon_catalog as C
from hive import pantheon_guide as G
from hive import slot_registry as SR
from hive.resources import config_path

# Spec v4 section 7.2 order, written out from the spec text, not imported from the module.
SPEC_ACTS = [("intro", "P01"), ("S01", "S01"), ("P11", "P11"), ("S07 with P12", "S07,P12"), ("P02", "P02"),
             ("P03", "P03"), ("P05", "P05"), ("P07", "P07"), ("P13", "P13"), ("first quest", None),
             ("P10", "P10"), ("nightfall", None)]
SPEC_CONTROLS = ["stop", "permissions", "activity", "memory", "data_export", "limits", "why_result"]


def _catalog():
    return json.loads(config_path("pantheon-model-catalog.json").read_text(encoding="utf-8"))


def test_committed_catalog_is_candidate_metadata_only_and_survives_export():
    catalog = _catalog()
    models = catalog["models"]
    assert len(models) == 338 and catalog["counts"]["models"] == 338
    assert [(c["kind"], c["field"], c["model_id"]) for c in catalog["conflicts"]] == [
        ("field_conflict", "category", "lyuwenyu/RT-DETR:r18")]
    assert sum(m["conflicted"] for m in models) == 1
    for model in models:
        assert (model["installation"], model["license_verified"], model["runtime_verified"], model["trust"],
                model["quantization"], model["profile_fit"]) == ("not_observed", False, False, "unknown", "unknown", "unknown")
        assert C.evaluate_fit(model)["eligible"] is False
    assert C.validate_catalog(catalog)["models"] == models
    exported = json.loads(C.write_public_export(catalog, C.read_installed_inventory([], machine={})))
    assert [m["model_id"] for m in exported["catalog"]["models"]] == [m["model_id"] for m in models]
    # Normal candidate queries stay useful and never return a verified-license row.
    assert len(C.query(catalog)) == 338 and len(C.query(catalog, publisher="liquidai")) == 23
    assert len(C.query(catalog, license_hint="apache-2.0")) == 1 and C.query(catalog, require_license="Apache-2.0") == []


def test_public_export_sanitizes_forward_slash_unc_text():
    secret = "//synthetic-host/private/owner.txt"
    catalog = {"schema": C.SCHEMA, "models": [{"model_id": "fixture/model", "strengths": secret}]}
    exported = C.write_public_export(catalog, C.read_installed_inventory([], machine={}))
    assert secret not in exported


@pytest.mark.parametrize("pack", ["plain", "greek", "starship"])
def test_guide_acts_match_spec_text_for_every_valid_presentation(pack):
    registry = SR.load_registry()
    for edition, ceiling in registry.editions.items():
        for level in registry.levels:
            if registry.level_order(level) > registry.level_order(ceiling):
                continue
            guide = G.build_guide(edition, level, pack)
            acts = guide["tutorial"]["acts"]
            assert len(acts) == 12 and [a["number"] for a in acts] == list(range(12))
            for act, (_, expected) in zip(acts, SPEC_ACTS):
                if expected:
                    assert [s.split(":")[-1] for s in act["slot_ids"]] == expected.split(",")
                assert act["completion"] == "not-tracked" and act["stop_control"] == "stop"
                for slot in act["slots"]:
                    assert slot["plain_name"] in slot["label"]
                    if pack == "plain":
                        assert slot["label"] == slot["plain_name"]
            assert [c["id"] for c in guide["controls"]] == SPEC_CONTROLS
            assert len(guide["tutorial"]["places"]) == 14
            hidden = [p for p in guide["tutorial"]["places"] if p["presentation"] == "hidden"]
            assert all(p["reach"] != "direct" for p in hidden)
            assert guide["progress"]["submitted"] is False and guide["progress"]["completed"] is False
            text = G.render_text(guide)
            assert all(f"[{a['id']}]" in text for a in acts)
