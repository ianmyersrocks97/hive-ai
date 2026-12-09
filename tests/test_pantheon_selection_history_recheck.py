"""Independent recheck of bounded report-history admission (8 Dec 2026).

Synthetic disposable Stores only; deterministic local operators; no models/network.
Races are simulated deterministically by a second connection acting at the exact
moment between SP.ingest's unlocked reads and its writer transaction.
"""
from contextlib import closing
import hashlib
import json

import pytest

from hive import pantheon_selection_bridge as B, selection_pipeline as SP
from hive.run_state import RunStates
from hive.storage import Store
from test_pantheon_selection_recheck import completed, initialized, evidence_counts  # noqa: F401


def _report(store, trial, cid):
    spec, frozen_ref = SP.frozen(store, cid)
    return {"comparison": cid, "frozen_ref": frozen_ref, "candidate": trial["candidates"]["baseline"],
            "case_id": "case-trap", "attempt": 1,
            "evaluator": {k: spec["evaluator"][k] for k in ("identity", "version", "sha256")},
            "status": "UNFINISHED", "output_ref": None, "check_refs": [],
            "effort": {"calls": 0, "wall_s": 0.0},
            "detail": {"job_id": trial["jobs"]["baseline"]["case-trap"]}}


def _race_before_lock(monkeypatch, store, action):
    """Run `action` once, right after ingest wrote its immutable report artifact and
    right before it opens BEGIN IMMEDIATE (all of ingest's unlocked reads are done)."""
    original, fired = store.put_artifact, []

    def hooked(value):
        ref = original(value)
        if isinstance(value, dict) and value.get("kind") == "selection_report" and not fired:
            fired.append(True)
            action()
        return ref
    monkeypatch.setattr(store, "put_artifact", hooked)
    return fired


def _report_events(store, cid):
    return [e for e in store.iter_events(cid) if e["event_type"] == B.REPORT_EVENT]


def test_concurrent_decision_cannot_be_followed_by_a_late_report(tmp_path, monkeypatch):
    """SP.ingest reads RunStates.resume before its writer lock. A decide() that closes
    the run in that window must not be followed by an admitted report."""
    root = tmp_path / "decide-race-store"
    trial = initialized(root)
    cid = trial["comparison"]
    with closing(Store(root)) as store:
        report = _report(store, trial, cid)

        def decide_elsewhere():
            with closing(Store(root)) as other:
                assert SP.decide(other, cid)["decision"] == "INCONCLUSIVE"
        fired = _race_before_lock(monkeypatch, store, decide_elsewhere)
        outcome = None
        try:
            SP.ingest(store, cid, report)
        except Exception as exc:  # noqa: BLE001 - recorded, then asserted below
            outcome = exc
        assert fired, "race hook did not fire"
        state = RunStates(store).resume(cid)
        assert state["terminal"], "decide did not close the comparison"
        admitted = _report_events(store, cid)
        indexed = store.get("selection/outcomes/" + cid, [])
        assert not admitted and not indexed, (
            f"report admitted after the comparison run was closed: events={len(admitted)} "
            f"index={len(indexed)} ingest_outcome={type(outcome).__name__}: {outcome}")
        assert isinstance(outcome, ValueError)


def test_competing_same_attempt_writer_is_detected_under_the_lock(tmp_path, monkeypatch):
    """Another writer admits attempt 1 between ingest's unlocked read and its lock: the
    locked recheck must refuse and leave exactly one admission, one index row."""
    root = tmp_path / "attempt-race-store"
    trial = initialized(root)
    cid = trial["comparison"]
    with closing(Store(root)) as store:
        report = _report(store, trial, cid)

        def admit_elsewhere():
            with closing(Store(root)) as other:
                SP.ingest(other, cid, dict(report))
        fired = _race_before_lock(monkeypatch, store, admit_elsewhere)
        with pytest.raises(ValueError, match="changed during admission"):
            SP.ingest(store, cid, report)
        assert fired
        assert len(_report_events(store, cid)) == 1
        assert len(store.get("selection/outcomes/" + cid)) == 1
        assert len(B.validate_report_history(store, SP.frozen(store, cid)[0])) == 1
        assert not store.db.in_transaction


def _tree_hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_query_only_reads_preserve_every_store_byte_even_for_invalid_history(completed):
    root, trial, original = completed
    cid = trial["comparison"]
    key = "selection/outcomes/" + cid
    before = _tree_hashes(root)
    clean = B.inspect(root, cid)
    SP.status(root, cid)
    assert clean["evaluation"] == original["evaluation"]
    assert _tree_hashes(root) == before
    with closing(Store(root)) as store:
        refs = store.get(key)
        store.set(key, list(reversed(refs)))
    try:
        tampered_before = _tree_hashes(root)
        bad = B.inspect(root, cid)
        SP.status(root, cid)
        assert bad["evaluation"]["decision"] == "INCONCLUSIVE" and bad["problems"]
        assert _tree_hashes(root) == tampered_before
    finally:
        with closing(Store(root)) as store:
            store.set(key, refs)
    assert B.inspect(root, cid)["evaluation"] == original["evaluation"]


def test_report_borrowed_from_another_trial_is_not_admitted_history(tmp_path):
    """A valid report artifact from a different comparison cannot be indexed here."""
    donor_root, host_root = tmp_path / "donor-store", tmp_path / "host-store"
    donor, host = initialized(donor_root), initialized(host_root)
    with closing(Store(donor_root)) as store:
        ref = SP.ingest(store, donor["comparison"], _report(store, donor, donor["comparison"]))
        borrowed = store.read_artifact(ref)
    with closing(Store(host_root)) as store:
        # Same plan => same frozen comparison id in a different Store; rebind the
        # report to a foreign comparison id to model a cross-trial artifact.
        foreign = dict(borrowed, comparison="0" * 64)
        store.set("selection/outcomes/" + host["comparison"], [store.put_artifact(foreign)])
        spec, _ = SP.frozen(store, host["comparison"])
        with pytest.raises(ValueError):
            B.validate_report_history(store, spec)
        decision = SP.evaluate(store, host["comparison"])
        assert decision["decision"] == "INCONCLUSIVE" and decision["effort"]["wall_s"] is None
