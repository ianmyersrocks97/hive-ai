"""A partial candidate never becomes its own comparison baseline or replenishes a resource allocation."""
import copy

import pytest

from hive import discovery as D
from hive import resource_leases as RL


class Records:
    def __init__(self, rows=None, artifacts=None):
        self.rows, self.artifacts = rows or {}, artifacts or {}

    def get(self, key):
        return self.rows.get(key)

    def read_artifact(self, ref):
        return self.artifacts[ref]


@pytest.fixture
def continuation(monkeypatch):
    parent, retained, variant = "def run(env): return 'old'\n", "def run(env): return 'partial'\n", "def run(env): return 'narrow'\n"
    current = {"version": 1, "statement_sha": "statement", "event_ref": "admission", "statement": {
        "impl_sha256": D._sha(parent), "body": parent, "contract_sha256": "contract", "lineage": {"gap_key": "gap"}}}
    old = {"exp_id": "old", "frozen": {"improve": {"cap_id": "cap", "base_version": 1, "base_statement_sha": "statement", "base_impl_sha256": D._sha(parent)}},
           "best": {"body": retained, "sha256": D._sha(retained)}}
    store = Records({D.KEY + "old": old}, {"admission": {"exp_id": "admitted"}, "variant": {
        "kind": "capability_variant", "body": variant, "of": D._sha(retained), "reverts_hunk": 1}})
    monkeypatch.setattr(D.CR, "resolve_discovered", lambda *args: copy.deepcopy(current))
    monkeypatch.setattr(D.CC, "get", lambda *args: {})
    monkeypatch.setattr(D.CC, "sha", lambda *args: "contract")
    monkeypatch.setattr(D, "experiments", lambda *args: [{"exp_id": "admitted", "frozen": {}}])
    monkeypatch.setattr(D, "open_experiment", lambda *args, **kwargs: kwargs)
    return store, current, {"experiment_id": "old", "candidate_ref": "variant"}


def test_continuation_preserves_admitted_baseline(continuation):
    store, current, source = continuation
    result = D.open_improvement(store, "cap", {"kind": "failure_class", "value": "wrong_output"}, continuation=source)
    assert result["improve"]["base_body"] == current["statement"]["body"]
    assert result["seed_best"]["body"] == store.artifacts["variant"]["body"]
    assert result["seed_best"]["dev_pass"] == 0
    assert result["improve"]["continuation"]["status"] == "UNVERIFIED_DEVELOPMENT_CANDIDATE"


@pytest.mark.parametrize("corruption", ["retained_hash", "variant_parent", "stale_parent"])
def test_unbound_continuation_refused(continuation, corruption):
    store, current, source = continuation
    if corruption == "retained_hash":
        store.rows[D.KEY + "old"]["best"]["sha256"] = "bad"
    elif corruption == "variant_parent":
        store.artifacts["variant"]["of"] = "other"
    else:
        store.rows[D.KEY + "old"]["frozen"]["improve"]["base_version"] = 2
    with pytest.raises(D.Refused):
        D._continuation_seed(store, source, "cap", current)


def test_historical_cap_stays_without_amendment():
    with pytest.raises(D.Refused, match="at most 2"):
        D._improvement_resource_gate(Records(), 2)


def test_amended_cap_uses_resources_and_keeps_history(monkeypatch):
    amendment = {"supersedes": {"improvement_experiments_per_incumbent": 2}}
    store = Records({"resources/amendment": amendment})
    monkeypatch.setattr(RL, "eligible", lambda *args, **kwargs: (True, None))
    D._improvement_resource_gate(store, 40)
    assert store.rows["resources/amendment"] == amendment
    monkeypatch.setattr(RL, "eligible", lambda *args, **kwargs: (False, "active_s exhausted"))
    with pytest.raises(D.Refused, match="active_s exhausted"):
        D._improvement_resource_gate(store, 40)


def test_identity_recheck_does_not_start_nested_lease_transaction(monkeypatch):
    store = Records({"resources/amendment": {"supersedes": {"improvement_experiments_per_incumbent": 2}}})
    def forbidden(*args, **kwargs):
        raise AssertionError("lease preflight would open a nested transaction")
    monkeypatch.setattr(RL, "eligible", forbidden)
    D._improvement_resource_gate(store, 40, preflight=False)
