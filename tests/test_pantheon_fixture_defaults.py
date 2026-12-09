"""Installed deterministic journeys need no private live accounting config."""
import pytest

from hive import resource_leases as RL


def test_missing_live_config_has_only_explicit_fixture_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(RL, "AMEND_FILE", tmp_path / "no-live-config.json")
    store = tmp_path / "isolated"
    amendment = RL.ensure_amendment(store, fixture=True)
    assert amendment["fixture"] is True and "canonical" not in amendment
    assert amendment["ceilings"]["active_s"] == 900
    assert amendment["money"]["authorized_usd"] == 0
    assert amendment["money"]["paid_runtime"] is False
    assert amendment["grants"] == []
    with pytest.raises(RL.Refused, match="resource config unreadable"):
        RL.ensure_amendment(tmp_path / "live-refused", fixture=False)
    assert not (tmp_path / "live-refused").exists()
