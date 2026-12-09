"""Regression checks for retained trial indexes and atomic report admission."""
from contextlib import closing

import pytest

from hive import pantheon_selection_bridge as B, selection_pipeline as SP
from hive.storage import Store
from test_pantheon_selection_recheck import completed, initialized, evidence_counts


@pytest.mark.parametrize("mutation", ["drop", "duplicate", "reorder"])
def test_retained_index_changes_never_change_truthful_cost_or_trigger_work(completed, mutation):
    root, trial, original = completed
    cid = trial["comparison"]
    key = "selection/outcomes/" + cid
    with closing(Store(root)) as store:
        refs = store.get(key)
        before = evidence_counts(store, trial)
        altered = {"drop": refs[:-1], "duplicate": refs + refs[:1], "reorder": list(reversed(refs))}[mutation]
        store.set(key, altered)
    try:
        result = B.inspect(root, cid)
        assert result["evaluation"]["decision"] == "INCONCLUSIVE"
        assert result["costs"]["wall_s"] is None
        assert all(m["wall_s"] is None and m["wall_s_per_correct_completion"] is None for m in result["metrics"].values())
        assert result["no_gain"] is None
        with pytest.raises(ValueError):
            B.activate(root, cid)
        with pytest.raises(ValueError, match="admission history"):
            B.run(root, cid)
        with closing(Store(root)) as store:
            assert evidence_counts(store, trial) == before
    finally:
        with closing(Store(root)) as store:
            store.set(key, refs)
    assert B.inspect(root, cid)["evaluation"] == original["evaluation"]


def test_report_admission_rolls_back_journal_and_index_together(tmp_path, monkeypatch):
    root = tmp_path / "atomic-report-fixture"
    trial = initialized(root)
    cid = trial["comparison"]
    with closing(Store(root)) as store:
        spec, frozen_ref = SP.frozen(store, cid)
        report = {"comparison": cid, "frozen_ref": frozen_ref, "candidate": trial["candidates"]["baseline"],
                  "case_id": "case-trap", "attempt": 1,
                  "evaluator": {k: spec["evaluator"][k] for k in ("identity", "version", "sha256")},
                  "status": "UNFINISHED", "output_ref": None, "check_refs": [],
                  "effort": {"calls": 0, "wall_s": 0.0},
                  "detail": {"job_id": trial["jobs"]["baseline"]["case-trap"]}}
        original_record = store.record_evidence
        def interrupted(*args, **kwargs):
            result = original_record(*args, **kwargs)
            if args[1] == B.REPORT_EVENT:
                raise RuntimeError("synthetic report commit interruption")
            return result
        monkeypatch.setattr(store, "record_evidence", interrupted)
        with pytest.raises(RuntimeError, match="synthetic report commit"):
            SP.ingest(store, cid, report)
        assert store.get("selection/outcomes/" + cid, []) == []
        assert not [e for e in store.iter_events(cid) if e["event_type"] == B.REPORT_EVENT]
        monkeypatch.setattr(store, "record_evidence", original_record)
        ref = SP.ingest(store, cid, report)
        assert store.get("selection/outcomes/" + cid) == [ref]
        assert len(B.validate_report_history(store, spec)) == 1
        assert evidence_counts(store, trial) == ([], [], [])


def test_comparison_closed_before_admission_lock_refuses_late_report(tmp_path, monkeypatch):
    root = tmp_path / "closed-report-fixture"
    trial = initialized(root)
    cid = trial["comparison"]
    with closing(Store(root)) as store:
        spec, frozen_ref = SP.frozen(store, cid)
        report = {"comparison": cid, "frozen_ref": frozen_ref, "candidate": trial["candidates"]["baseline"],
                  "case_id": "case-trap", "attempt": 1,
                  "evaluator": {k: spec["evaluator"][k] for k in ("identity", "version", "sha256")},
                  "status": "UNFINISHED", "output_ref": None, "check_refs": [],
                  "effort": {"calls": 0, "wall_s": 0.0},
                  "detail": {"job_id": trial["jobs"]["baseline"]["case-trap"]}}
        original_put = store.put_artifact
        closed = False
        def close_before_lock(value):
            nonlocal closed
            ref = original_put(value)
            if isinstance(value, dict) and value.get("kind") == "selection_report" and not closed:
                closed = True
                assert SP.decide(store, cid)["decision"] == "INCONCLUSIVE"
            return ref
        monkeypatch.setattr(store, "put_artifact", close_before_lock)
        with pytest.raises(ValueError, match="closed during report admission"):
            SP.ingest(store, cid, report)
        assert closed
        assert store.get("selection/outcomes/" + cid, []) == []
        assert not [e for e in store.iter_events(cid) if e["event_type"] == B.REPORT_EVENT]
        assert evidence_counts(store, trial) == ([], [], [])
