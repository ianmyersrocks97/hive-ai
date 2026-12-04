"""Discovery campaign accounting only: temporary stores and zero model calls."""
import json
import time
from contextlib import closing

import pytest

from hive import discovery as D, m2_model as M, resource_leases as RL
from hive.storage import Store

DIMENSIONS = ("calls", "proposals", "container_runs", "in_tokens", "out_tokens", "wall_s")


@pytest.fixture
def canonical(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    root = tmp_path / "canonical"
    Store(root).close()
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8"))
    cfg["accounting"]["canonical_store"] = str(root)
    config = tmp_path / "resource.json"
    config.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(RL, "AMEND_FILE", config)
    envelope = tmp_path / "envelope.json"
    envelope.write_text(json.dumps({"limits": {"processed_input_tokens": 100000, "output_tokens": 20000},
                                   "operating_window": {"end": "2999-01-01T00:00:00Z"}}), encoding="utf-8")
    RL.migrate(campaign_file=envelope)
    return root


def record(name="current", *, improve=False, model="openai/gpt-oss-20b"):
    value = {"exp_id": name, "gap_key": "gap", "opened_at": "2026-12-04T00:00:00Z",
             "frozen": {"budget": dict(D.BUDGET), "proposer": {"model": model}}, "ledger": D._zero()}
    if improve:
        value["frozen"]["improve"] = {"cap_id": "cap", "base_version": 1}
    return value


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_active_local_authority_retires_global_outer_cap_only(canonical, dimension):
    current = record()
    with closing(Store(canonical)) as store:
        prior = D._zero()
        prior[dimension] = D.BUDGET[dimension] - 1
        store.set(D.LEDGER, prior)
        assert D._left(store, current, dimension) == 1
        D._spend(store, current, **{dimension: 1})
        assert D._left(store, current, dimension) == 0
        historical = store.get(D.LEDGER)
        saved = store.get(D.KEY + current["exp_id"])
    RL.authorize_campaign(canonical, "discovery", "explicit offline test")
    with closing(Store(canonical)) as store:
        assert D._left(store, current, dimension) == D.BUDGET[dimension] - 1
        assert store.get(D.LEDGER) == historical
        assert store.get(D.KEY + current["exp_id"]) == saved
        current["ledger"][dimension] = current["frozen"]["budget"][dimension]
        assert D._left(store, current, dimension) == 0  # own frozen experiment still ends


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_active_local_authority_retires_lifetime_improvement_cap(canonical, dimension):
    current = record(improve=True)
    with closing(Store(canonical)) as store:
        old = record("previous-base-version", improve=True)
        old["frozen"]["improve"]["base_version"] = 0
        old["ledger"][dimension] = D.IMPROVE_CAP_MULT * D.BUDGET[dimension]
        store.set(D.KEY + old["exp_id"], old)
        assert D._left(store, current, dimension) == 0
    RL.authorize_campaign(canonical, "improvement", "explicit offline test")
    with closing(Store(canonical)) as store:
        assert D._left(store, current, dimension) == D.BUDGET[dimension]
        assert store.get(D.KEY + old["exp_id"]) == old
        current["ledger"][dimension] = D.BUDGET[dimension] - 1
        assert D._left(store, current, dimension) == 1


@pytest.mark.parametrize("model", ["moonshotai/kimi-k3.1-pro", "unknown-backend"])
def test_hosted_and_unknown_backends_keep_cumulative_caps(canonical, model):
    if model != "unknown-backend":
        assert M.is_hosted(model)
    RL.authorize_campaign(canonical, "local-only", "explicit offline test")
    with closing(Store(canonical)) as store:
        total = D._zero()
        total["calls"] = D.BUDGET["calls"]
        store.set(D.LEDGER, total)
        assert D._left(store, record(model=model), "calls") == 0


def test_fixture_authority_never_retires_real_discovery_caps(canonical, tmp_path, monkeypatch):
    RL.authorize_campaign(canonical, "real-local", "explicit offline test")
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    fixture = tmp_path / "fixture"
    RL.authorize_campaign(fixture, "fixture-only", "explicit offline fixture", fixture=True)
    with closing(Store(fixture)) as store:
        total = D._zero()
        total["calls"] = D.BUDGET["calls"]
        store.set(D.LEDGER, total)
        assert D._left(store, record(), "calls") == 0


def test_closed_authority_restores_legacy_outer_cap(canonical):
    RL.authorize_campaign(canonical, "closed", "explicit offline test")
    RL.close_campaign_authorization(canonical, "closed", "offline complete")
    with closing(Store(canonical)) as store:
        total = D._zero()
        total["calls"] = D.BUDGET["calls"]
        store.set(D.LEDGER, total)
        assert D._left(store, record(), "calls") == 0


def test_stop_and_frozen_experiment_budgets_still_gate_with_authority(canonical, tmp_path):
    RL.authorize_campaign(canonical, "bounded-operation", "explicit offline test")
    stop = tmp_path / "STOP"
    with closing(Store(canonical)) as store:
        current = record()
        current["ledger"]["calls"] = current["frozen"]["budget"]["calls"]
        with pytest.raises(D._End, match="calls exhausted"):
            D._gate(store, current, [time.monotonic()], stop, calls=1)
        current["ledger"]["calls"] = 0
        current["ledger"]["wall_s"] = current["frozen"]["budget"]["wall_s"]
        with pytest.raises(D._End, match="wall_s exhausted"):
            D._gate(store, current, [time.monotonic()], stop)
        stop.write_text("operator stop", encoding="utf-8")
        with pytest.raises(D._End, match="STOP is set"):
            D._gate(store, record("stopped"), [time.monotonic()], stop, calls=1)


def test_usage_after_exemption_still_appends_to_global_and_experiment(canonical):
    RL.authorize_campaign(canonical, "accounted", "explicit offline test")
    with closing(Store(canonical)) as store:
        total = D._zero()
        total["calls"] = 100
        total["in_tokens"] = 1000000
        store.set(D.LEDGER, total)
        current = record()
        D._spend(store, current, calls=1, in_tokens=2048, out_tokens=128)
        assert store.get(D.LEDGER)["calls"] == 101
        assert store.get(D.LEDGER)["in_tokens"] == 1002048
        assert store.get(D.LEDGER)["out_tokens"] == 128
        assert store.get(D.KEY + current["exp_id"])["ledger"] == current["ledger"]
        assert D._left(store, current, "calls") == 5
