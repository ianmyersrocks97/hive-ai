"""Offline campaign authorization against isolated canonical accounting only."""
import json
import time

import pytest

from hive import resource_leases as RL
from hive.storage import Store


@pytest.fixture
def canonical(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    root = tmp_path / "canonical"
    Store(root).close()
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8"))
    cfg["accounting"]["canonical_store"] = str(root)
    path = tmp_path / "resource.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(RL, "AMEND_FILE", path)
    campaign = tmp_path / "campaign.json"
    campaign.write_text(json.dumps({"limits": {"processed_input_tokens": 100000, "output_tokens": 20000},
                                    "operating_window": {"end": "2999-01-01T00:00:00Z"}}), encoding="utf-8")
    RL.migrate(campaign_file=campaign)
    return root


def snapshot(root):
    s = Store(root)
    try:
        return s.get(RL.AMEND), s.get(RL.USAGE)
    finally:
        s.close()


def test_explicit_authorization_retires_only_aggregate_gates_and_keeps_history(canonical, tmp_path):
    now = int(time.time())
    RL.open_validation_window(canonical, "old", 100, 10, "earlier authority", now=now - 200)
    RL.close_validation_window(canonical, "old", "ended", now=now - 150)
    s = Store(canonical)
    amendment = s.get(RL.AMEND)
    amendment["ceilings"] = {"in": 1, "out": 1, "active_s": 1}
    amendment["calibration"]["total_tokens"] = 1
    s.set(RL.AMEND, amendment)
    s.close()
    before, usage = snapshot(canonical)
    assert not RL.eligible(canonical, 4096, 1024, 120)[0]
    record = RL.authorize_campaign(canonical, "current", "explicit test directive", now=now)
    after, unchanged = snapshot(canonical)
    assert unchanged == usage
    for key in before:
        if key != "history":
            assert after[key] == before[key]
    assert after["history"][:-1] == before["history"]
    assert record["baseline"] == usage["settled"]
    assert record["planning_target_s"] == 14400 and record["planning_target_is_limit"] is False
    assert RL.campaign_authorization() == record
    assert RL.status(canonical)["aggregate_limits_enforced"] is False
    assert RL.status(canonical)["remaining"]["tokens_window"] == 10  # historical balance remains visible
    for n in range(12):
        # >8 dispatches, >24k combined tokens and >900 seconds remain accounted.
        lease = RL.reserve(tmp_path / "caller", f"call-{n}", 4096, 1024, 120, now=now + 18000)
        assert lease["campaign_authorization_id"] == "current"
        RL.settle(canonical, lease["rid"], 4096, 1024, 100, "ok")
    state = RL.status(canonical)
    assert state["settled"] == {"in": 49152, "out": 12288, "active_s": 1200, "calls": 12}
    assert state["reserved"] == RL._zero()
    assert RL.eligible(canonical, 4096, 1024, 120, now=now + 18000)[0]
    with RL.background_work():
        assert RL.eligible(canonical, 4096, 1024, 120)[0]
    assert not (tmp_path / "caller" / "hive.sqlite3").exists()


def test_authorization_never_bypasses_timeout_roles_paid_or_single_lease(canonical):
    RL.authorize_campaign(canonical, "safety", "test")
    for category in RL.PAID:
        with pytest.raises(RL.Refused, match="paid"):
            RL.reserve(canonical, category, 1, 1, 1, category=category)
    with pytest.raises(RL.Refused, match="role cap"):
        RL.reserve(canonical, "input", 4097, 1, 1)
    with pytest.raises(RL.Refused, match="role cap"):
        RL.reserve(canonical, "output", 1, 2049, 1)
    with pytest.raises(RL.Refused, match="does not fit"):
        RL.reserve(canonical, "timeout", 1, 1, 1801)
    lease = RL.reserve(canonical, "same", 1, 1, 10)
    assert RL.reserve(canonical, "same", 1, 1, 10)["reused"]
    with pytest.raises(RL.Refused, match="another lease is live"):
        RL.reserve(canonical, "other", 1, 1, 10)
    RL.reconcile(canonical, now=lease["expires_at"] + 1)
    assert RL.operation(canonical, "same")["state"] == "UNKNOWN"
    assert RL.reserve(canonical, "same", 1, 1, 10)["reused"]
    assert RL.status(canonical)["reserved"]["in"] == 1


def test_authorization_cannot_bypass_desktop_admission(canonical, monkeypatch):
    from hive import local_profile
    RL.authorize_campaign(canonical, "desktop", "test")
    # AMEND_FILE already points only at this temporary store; exercise the
    # production desktop branch while the actual hardware check stays mocked.
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    monkeypatch.setattr(RL, "_real_canonical", lambda: RL._norm(canonical))
    def refuse(*_args):
        raise ValueError("insufficient GPU")
    monkeypatch.setattr(local_profile, "check", refuse)
    with pytest.raises(RL.Refused, match="desktop profile.*insufficient GPU"):
        RL.reserve(canonical, "hardware", 1, 1, 1)
    assert snapshot(canonical)[1]["reserved"] == RL._zero()


def test_authorization_is_explicit_idempotent_and_closure_does_not_renew(canonical):
    before = snapshot(canonical)
    assert RL.campaign_authorization(canonical) is None
    assert snapshot(canonical) == before
    lease = RL.reserve(canonical, "prior", 1, 1, 10)
    with pytest.raises(RL.Refused, match="outstanding"):
        RL.authorize_campaign(canonical, "blocked", "test")
    RL.settle(canonical, lease["rid"], 1, 1, 1, "ok")
    record = RL.authorize_campaign(canonical, "once", "test")
    assert RL.authorize_campaign(canonical, "once", "test", now=time.time() + 20000) == record
    with pytest.raises(ValueError, match="different campaign terms"):
        RL.authorize_campaign(canonical, "once", "different")
    with pytest.raises(RL.Refused, match="already active"):
        RL.authorize_campaign(canonical, "another", "test")
    with pytest.raises(RL.Refused, match="does not match"):
        RL.close_campaign_authorization(canonical, "wrong", "done")
    lease = RL.reserve(canonical, "inflight", 1, 1, 10)
    with pytest.raises(RL.Refused, match="outstanding"):
        RL.close_campaign_authorization(canonical, "once", "done")
    RL.settle(canonical, lease["rid"], 1, 1, 1, "ok")
    usage = snapshot(canonical)[1]
    closed = RL.close_campaign_authorization(canonical, "once", "finished")
    assert RL.close_campaign_authorization(canonical, "once", "retry") == closed
    assert RL.campaign_authorization(canonical) is None
    assert RL.authorize_campaign(canonical, "once", "test") == record
    assert RL.campaign_authorization(canonical) is None
    assert snapshot(canonical)[0]["campaign_authorizations"] == [record]
    assert snapshot(canonical)[1] == usage


@pytest.mark.parametrize("field,value", [("paid_api_spend", 1), ("campaign_id", "other"),
                                        ("planning_target_is_limit", True), ("fixture", True)])
def test_malformed_authorization_fails_closed(canonical, field, value):
    RL.authorize_campaign(canonical, "bad-record", "test")
    s = Store(canonical)
    amendment = s.get(RL.AMEND)
    amendment["campaign_authorization"][field] = value
    s.set(RL.AMEND, amendment)
    s.close()
    with pytest.raises(RL.Refused, match="invalid local campaign"):
        RL.reserve(canonical, "blocked", 1, 1, 1)


def test_fixture_authorization_stays_fixture(tmp_path):
    root = tmp_path / "fixture"
    record = RL.authorize_campaign(root, "stub-only", "test", fixture=True)
    assert record["fixture"] is True
    lease = RL.reserve(root, "stub", 10, 10, 10, fixture=True)
    assert lease["fixture"] is True and lease["rid"].startswith("rf-")
    assert RL.gate_state() == "fixture"


@pytest.mark.parametrize("latch", ["switch-to-approved-model", {"operation_key": "switch", "phase": "unknown"}])
def test_unresolved_lifecycle_blocks_new_work_after_lease_expiry(canonical, latch):
    RL.authorize_campaign(canonical, "lifecycle", "test")
    prior = RL.reserve(canonical, "existing", 10, 10, 10)
    s = Store(canonical)
    s.set(RL.LIFECYCLE_UNKNOWN, latch)  # lifecycle owner writes before its CLI mutation
    s.close()
    now = prior["expires_at"] + 1
    state = RL.status(canonical, now=now)
    assert state["unknown_leases"] == [prior["rid"]]
    assert state["lifecycle_unknown"] == latch
    assert "verified idle inventory" in state["lifecycle_next_action"]
    for category in RL.LOCAL:
        ok, reason = RL.eligible(canonical, 10, 10, 10, category=category, now=now)
        assert not ok and "unresolved model lifecycle" in reason
    assert RL.reserve(canonical, "existing", 10, 10, 10, now=now)["reused"] is True
    before = snapshot(canonical)[1]
    with pytest.raises(RL.Refused, match="unresolved model lifecycle"):
        RL.reserve(canonical, "new-work", 10, 10, 10, now=now)
    assert snapshot(canonical)[1] == before
    # Settling an unrelated inference never clears the lifecycle-owned latch.
    RL.settle(canonical, prior["rid"], 10, 10, 10, "unknown")
    with pytest.raises(RL.Refused, match="unresolved model lifecycle"):
        RL.reserve(canonical, "still-blocked", 10, 10, 10, now=now)
    # Only the lifecycle reconciler clears its own latch after inspecting idle.
    s = Store(canonical)
    s.set(RL.LIFECYCLE_UNKNOWN, None)
    s.close()
    reservation = RL.reserve(canonical, "new-work", 10, 10, 10, now=now)
    assert not reservation.get("reused")
    assert RL.operation(canonical, "new-work")["state"] == "RESERVED"


def test_resource_ticket_timeout_is_bound_to_reservation(canonical):
    lease = RL.reserve(canonical, "timeout-ticket", 100, 50, 10)
    ticket = {"rid": lease["rid"], "in": 100, "out": 50, "timeout_s": 10}
    assert RL.validate_ticket(ticket) == (True, None)
    for forged in (11, 9, True, None):
        ok, reason = RL.validate_ticket({**ticket, "timeout_s": forged})
        assert not ok and "timeout" in reason
    del ticket["timeout_s"]
    assert RL.validate_ticket(ticket) == (False, "ticket timeout differs from the lease")
