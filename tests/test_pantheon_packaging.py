"""Wheel resource lookup and the published inventory capability ID bands."""
from pathlib import Path

import pytest

from hive import pantheon_contracts, slot_registry
from hive.resources import SOURCE_CONFIGS, config_path


def test_inventory_capability_ids_follow_published_ranges():
    registry = slot_registry.load_registry()
    namespace = registry.namespaces["inv:cap"]
    accepted = ("A01", "A08", "B09", "B16", "C17", "C24", "D25", "D32",
                "E33", "E40", "F41", "F48")
    rejected = ("A00", "A09", "B08", "B17", "C16", "C25", "D24", "D33",
                "E32", "E41", "F40", "F49", "G01")
    assert all(namespace.accepts(value) for value in accepted)
    assert not any(namespace.accepts(value) for value in rejected)


def test_default_v4_catalogs_resolve_and_explicit_bad_paths_fail(tmp_path):
    assert config_path("slots.yaml").is_file()
    assert config_path("pantheon-capabilities.yaml").is_file()
    assert slot_registry.load_registry().slots
    assert len(pantheon_contracts.load_capabilities()["capabilities"]) == 26
    missing = tmp_path / "missing.yaml"
    with pytest.raises(FileNotFoundError):
        slot_registry.load_registry(missing)
    with pytest.raises(pantheon_contracts.ContractError, match="cannot load capabilities"):
        pantheon_contracts.load_capabilities(missing)


def test_context_policy_default_is_source_config_when_checkout_exists():
    from hive import context_policy

    if (SOURCE_CONFIGS / "agent_context_policy.yaml").is_file():
        assert context_policy.POLICY_PATH == SOURCE_CONFIGS / "agent_context_policy.yaml"
