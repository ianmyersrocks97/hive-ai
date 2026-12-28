"""P11 restrictive maintenance scope: control key `maintenance_scope` on the EXISTING supervisor/control. Needs the reviewed patches
(cohesive/p11-maintenance-scope-maintenance.patch and -supervisor.patch); skipped on an unpatched tree and run against a patched scratch copy.
Real Supervisor and Store under tmp_path; model, network and units are fakes at the module edges (UL/OL enumerate+run). Excluded functions are armed to fail if called."""
import json
import os
import time
import types
from pathlib import Path

import pytest

from hive import maintenance as MT
from hive import operational_learning as OL
from hive import operator_runtime as O
from hive import supervisor as SV
from hive import upstream_learning as UL
from hive import composition_maintenance as CM
from hive.storage import Store

PATCHED = hasattr(MT, "run_scoped_cycle") and hasattr(SV.Supervisor, "_maintenance_scope")
pytestmark = pytest.mark.skipif(not PATCHED, reason="maintenance-scope patches not applied")

OL_UNITS = [{"tier": 1, "kind": "oplearn_submit", "id": "h0"}, {"tier": 1, "kind": "oplearn_evaluate", "id": "h1"}, {"tier": 1, "kind": "oplearn_watch", "id": "h2"}, {"tier": 2, "kind": "oplearn_observe", "id": "observe"}]
UL_UNITS = [{"tier": 2, "kind": "upstream_watch", "id": "w1"}]
EXCLUDED = [(MT, n) for n in ("run_cycle", "promote", "acquire", "rank", "train_unit", "cleanup_unit", "cleanup", "cleanup_dev", "ensure_amendment", "_skill_units", "learning_status", "_cap_candidates",
                              "_source_episodes", "allowance")] + [(CM, "run_cycle"), (SV.Supervisor, "_default_cycle")]
VALID = [["upstream_watch"], ["oplearn_evaluate"], ["oplearn_observe"], ["upstream_watch", "oplearn_observe"], ["oplearn_observe", "upstream_watch", "oplearn_evaluate"]]
INVALID = ["upstream_watch", [], {}, "", 0, False, True, [None], [1], [["upstream_watch"]], ["upstream_watch", "upstream_watch"], ["upstream_watch", "bogus"], ["bogus"], ["cleanup"], ["promote"],
           ["oplearn_submit"], ["oplearn_watch"], ["composition"], ["run_improvement"], {"upstream_watch": True}]


def with_need(units): return [dict(u, need=(0, 0, 0), category="maintenance") for u in units]


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setattr(SV.shutil, "disk_usage", lambda path: types.SimpleNamespace(total=16 << 30, used=8 << 30, free=8 << 30))
    store = tmp_path / "s"
    Store(store).close()
    ran, results, t = [], {}, [1000.0]
    monkeypatch.setattr(OL, "units", lambda root, observe=True, kinds=None: with_need([u for u in OL_UNITS if kinds is None or u["kind"] in kinds]))
    monkeypatch.setattr(UL, "units", lambda root: with_need(UL_UNITS))
    def run(tag):
        def fn(root, unit, ctx):
            ran.append((tag, unit["kind"], unit["id"]))
            return dict(results.get(unit["kind"], {"did_work": False, "outcome": "unchanged"}))
        return fn
    monkeypatch.setattr(OL, "run_unit", run("ol")); monkeypatch.setattr(UL, "run_unit", run("ul"))
    sv = SV.Supervisor(store, clock=lambda: t[0])
    return types.SimpleNamespace(store=store, sv=sv, ran=ran, results=results, t=t, mp=monkeypatch, tmp=tmp_path)


def arm(w):
    """Every excluded function now fails loudly if a scoped cycle touches it."""
    calls = []
    for mod, name in EXCLUDED:
        def boom(*a, _n=name, **k): calls.append(_n); raise AssertionError("excluded function called: " + _n)
        w.mp.setattr(mod, name, boom)
    return calls


def seed(w, n=8):
    with O._txn(w.sv.s): w.sv.s.set(SV.EPI, [{"job_id": f"x{i}", "outcome": "FAILED", "family": "other", "signature": "S", "at": 0} for i in range(n)])


def kv(store, key):
    s = Store(store)
    try: return s.get(key)
    finally: s.close()


def snapshot(store):
    s = Store(store)
    try: return {k: json.dumps(s.get(k), sort_keys=True, default=str) for (k,) in s.db.execute("SELECT key FROM kv").fetchall()}
    finally: s.close()


def scope(w, value): SV.control_flags(w.sv.s, maintenance_scope=value)


def errors(store):
    s = Store(store)
    try: return [k for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE 'supervisor/maintenance-scope-errors/%'").fetchall()]
    finally: s.close()


# -- validator ----------------------------------------------------------------------------------------------------------------------------
def test_scope_validator_accepts_only_absent_or_a_nonempty_unique_list_of_the_three_kinds():
    assert MT.maintenance_scope(None) == (None, None)
    for v in VALID: assert MT.maintenance_scope(v) == (tuple(v), None)
    for v in INVALID:
        got, why = MT.maintenance_scope(v)
        assert got is None and why, v
    assert MT.SCOPE_KINDS == ("upstream_watch", "oplearn_evaluate", "oplearn_observe")
    with pytest.raises(ValueError): MT.run_scoped_cycle("x", {"queue_waiting": lambda: False}, ["bogus"])


# -- default behaviour preserved ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("explicit_null", [False, True])
def test_absent_or_null_scope_runs_the_complete_unchanged_cycle(w, explicit_null):
    seen = []
    real_cm, real_mt = CM.run_cycle, MT.run_cycle
    w.mp.setattr(CM, "run_cycle", lambda s, ctx: seen.append("cm") or real_cm(s, ctx))
    w.mp.setattr(MT, "run_cycle", lambda root, ctx: seen.append("mt") or real_mt(root, ctx))
    w.mp.setattr(MT, "run_scoped_cycle", lambda *a, **k: pytest.fail("no scope: the scoped cycle must not run"))
    if explicit_null: scope(w, None)
    seed(w); w.sv._hold(); rec = w.sv.maintenance()
    assert seen == ["cm", "mt"] and rec["state"] == "COMPLETE" and "scope" not in rec and rec["result"]["decision"] == "no justified change" and "scope" not in rec["result"], rec.get("error")
    m = kv(w.store, SV.MAINT)
    assert m["n"] == 1 and m["last_count"] == 8 and "last_composition_count" in m and errors(w.store) == []


def test_a_supervisor_without_the_scope_key_never_consults_hive_maintenance_for_it(w):
    w.mp.setattr(MT, "maintenance_scope", lambda v: pytest.fail("absent scope must not even be validated"))
    assert w.sv._maintenance_scope() == (None, None)


def test_learning_unit_without_kinds_still_enumerates_everything(w):
    seen = []
    w.mp.setattr(MT, "_skill_units", lambda root, ctx: seen.append("full") or with_need([{"tier": 2, "kind": "upstream_watch", "id": "w1"}]))
    r = MT.learning_unit(w.store, {"queue_waiting": lambda: False})
    assert seen == ["full"] and r["kind"] == "upstream_watch" and w.ran == [("ul", "upstream_watch", "w1")]


# -- invalid scope: visible, fail closed, before any effect -------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", INVALID, ids=[repr(v)[:30] for v in INVALID])
def test_invalid_scope_is_refused_visibly_before_numbering_cm_or_any_unit(w, bad):
    calls = arm(w); seed(w); w.sv._hold()
    scope(w, bad)
    rec = w.sv.maintenance()
    assert rec["state"] == "REFUSED_SCOPE" and "maintenance_scope" in rec["error"]
    assert w.ran == [] and calls == [] and kv(w.store, "supervisor/maintenance/1") is None and (kv(w.store, SV.MAINT) or {"n": 0})["n"] == 0
    assert len(errors(w.store)) == 1 and w.sv.maintenance_due()   # one visible record; the cadence is untouched, so it stays due
    w.sv.maintenance()
    assert len(errors(w.store)) == 1   # the same refusal is not re-recorded


@pytest.mark.parametrize("bad", ["bogus", [], ["x", "upstream_watch"], ["upstream_watch", "upstream_watch"]])
def test_step_with_an_invalid_scope_idles_instead_of_looping_and_dispatches_nothing(w, bad):
    calls = arm(w); seed(w); scope(w, bad)
    assert w.sv.step() == "idle" and w.sv.step() == "idle"
    assert w.ran == [] and calls == [] and kv(w.store, "supervisor/maintenance/1") is None and len(errors(w.store)) == 1


# -- valid scope: restricted cycle ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value", VALID, ids=["+".join(v) for v in VALID])
def test_a_scoped_cycle_runs_only_requested_kinds_through_the_existing_units_and_touches_no_excluded_function(w, value):
    calls = arm(w); seed(w); scope(w, value)
    w.results["oplearn_evaluate"] = {"did_work": True, "outcome": "evaluated"}
    w.sv._hold(); rec = w.sv.maintenance()
    assert calls == [] and rec["n"] == 1 and rec["scope"] == value and rec["result"]["scope"] == value and rec["state"] == "COMPLETE", (calls, rec.get("error"))
    kinds = {k for (_, k, _) in w.ran}
    assert kinds <= set(value) and kinds   # never an unrequested kind (oplearn_submit/oplearn_watch/composition/skills/cleanup are excluded)
    assert {k for (_, k, _) in w.ran} & {"oplearn_submit", "oplearn_watch"} == set()
    m = kv(w.store, SV.MAINT)
    assert m["n"] == 1 and m["last_count"] == 0 and m["scoped"]["last_count"] == 8 and m["scoped"]["scope"] == value   # full-cycle fields untouched; only the scoped counters consumed


def test_tier_order_and_stop_at_the_first_unit_that_does_work(w):
    arm(w); seed(w)
    scope(w, ["upstream_watch", "oplearn_observe", "oplearn_evaluate"])
    w.results["oplearn_evaluate"] = {"did_work": False, "outcome": "nothing"}
    w.results["oplearn_observe"] = {"did_work": True, "outcome": "observed"}
    w.sv._hold(); rec = w.sv.maintenance()
    assert [x[1:] for x in w.ran] == [("oplearn_evaluate", "h1"), ("oplearn_observe", "observe")]   # tier 1 first; a unit that did work ends the cycle (the watch never ran)
    assert rec["result"]["did_work"] is True and rec["result"]["unit"]["kind"] == "oplearn_observe"


def test_an_unchanged_watch_reports_did_work_false_and_the_cycle_is_recorded_complete(w):
    arm(w); seed(w); scope(w, ["upstream_watch"])
    w.results["upstream_watch"] = {"did_work": False, "outcome": "unchanged", "status": "NO_NEW_EVIDENCE"}
    w.sv._hold(); rec = w.sv.maintenance()
    r = rec["result"]
    assert rec["state"] == "COMPLETE" and r["did_work"] is False and r["unit"]["kind"] == "upstream_watch" and r["unit"]["id"] == "w1" and r["unit"]["outcome"] == "unchanged" and w.ran == [("ul", "upstream_watch", "w1")]
    assert kv(w.store, SV.MAINT)["n"] == 1


def test_a_scoped_cycle_leaves_the_composition_cadence_and_every_unrelated_record_alone(w):
    arm(w); seed(w)
    with O._txn(w.sv.s): w.sv.s.set(SV.MAINT, {"n": 4, "last_at": 5.0, "last_count": 0, "last_composition_count": 3})
    w.sv._hold()
    scope(w, ["upstream_watch", "oplearn_observe"])
    after_scope_flag = snapshot(w.store)
    rec = w.sv.maintenance()
    after = snapshot(w.store)
    changed = {k for k in after if after.get(k) != after_scope_flag.get(k)} | (set(after_scope_flag) - set(after))
    assert changed == {SV.MAINT, "supervisor/maintenance/5"}, changed
    m = kv(w.store, SV.MAINT)   # shared n advanced; EVERY full-cycle field preserved; only the scoped counters consumed
    assert (m["n"], m["last_at"], m["last_count"], m["last_composition_count"]) == (5, 5.0, 0, 3)
    assert m["scoped"] == {"scope": ["upstream_watch", "oplearn_observe"], "last_at": 1000.0, "last_count": 8, "last_composition_count": len(CM.episodes(w.sv.s))}
    assert rec["scope"] == ["upstream_watch", "oplearn_observe"] and rec["state"] == "COMPLETE"


def test_real_enumerators_on_an_empty_store_find_no_unit_and_write_nothing_else(w):
    w.mp.undo()   # real OL.units / UL.units / run_unit (nothing registered): the scoped cycle only reads
    w.mp.setattr(SV, "_obs_active", lambda: False)   # undo() also dropped conftest's: OBS may be open on this PC
    w.mp.setattr(SV.shutil, "disk_usage", lambda path: types.SimpleNamespace(total=16 << 30, used=8 << 30, free=8 << 30))
    calls = arm(w); seed(w); scope(w, ["upstream_watch", "oplearn_evaluate", "oplearn_observe"])
    w.sv._hold(); before = snapshot(w.store)
    rec = w.sv.maintenance()
    after = snapshot(w.store)
    assert calls == [] and rec["state"] == "COMPLETE" and rec["result"]["did_work"] is False and rec["result"]["unit"] is None
    assert {k for k in after if after.get(k) != before.get(k)} == {SV.MAINT, "supervisor/maintenance/1"}


# -- yield / queue / hold / ownership --------------------------------------------------------------------------------------------------------
def test_a_waiting_queue_yields_before_any_unit_and_the_cycle_stays_due(w):
    arm(w); seed(w); scope(w, ["upstream_watch"])
    w.sv._hold(); w.mp.setattr(w.sv, "_queue_waiting", lambda: True)
    rec = w.sv.maintenance()
    assert rec["state"] == "YIELDED" and rec["result"]["yielded"] is True and rec["result"]["scope"] == ["upstream_watch"] and w.ran == []
    assert w.sv.maintenance_due() and kv(w.store, SV.MAINT)["n"] == 0


def test_a_unit_that_yields_mid_cycle_keeps_the_cycle_due_and_reuses_its_number(w):
    arm(w); seed(w); scope(w, ["oplearn_observe"])
    w.results["oplearn_observe"] = {"did_work": False, "yielded": True, "outcome": "foreground work is waiting"}
    w.sv._hold(); rec = w.sv.maintenance()
    assert rec["state"] == "YIELDED" and rec["result"]["at_step"] == "learn" and w.sv.maintenance_due()
    w.results["oplearn_observe"] = {"did_work": True, "outcome": "observed"}
    rec2 = w.sv.maintenance()
    assert rec2["n"] == 1 and rec2["state"] == "COMPLETE" and kv(w.store, "supervisor/maintenance/1/history")[0]["state"] == "YIELDED" and not w.sv.maintenance_due()


@pytest.mark.parametrize("control,expect", [({"maintenance_hold": True}, "idle"), ({"pause": True}, "paused"), ({"stop": True}, "stop")])
def test_scope_cannot_bypass_hold_pause_or_stop(w, control, expect):
    calls = arm(w); seed(w); scope(w, ["upstream_watch"])
    SV.control_flags(w.sv.s, **control)
    assert w.sv.step() == expect and w.ran == [] and calls == [] and kv(w.store, "supervisor/maintenance/1") is None


def test_scope_cannot_bypass_the_global_STOP_file(w):
    arm(w); seed(w); scope(w, ["upstream_watch"])
    (w.store / "STOP").write_text("stop")
    assert w.sv.step() == "paused" and w.ran == [] and kv(w.store, "supervisor/maintenance/1") is None


def test_a_displaced_instance_runs_no_unit_and_writes_no_record(w):
    arm(w); seed(w); scope(w, ["upstream_watch"]); w.sv._hold()
    w.sv.s.set(SV.INST, {"owner": "someone-else", "pid": os.getpid(), "token": None, "heartbeat_at": w.sv.clock()})
    with pytest.raises(SV.Stale): w.sv.maintenance()
    assert w.ran == [] and kv(w.store, "supervisor/maintenance/1") is None


def test_exactly_one_observed_cycle_then_the_held_state_returns(w):
    calls = arm(w); seed(w); scope(w, ["upstream_watch"])
    SV.control_flags(w.sv.s, maintenance_hold=True)
    assert w.sv.step() == "idle" and w.ran == []                     # held: nothing, though due
    SV.control_flags(w.sv.s, maintenance_hold=False)
    assert w.sv.step() == "maintenance" and w.ran == [("ul", "upstream_watch", "w1")]   # one cycle through the registered loop's own step
    assert kv(w.store, "supervisor/maintenance/1")["scope"] == ["upstream_watch"] and kv(w.store, "supervisor/maintenance/2") is None
    assert w.sv.step() == "idle" and len(w.ran) == 1                 # numbering/cadence consumed: not due again
    seed(w, 17)                                                      # due again
    SV.control_flags(w.sv.s, maintenance_hold=True)
    assert w.sv.step() == "idle" and len(w.ran) == 1 and calls == []  # back to held: still nothing


# -- C1: a scoped cycle consumes only ITS OWN cadence (m["scoped"]); full-cycle triggers stay exactly as they were ---------------------------------
def backlog(w, n=10, expired=True):
    """Composition backlog >= EVERY_N (and optionally an EVALUATING composition cycle past its deadline): the work only the full cycle can do."""
    w.mp.setattr(CM, "episodes", lambda s: [{}] * n)
    if expired:
        with O._txn(w.sv.s): w.sv.s.set("composition/cycles", {"c1": {"status": "EVALUATING", "deadline": 1.0}})


FULL = ("last_at", "last_count", "last_composition_count")


def test_backlog_plus_an_expired_evaluating_cycle_does_not_retrigger_after_one_scoped_cycle(w):
    arm(w); backlog(w); scope(w, ["upstream_watch"])
    assert w.sv.maintenance_due()                     # first scoped cycle is due exactly when a full cycle would be (falls back to the full fields)
    m0 = kv(w.store, SV.MAINT)
    w.sv._hold(); rec = w.sv.maintenance()
    m = kv(w.store, SV.MAINT)
    assert rec["state"] == "COMPLETE" and m["n"] == 1 and {k: m.get(k) for k in FULL} == {k: m0.get(k) for k in FULL}   # full-cycle fields never touched (an absent counter stays absent)
    assert m["scoped"] == {"scope": ["upstream_watch"], "last_at": 1000.0, "last_count": 0, "last_composition_count": 10}
    assert not w.sv.maintenance_due()                 # no hot loop: neither the backlog nor the expired cycle (dropped for a scope) can retrigger it
    for _ in range(3): assert w.sv.step() == "idle"
    assert w.ran == [("ul", "upstream_watch", "w1")]


def test_the_scoped_time_trigger_uses_the_scoped_clock_and_only_new_records(w):
    arm(w); backlog(w, 10, expired=False); scope(w, ["upstream_watch"]); w.sv._hold(); w.sv.maintenance()
    assert not w.sv.maintenance_due()
    w.mp.setattr(CM, "episodes", lambda s: [{}] * 12)            # two NEW composition records: due only through the existing 4 h rule from the SCOPED last_at
    w.t[0] += SV.EVERY_S - 1
    assert not w.sv.maintenance_due()
    w.t[0] += 2
    assert w.sv.maintenance_due()
    w.mp.setattr(CM, "episodes", lambda s: [{}] * 10)            # and never from the old backlog alone
    assert not w.sv.maintenance_due()


def test_clearing_the_scope_leaves_the_original_full_triggers_due_and_runs_the_composition_cycle(w):
    arm(w); backlog(w); scope(w, ["upstream_watch"]); w.sv._hold()
    m0 = (w.sv.maintenance_due(), kv(w.store, SV.MAINT))[1]
    w.sv.maintenance()
    assert not w.sv.maintenance_due()
    cm = []
    w.mp.setattr(CM, "run_cycle", lambda s, ctx: cm.append("cm") or {})
    w.mp.setattr(MT, "run_cycle", lambda root, ctx: {"decision": "full"})
    scope(w, None)
    assert w.sv.maintenance_due()                     # the original backlog + expired triggers were never consumed
    rec = w.sv.maintenance()
    m = kv(w.store, SV.MAINT)
    assert cm == ["cm"] and rec["state"] == "COMPLETE" and "scope" not in rec and rec["result"]["decision"] == "full"
    assert m["n"] == 2 and "scoped" not in m and m["last_composition_count"] == 10 and m["last_at"] == 1000.0 and m["last_count"] == 0 and m0.get("last_composition_count", 0) == 0   # the full completion is today's exact write


def test_a_different_scope_is_due_while_the_same_scope_waits(w):
    arm(w); backlog(w); scope(w, ["upstream_watch"]); w.sv._hold(); w.sv.maintenance()
    assert not w.sv.maintenance_due()
    scope(w, ["oplearn_observe"]); assert w.sv.maintenance_due()          # a different scope falls back to the full fields: due
    scope(w, ["upstream_watch"]); assert not w.sv.maintenance_due()       # the same scope still waits
    scope(w, ["upstream_watch", "oplearn_observe"]); assert w.sv.maintenance_due()   # the exact list is the key
    scope(w, ["oplearn_observe"]); w.sv.maintenance()
    assert kv(w.store, SV.MAINT)["scoped"]["scope"] == ["oplearn_observe"] and not w.sv.maintenance_due()   # one scoped slot: the latest scope's counters
    scope(w, ["upstream_watch"]); assert w.sv.maintenance_due()


def test_a_yielded_scoped_cycle_consumes_nothing_and_stays_due(w):
    arm(w); backlog(w); scope(w, ["upstream_watch"]); w.sv._hold(); w.mp.setattr(w.sv, "_queue_waiting", lambda: True)
    rec = w.sv.maintenance()
    m = kv(w.store, SV.MAINT)
    assert rec["state"] == "YIELDED" and "scoped" not in m and m["n"] == 0 and w.sv.maintenance_due()


def test_a_failed_scoped_cycle_cannot_hot_loop(w):
    arm(w); backlog(w); scope(w, ["upstream_watch"])
    def boom(root, ctx, kinds): raise RuntimeError("unit exploded")
    w.mp.setattr(MT, "run_scoped_cycle", boom)
    assert w.sv.step() == "maintenance"
    rec = kv(w.store, "supervisor/maintenance/1")
    assert rec["state"] == "FAILED" and "unit exploded" in rec["error"] and kv(w.store, SV.MAINT)["scoped"]["scope"] == ["upstream_watch"]
    for _ in range(3): assert w.sv.step() == "idle"   # a failure counts as run (existing rule), against the scoped counters only
    assert kv(w.store, "supervisor/maintenance/2") is None


def test_the_full_path_write_is_exact_and_drops_any_scoped_slot(w):
    seed(w); w.sv._hold(); w.mp.setattr(CM, "run_cycle", lambda s, ctx: {}); w.mp.setattr(MT, "run_cycle", lambda root, ctx: {"decision": "full"})
    w.sv.maintenance()
    m = kv(w.store, SV.MAINT)
    assert set(m) == {"n", "last_at", "last_count", "last_composition_count"} and m["last_count"] == 8
