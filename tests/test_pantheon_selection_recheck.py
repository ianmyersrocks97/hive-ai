"""Independent bounded review: public synthetic Stores, real jobs/S05, no models.

Retained-report substitutions change only one routing pointer to a new immutable
artifact. Original receipts, job journals, frozen comparisons and source bytes
stay intact; evaluate/activate must authenticate the retained report again.
"""
from contextlib import closing
import copy
import json
from pathlib import Path

import pytest
from conftest import isolate

from hive import lineage as L, pantheon_runtime as R
from hive import pantheon_selection_bridge as B, pantheon_verification as V
from hive import selection_pipeline as SP, work_orders as W
from hive.storage import Store


EXAMPLE = Path(__file__).resolve().parents[1] / "configs/pantheon-trial-example"


def public_plan():
    return json.loads((EXAMPLE / "plan.json").read_text(encoding="utf-8"))


def initialized(root):
    B.initialize(root, label="independent selection recheck: disposable public synthetic Store")
    return B.freeze(root, public_plan())


def outcome_rows(store, cid):
    return [store.read_artifact(ref) for ref in store.get("selection/outcomes/" + cid, [])]


def evidence_counts(store, trial):
    jobs = [store.get(W.JOB + jid) for arm in trial["jobs"].values() for jid in arm.values()]
    invocations = [a["invocation_id"] for j in jobs for st in j.get("steps", []) for a in st["attempts"]]
    receipts = [r[0] for r in store.db.execute("SELECT key FROM kv WHERE key LIKE ?", (V.PREFIX + "%",))]
    usage_file = store.root / "workorder-usage.jsonl"
    usage = [json.loads(line) for line in usage_file.read_text().splitlines()] if usage_file.exists() else []
    return invocations, receipts, usage


@pytest.fixture(scope="module")
def completed(tmp_path_factory):
    root = tmp_path_factory.mktemp("independent-selection") / "synthetic-store"
    with pytest.MonkeyPatch.context() as mp:   # this runs before the autouse isolation
        isolate(mp, tmp_path_factory)
        trial = initialized(root)
        result = B.run(root, trial["comparison"])
    assert result["evaluation"]["decision"] == "SELECTED"
    return root, trial, result


@pytest.mark.parametrize("field", ["output_ref", "evaluator", "effort", "check_refs"])
def test_retained_report_substitution_is_reauthenticated(completed, field):
    root, trial, original = completed
    cid = trial["comparison"]
    s = Store(root)
    key = "selection/outcomes/" + cid
    refs = s.get(key)
    try:
        rows = [s.read_artifact(ref) for ref in refs]
        pos = next(i for i, r in enumerate(rows) if r["candidate"] == trial["candidates"]["challenger"] and r["case_id"] == "case-trap")
        foreign = next(r for r in rows if r["candidate"] == trial["candidates"]["baseline"] and r["case_id"] == "case-retain")
        changed = copy.deepcopy(rows[pos])
        if field == "output_ref":
            changed[field] = foreign[field]
        elif field == "evaluator":
            changed[field]["sha256"] = "0" * 64
        elif field == "effort":
            changed[field]["wall_s"] += 1000.0
        else:
            # This is a real accepted S05 check, but for another arm AND case.
            changed[field] = foreign[field]
        altered = refs.copy()
        altered[pos] = s.put_artifact(changed)
        s.set(key, altered)
        view = SP.evaluate(s, cid)
        assert view["decision"] == "INCONCLUSIVE", (
            f"retained {field} rebound without reauthentication: {view['decision']}; "
            f"effort={view['effort']}, unknown={view['unknown']}"
        )
        with pytest.raises(ValueError):
            B.activate(root, cid)
    finally:
        s.set(key, refs)
        s.close()
    assert B.inspect(root, cid)["evaluation"] == original["evaluation"]


def test_stop_restart_preserves_job_receipt_chronology_and_exact_costs(tmp_path):
    root = tmp_path / "stop-synthetic-store"
    trial = initialized(root)
    cid = trial["comparison"]
    jid = trial["jobs"]["baseline"]["case-trap"]
    held = R.halt(root, jid, intent_id="independent-stop", reason="public synthetic restart", stop=True)
    paused = B.run(root, cid)
    assert paused["evaluation"]["decision"] == "INCONCLUSIVE"
    assert paused["no_gain"] is None
    assert all(m["p_correct_completed"] is None and m["unknown"] == 2 for m in paused["metrics"].values())
    with closing(Store(root)) as s:
        assert evidence_counts(s, trial) == ([], [], [])
        assert all(r["status"] == "UNFINISHED" and r["effort"] == {"calls": 0, "wall_s": 0.0} for r in outcome_rows(s, cid))
    R.resume(root, jid, pause_intent=held["held_pause"], clear_stop=True)
    finished = B.run(root, cid)
    assert finished["evaluation"]["decision"] == "SELECTED"
    with closing(Store(root)) as s:
        seal = B._seal(s, cid)
        spec, _ = SP.frozen(s, cid)
        B.validate_chronology(s, spec)
        invocations, receipts, usage = evidence_counts(s, trial)
        assert len(invocations) == len(set(invocations)) == len(receipts) == len(usage) == 4
        assert {r["invocation_id"] for r in usage} == set(invocations)
        assert len(outcome_rows(s, cid)) == 8
        totals = []
        for candidate in trial["candidates"].values():
            meta = L.metadata_of(s, candidate)
            assert meta["output_refs"] == []
            for ref in meta["recipe_case_refs"]:
                row = s.read_artifact(ref)
                events = list(s.iter_events(row["job_id"]))
                assert next(e["seq"] for e in events if e["event_type"] == "pantheon.bound") < seal["seq"]
                observed = [e for e in events if e["event_type"] == "workorder.attempt_observed"]
                assert len(observed) == 1 and observed[0]["seq"] > seal["seq"]
                view = R.inspect_bound(s, row["job_id"])
                rid = view["verification"]["checks"][0]["receipt_id"]
                receipt_events = [e for e in s.iter_events(V.PREFIX + rid) if e["event_type"] == V.EVENT]
                assert len(receipt_events) == 1 and receipt_events[0]["seq"] > observed[0]["seq"]
                totals.append(view["costs"]["wall_s"])
        assert finished["costs"]["wall_s"] == pytest.approx(sum(totals))
        before = evidence_counts(s, trial), s.get("selection/outcomes/" + cid)
    assert B.run(root, cid)["evaluation"] == finished["evaluation"]
    with closing(Store(root)) as s:
        assert (evidence_counts(s, trial), s.get("selection/outcomes/" + cid)) == before


def test_pending_report_cannot_claim_failure_completion_or_execution_cost(tmp_path):
    root = tmp_path / "pending-synthetic-store"
    trial = initialized(root)
    cid = trial["comparison"]
    candidate = trial["candidates"]["baseline"]
    jid = trial["jobs"]["baseline"]["case-trap"]
    with closing(Store(root)) as s:
        spec, frozen_ref = SP.frozen(s, cid)
        report = {"comparison": cid, "frozen_ref": frozen_ref, "candidate": candidate,
                  "case_id": "case-trap", "attempt": 1,
                  "evaluator": {k: spec["evaluator"][k] for k in ("identity", "version", "sha256")},
                  "status": "UNFINISHED", "output_ref": None, "check_refs": [],
                  "effort": {"calls": 0, "wall_s": 0.0}, "detail": {"job_id": jid}}
        for status in ("COMPLETED", "FAILED_INFRA"):
            with pytest.raises(ValueError, match="status differs"):
                SP.ingest(s, cid, dict(report, status=status))
        for effort in ({"calls": 1, "wall_s": 0.0}, {"calls": 0, "wall_s": 1.0}):
            with pytest.raises(ValueError, match="report cost"):
                SP.ingest(s, cid, dict(report, effort=effort))
        SP.ingest(s, cid, report)
        assert len(outcome_rows(s, cid)) == 1
        assert evidence_counts(s, trial) == ([], [], [])
        view = SP.evaluate(s, cid)
        assert view["decision"] == "INCONCLUSIVE" and len(view["unknown"]) == 4
    assert B.inspect(root, cid)["no_gain"] is None


@pytest.mark.parametrize("field", ["output_ref", "evaluator", "check_refs"])
def test_fixture_activation_refuses_rebound_retained_evidence(completed, field):
    root, trial, _ = completed
    cid = trial["comparison"]
    key = "selection/outcomes/" + cid
    with closing(Store(root)) as s:
        refs = s.get(key)
        rows = [s.read_artifact(ref) for ref in refs]
        pos = next(i for i, r in enumerate(rows) if r["candidate"] == trial["candidates"]["challenger"] and r["case_id"] == "case-trap")
        other = next(r for r in rows if r["candidate"] == trial["candidates"]["baseline"] and r["case_id"] == "case-retain")
        changed = copy.deepcopy(rows[pos])
        if field == "evaluator":
            changed[field]["sha256"] = "0" * 64
        else:
            changed[field] = other[field]
        altered = refs.copy()
        altered[pos] = s.put_artifact(changed)
        s.set(key, altered)
    try:
        refused = False
        activation = None
        try:
            activation = B.activate(root, cid)
        except ValueError:
            refused = True
        assert refused, f"fixture activation trusted rebound {field}: {activation}"
    finally:
        with closing(Store(root)) as s:
            s.set(key, refs)


def test_later_input_cannot_override_retained_method_before_any_effect(completed):
    root, trial, _ = completed
    cid = trial["comparison"]
    B.activate(root, cid)
    case = json.loads((EXAMPLE / "later-public.json").read_text(encoding="utf-8"))
    case["input"]["method"] = "naive_substring"
    with closing(Store(root)) as s:
        before = evidence_counts(s, trial)
        bindings = list(s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (R.BIND + "%",)))
    with pytest.raises(ValueError, match="override the frozen method"):
        B.reuse(root, cid, case)
    with closing(Store(root)) as s:
        assert evidence_counts(s, trial) == before
        assert list(s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (R.BIND + "%",))) == bindings
