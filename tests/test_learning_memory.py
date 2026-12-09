"""PA-04 A2 delta memory + F4 fixture. Synthetic engineering tests on owned temporary stores only; no model calls."""
import json
from datetime import date, timedelta

import pytest

from hive import learning_memory as L
from hive.storage import Fenced, Store


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s")
    yield s
    s.close()


@pytest.fixture
def mem(store):
    return L.DeltaMemory(store, clock=lambda: 1000.0)


def ep(store, n, date, key="k", value="v", origin="observed", **kw):
    return L.put_episode(store, episode_id=f"e{n}", date=date, text=f"{key}={value}", origin=origin,
                         claims=[{"key": key, "value": value, **kw}])


def rec(store, n, key="k", value="v", date="2026-01-01", origin="observed", **kw):
    return dict(key=key, statement=f"{key} is {value}", value=value, valid_from=date, origin=origin,
                source_episode_ids=[ep(store, n, date, key, value, "counterfactual" if origin == "synthetic" else "observed")], **kw)


def events(store):
    return len(store.events_after(L.JOB, 0, 1 << 20))


def artifact_files(store):
    return {p.name: p.read_bytes() for p in store.artifacts.glob("*.json")}


# ---- T-A2-01 delta ops only, no whole-store rewrite ---------------------------------------------------------
def test_t_a2_01_consolidation_emits_deltas_only(store, mem):
    spec = L.f4_spec()
    refs = L.f4_episodes(store, spec)
    first = mem.consolidate("p0", refs[:100])
    assert set(first["kinds"]) <= set(L.OPS) and {"ADD", "UPDATE"} <= set(first["kinds"])
    assert events(store) == first["emitted"] == mem.seq
    before = artifact_files(store)
    lineage_before = mem.lineage()
    second = mem.consolidate("p1", refs)
    after = artifact_files(store)
    assert all(after[k] == v for k, v in before.items()), "an existing artifact was rewritten"
    assert mem.lineage()[: len(lineage_before)] == lineage_before, "history prefix changed"
    assert mem.seq == first["emitted"] + second["emitted"]
    assert len(after) - len(before) >= second["emitted"]
    # monolithic rewrite / marker ops are not accepted from callers
    for bad in ({"op": "REWRITE", "records": []}, {"op": "SNAPSHOT"}, {"op": "ROLLBACK"}, "ADD"):
        with pytest.raises(L.MemoryDeltaError):
            mem.apply([bad], pass_id="x")


# ---- T-A2-02 collapse test over 10 passes ----------------------------------------------------------------------
def test_t_a2_02_collapse_ten_passes_meets_floor_and_control_fails(tmp_path):
    out = L.collapse_test(tmp_path / "collapse", passes=10)
    assert out["floor"] == {"records": 175, "active": 50, "answerable_recall": 0.95, "abstention_accuracy": 1.0}
    assert len(out["rows"]) == 11 and out["floor_met"] and out["unchanged_after_first"]
    assert all(r["emitted"] == 0 for r in out["rows"][1:]), "a no-new-evidence pass emitted ops"
    assert {(r["records"], r["active"], r["seq"]) for r in out["rows"]} == {(175, 50, out["rows"][0]["seq"])}
    (tmp_path / "collapse_report.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    control = L.rewrite_control(passes=10)
    assert control["floor_met"] is False and control["rows"][0]["records"] < 175, "the floor cannot detect a collapse"


def test_f4_fixture_shape_and_pin():
    s = L.f4_spec()
    assert s["sha256"] == L.F4_SPEC_SHA256 and L.f4_spec()["sha256"] == s["sha256"]
    assert len(s["facts"]) == 50 and {len(f["versions"]) - 1 for f in s["facts"]} == {2, 3}
    assert sum(len(f["versions"]) for f in s["facts"]) == L.F4_COLLAPSE_FLOOR["records"]
    kinds = {}
    for q in s["questions"]:
        kinds[q["type"]] = kinds.get(q["type"], 0) + 1
    assert kinds == {k: 20 for k in ("extraction", "multisession", "temporal", "update", "abstention")}
    for f in s["facts"]:
        d = [v["date"] for v in f["versions"]]
        assert d == sorted(set(d)) and all(a["value"] != b["value"] for a, b in zip(f["versions"], f["versions"][1:]))


# ---- T-A2-03 time-valid answers ----------------------------------------------------------------------------------
def test_t_a2_03_dated_updates_return_value_valid_at_time(store, mem):
    spec = L.f4_spec()
    mem.consolidate("p0", L.f4_episodes(store, spec))
    f = spec["facts"][1]   # owner: initial + 3 updates
    v = f["versions"]
    for i, x in enumerate(v):
        assert mem.answer(f["key"], x["date"])["value"] == x["value"]
        nxt = v[i + 1]["date"] if i + 1 < len(v) else "2027-01-01"
        day_before = str(date.fromisoformat(nxt) - timedelta(days=1))
        assert mem.answer(f["key"], day_before)["value"] == x["value"]
    assert mem.answer(f["key"])["value"] == v[-1]["value"]
    old = mem.answer(f["key"], v[0]["date"])
    assert old["superseded_by"] and old["status"] == "answer"
    mid = [r for r in mem.records() if r["key"] == f["key"]]
    assert [r["status"] for r in sorted(mid, key=lambda r: r["valid_from"])] == ["superseded"] * 3 + ["active"]


def test_update_links_old_and_new_and_preserves_old(store, mem):
    a = rec(store, 1, value="berlin", date="2026-01-01")
    mem.apply([L.add(**a)], pass_id="p")
    old_id = L.make_record(**a)["fact_id"]
    b = rec(store, 2, value="paris", date="2026-03-01")
    mem.apply([L.update(old_id, **b)], pass_id="p2")
    rs = {r["fact_id"]: r for r in mem.records()}
    new_id = L.make_record(**b)["fact_id"]
    assert rs[old_id]["superseded_by"] == new_id and rs[old_id]["value"] == "berlin" and rs[new_id]["supersedes"] == old_id
    with pytest.raises(L.MemoryDeltaError):   # an update must be later and supersede a live record
        mem.apply([L.update(new_id, **rec(store, 3, value="rome", date="2026-02-01"))], pass_id="p3")
    with pytest.raises(L.MemoryDeltaError):
        mem.apply([L.update(old_id, **rec(store, 4, value="rome", date="2026-05-01"))], pass_id="p4")


def test_merge_and_retire(store, mem):
    a = rec(store, 1, value="x", date="2026-01-01")
    b = rec(store, 2, value="x", date="2026-02-01")
    mem.apply([L.add(**a), L.add(**b)], pass_id="p")
    ids = sorted(r["fact_id"] for r in mem.records())
    merged = dict(key="k", statement="k is x", value="x", valid_from="2026-01-01", origin="observed",
                  source_episode_ids=sorted(a["source_episode_ids"] + b["source_episode_ids"]), fact_id="m1")
    mem.apply([L.merge(ids, **merged)], pass_id="m")
    st = {r["status"] for r in mem.records()}
    assert st == {"active", "merged"} and len(mem.records(status="active")) == 1
    assert mem.answer("k", "2026-01-15")["value"] == "x"
    with pytest.raises(L.MemoryDeltaError):   # a changed value is an UPDATE, not a MERGE
        c = rec(store, 3, value="y", date="2026-03-01")
        mem.apply([L.add(**c)], pass_id="c")
        d = mem.records(status="active")
        mem.apply([L.merge([r["fact_id"] for r in d], **dict(merged, value="y", fact_id="m2"))], pass_id="m2")
    active = [r for r in mem.records(status="active") if r["value"] == "x"][0]
    gone = ep(store, 9, "2026-04-01", retract=True)
    mem.apply([L.retire(active["fact_id"], at="2026-04-01", source_episode_ids=[gone])], pass_id="r")
    assert mem.answer("k", "2026-01-15")["value"] == "x"   # history before retirement is still answerable


# ---- T-A2-04 abstention -----------------------------------------------------------------------------------------
def test_t_a2_04_unanswerable_questions_abstain(store, mem):
    spec = L.f4_spec()
    mem.consolidate("p0", L.f4_episodes(store, spec))
    ab = [q for q in spec["questions"] if q["type"] == "abstention"]
    assert len(ab) == 20
    for q in ab:
        a = mem.answer(q["keys"][0], q["at"])
        assert a["status"] == "abstain" and a["value"] is None and a["reason"] in ("no_memory", "not_yet_known")
    r = mem.records(status="active")[0]
    gone = ep(store, 99, "2027-06-01", key=r["key"], retract=True)
    mem.apply([L.retire(r["fact_id"], at="2027-06-01", source_episode_ids=[gone])], pass_id="r")
    got = mem.answer(r["key"], "2027-07-01")
    assert got["status"] == "abstain" and got["reason"] == "retired" and got["value"] is None
    assert mem.answer(r["key"], "2026-12-31")["status"] == "answer"   # before retirement it was still valid


def test_contradiction_resolution(store, mem):
    obs = rec(store, 1, key="c", value="a", date="2026-02-01")
    der = rec(store, 2, key="c", value="b", date="2026-02-01", origin="derived")
    mem.apply([L.add(**obs), L.add(**der)], pass_id="p")
    got = mem.answer("c", "2026-03-01")
    assert got["value"] == "a" and got["resolution"] == "origin_precedence"   # observed beats derived
    later = rec(store, 3, key="c", value="z", date="2026-04-01")
    mem.apply([L.add(**later)], pass_id="q")
    assert mem.answer("c", "2026-05-01")["value"] == "z" and mem.answer("c", "2026-03-01")["value"] == "a"
    t1, t2 = rec(store, 4, key="t", value="a", date="2026-01-01"), rec(store, 5, key="t", value="b", date="2026-01-01")
    mem.apply([L.add(**t1), L.add(**t2)], pass_id="t")
    got = mem.answer("t", "2026-01-02")
    assert got["status"] == "abstain" and got["reason"] == "conflict" and len(got["candidates"]) == 2


# ---- T-A2-05 evidence links --------------------------------------------------------------------------------------
def test_t_a2_05_every_active_record_links_to_existing_evidence(store, mem):
    mem.consolidate("p0", L.f4_episodes(store, L.f4_spec()))
    active = mem.records(status="active")
    assert len(active) == 50
    for r in active:
        assert r["source_episode_ids"]
        for ref in r["source_episode_ids"]:
            assert store.read_artifact(ref)["schema"] == L.SCHEMA_EP
    assert mem.verify()["ok"]


@pytest.mark.parametrize("bad", ["artifacts/" + "0" * 64 + ".json", "nope", None, "events"])
def test_missing_or_bogus_evidence_is_refused(store, mem, bad):
    r = rec(store, 1)
    r["source_episode_ids"] = [bad]
    with pytest.raises(L.MemoryDeltaError):
        mem.apply([L.add(**r)], pass_id="p")
    assert mem.seq == 0 and events(store) == 0


def test_non_episode_artifact_is_not_evidence(store, mem):
    r = rec(store, 1)
    r["source_episode_ids"] = [store.put_artifact({"hello": "world"})]
    with pytest.raises(L.MemoryDeltaError):
        mem.apply([L.add(**r)], pass_id="p")


# ---- T-A2-06 snapshot and rollback -------------------------------------------------------------------------------
def test_t_a2_06_rollback_restores_prior_snapshot_without_erasing_lineage(tmp_path):
    root = tmp_path / "rb"
    store = Store(root)
    mem = L.DeltaMemory(store)
    spec = L.f4_spec()
    refs = L.f4_episodes(store, spec)
    mem.consolidate("p0", refs[:80])
    snap = mem.snapshot("before-more")
    digest, n_before = mem.state_digest(), len(mem.records())
    mem.consolidate("p1", refs)
    assert mem.state_digest() != digest and len(mem.records()) > n_before
    lineage_full = mem.lineage()
    abandoned = [o["record_ref"] for o in lineage_full if o["record_ref"] and o["pass_id"] == "p1"]
    mem.rollback(snap)
    assert mem.state_digest() == digest and len(mem.records()) == n_before
    lin = mem.lineage()
    assert lin[: len(lineage_full)] == lineage_full and lin[-1]["kind"] == "ROLLBACK" and len(lin) == len(lineage_full) + 1
    assert all(store.read_artifact(r)["schema"] == L.SCHEMA_REC for r in abandoned), "abandoned records must stay readable"
    assert mem.verify()["ok"]
    mem.consolidate("p2", refs)   # forward again after rollback (new pass id)
    assert len(mem.records()) == 175
    store.close()
    store = Store(root)           # restart: state is the fold of the chain, nothing in memory
    again = L.DeltaMemory(store)
    assert len(again.records()) == 175 and again.verify()["ok"]
    with pytest.raises(L.MemoryDeltaError):
        again.rollback("no-such-snapshot")
    store.close()


# ---- T-A2-07 synthetic is never returned as observed -----------------------------------------------------------
def test_t_a2_07_synthetic_never_returned_as_observed(store, mem):
    real = rec(store, 1, key="s", value="real", date="2026-01-01")
    mem.apply([L.add(**real)], pass_id="p")
    dream = rec(store, 2, key="s", value="dreamed", date="2026-06-01", origin="synthetic")
    mem.apply([L.add(**dream)], pass_id="q")
    assert mem.answer("s")["value"] == "real" and mem.answer("s")["observed"] is True
    assert all(r["origin"] != "synthetic" for r in mem.records())
    got = mem.answer("s", include_synthetic=True)
    assert got["value"] == "dreamed" and got["origin"] == "synthetic" and got["observed"] is False
    only = rec(store, 3, key="only-dream", value="x", origin="synthetic")
    mem.apply([L.add(**only)], pass_id="r")
    assert mem.answer("only-dream")["status"] == "abstain"
    assert [r["observed"] for r in mem.records(include_synthetic=True) if r["origin"] == "synthetic"] == [False, False]


def test_synthetic_evidence_cannot_back_an_observed_record(store, mem):
    dream_ep = ep(store, 1, "2026-01-01", origin="counterfactual")
    real_ep = ep(store, 2, "2026-01-01")
    base = dict(key="k", statement="s", value="v", valid_from="2026-01-01")
    for origin, srcs in (("observed", [dream_ep]), ("derived", [real_ep, dream_ep]), ("synthetic", [real_ep])):
        with pytest.raises(L.MemoryDeltaError):
            mem.apply([L.add(**base, origin=origin, source_episode_ids=srcs)], pass_id="p")
    mem.apply([L.add(**base, origin="synthetic", source_episode_ids=[dream_ep])], pass_id="p")


def test_consolidation_keeps_synthetic_episodes_synthetic(store, mem):
    obs = ep(store, 1, "2026-01-01", key="k", value="real")
    dream = ep(store, 2, "2026-02-01", key="k", value="dreamed", origin="simulated")
    rep = mem.consolidate("p", [obs, dream])
    assert rep["kinds"] == ["ADD", "ADD"]   # the dream does not supersede the observed fact
    assert mem.answer("k", "2026-03-01")["value"] == "real"
    assert mem.answer("k", "2026-03-01", include_synthetic=True)["origin"] == "synthetic"


# ---- malformed delta rollback, provenance, tamper, races, restart -----------------------------------------------
def test_malformed_delta_leaves_store_untouched(store, mem):
    good = rec(store, 1)
    mem.apply([L.add(**good)], pass_id="p")
    digest, n_ev, files = mem.state_digest(), events(store), artifact_files(store)
    bad = rec(store, 2, key="j", value="v")
    bad["valid_from"] = "not-a-date"
    nan_op = L.add(**rec(store, 5, key="nan"))
    nan_op["record"]["value"] = float("nan")
    forged = L.add(**rec(store, 6, key="x"))
    forged["record"]["superseded_by"] = "f-other"
    for batch in ([L.add(**rec(store, 3, key="ok")), L.add(**bad)],
                  [L.add(**rec(store, 4, key="ok2")), {"op": "UPDATE", "target": "missing", "record": {}}],
                  [nan_op],
                  [forged]):
        files = artifact_files(store)
        with pytest.raises(L.MemoryDeltaError):
            mem.apply(batch, pass_id="bad")
        assert mem.state_digest() == digest and events(store) == n_ev and mem.seq == 1
        assert set(artifact_files(store)) - set(files) <= set()   # rejected before any record/op write
    assert mem.verify()["ok"]


def test_failure_during_write_rolls_back_tip_and_events(store, mem):
    mem.apply([L.add(**rec(store, 1))], pass_id="p")
    digest, n_ev, tip = mem.state_digest(), events(store), store.get(L.TIP)
    real, calls = store.commit_in_txn, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("disk went away")
        return real(*a, **k)
    store.commit_in_txn = flaky
    with pytest.raises(OSError):
        mem.apply([L.add(**rec(store, 2, key="a")), L.add(**rec(store, 3, key="b")), L.add(**rec(store, 4, key="c"))], pass_id="q")
    store.commit_in_txn = real
    assert store.get(L.TIP) == tip and events(store) == n_ev and mem.state_digest() == digest and mem.verify()["ok"]
    assert store.get("event/mem:q:" + L._plan(L.add(**rec(store, 2, key="a")))["op_id"]) is None


def test_provenance_and_idempotent_resume(store, mem):
    a = rec(store, 1)
    ops = [L.add(**a)]
    first = mem.apply(ops, pass_id="p1")
    again = mem.apply(ops, pass_id="p1")        # duplicate delivery of the same committed pass
    assert first["seq"] == again["seq"] == 1 and again["duplicates"] == 1 and again["applied"] == []
    assert events(store) == 1
    lin = mem.lineage()[0]
    op = store.read_artifact(lin["ref"])
    assert op["pass_id"] == "p1" and op["prev"] is None and op["record_ref"] and op["ts"] == 1000.0
    assert store.read_artifact(op["record_ref"])["source_episode_ids"] == a["source_episode_ids"]
    env = store.events_after(L.JOB, 0)[0]["envelope"]
    assert env["evidence_ref"] == lin["ref"] and env["event_type"] == "memory.add"


def test_resumed_consolidation_after_crash_equals_uninterrupted(tmp_path):
    spec = L.f4_spec()
    a, b = Store(tmp_path / "a"), Store(tmp_path / "b")
    ma, mb = L.DeltaMemory(a), L.DeltaMemory(b)
    ra, rb = L.f4_episodes(a, spec), L.f4_episodes(b, spec)
    with pytest.raises(RuntimeError):
        ma.consolidate("p", ra, batch_size=20, _crash_after=3)
    assert 0 < ma.seq < 175
    a.close()
    a = Store(tmp_path / "a")   # restart
    ma = L.DeltaMemory(a)
    rep = ma.consolidate("p", ra, batch_size=20)
    mb.consolidate("p", rb)
    assert ma.state_digest() == mb.state_digest() and len(ma.records()) == 175 and ma.seq == mb.seq == 175
    assert rep["emitted"] == 175 - 60 and ma.verify()["ok"]
    a.close(); b.close()


def test_revision_race_is_fenced(tmp_path):
    root = tmp_path / "race"
    sa, sb = Store(root), Store(root)
    a, b = L.DeltaMemory(sa), L.DeltaMemory(sb)
    a.apply([L.add(**rec(sa, 1, key="a"))], pass_id="p")
    seen = a.seq
    b.apply([L.add(**rec(sb, 2, key="b"))], pass_id="q")        # another writer moves the chain
    with pytest.raises(Fenced):
        a.apply([L.add(**rec(sa, 3, key="c"))], pass_id="r", expected_seq=seen)
    assert a.seq == 2 and {r["key"] for r in a.records()} == {"a", "b"}
    a.apply([L.add(**rec(sa, 3, key="c"))], pass_id="r", expected_seq=a.seq)
    assert {r["key"] for r in b.records()} == {"a", "b", "c"}
    # consolidate refreshes against the moved chain instead of clobbering it
    e = ep(sa, 9, "2026-05-01", key="d", value="1")
    assert a.consolidate("s", [e])["emitted"] == 1 and b.verify()["ok"]
    sa.close(); sb.close()


def test_hash_tampering_is_detected_and_fails_closed(tmp_path):
    root = tmp_path / "tamper"
    store = Store(root)
    mem = L.DeltaMemory(store)
    mem.consolidate("p", L.f4_episodes(store, L.f4_spec())[:30])
    assert mem.verify()["ok"]
    victim = mem.lineage()[5]["record_ref"]
    (store.root / victim).write_bytes(b'{"schema":"hive-memory-record-v1","forged":true}')
    report = mem.verify()
    assert not report["ok"] and "mismatch" in report["errors"][0]
    store.close()
    fresh = L.DeltaMemory(Store(root))
    with pytest.raises(L.MemoryIntegrityError):
        fresh.answer("svc-01/region")
    fresh.store.close()


def test_evidence_tampering_and_tip_rewind_are_detected(tmp_path):
    root = tmp_path / "t2"
    store = Store(root)
    mem = L.DeltaMemory(store)
    refs = L.f4_episodes(store, L.f4_spec())[:12]
    mem.consolidate("p", refs)
    tip = store.get(L.TIP)
    mem.consolidate("q", L.f4_episodes(store, L.f4_spec())[:20])
    store.set(L.TIP, tip)   # rewind attack on the mutable pointer, outside apply
    rep = L.DeltaMemory(store).verify()
    assert not rep["ok"] and any("tip record disagrees" in e for e in rep["errors"])
    store.set(L.TIP, {**tip, "seq": tip["seq"] + 1})
    assert not L.DeltaMemory(store).verify()["ok"]
    store.set(L.TIP, tip)
    (store.root / refs[2]).write_bytes(b'{"schema":"hive-memory-episode-v1"}')   # head of svc-01/region
    assert any("mismatch" in e for e in L.DeltaMemory(store).verify()["errors"])
    store.close()


# ---- M0..M3 comparison (fixture status only) -------------------------------------------------------------------
def test_m0_m3_comparison_reports_actual_counts(tmp_path):
    out = L.run_comparison(tmp_path / "cmp", budgets=(None, 10))
    assert out["model_calls"] == 0 and out["actual_usage"] is None and "not general learning" in out["scope"]
    assert out["facts"] == 50 and out["questions"] == 100 and out["spec_sha256"] == L.F4_SPEC_SHA256
    r = {(x["condition"], x["budget_tokens"]): x for x in out["results"]}
    assert len(r) == 8
    # matched: same questions everywhere
    assert {x["questions"] for x in r.values()} == {100}
    m0, m1, m2, m3 = (r[(c, None)] for c in ("M0", "M1", "M2", "M3"))
    assert m0["stored"]["records"] == 0 and m0["answerable_recall"] == 0.0 and m0["abstention_accuracy"] == 1.0
    assert (m1["stored"]["records"], m2["stored"]["records"], m3["stored"]["records"], m3["stored"]["active"]) == (175, 50, 175, 50)
    assert m3["correct"] == 100 and m1["correct"] == 100 and m2["correct"] < 100 and m2["by_type"]["update"]["correct"] == 20
    assert m3["active_prompt_tokens_mean"] < m1["active_prompt_tokens_mean"]
    assert m2["false_answers"] > 0 and m3["false_answers"] == 0
    t1, t3 = r[("M1", 10)], r[("M3", 10)]   # tight matched token budget: unpruned newest-first context loses history
    assert t3["correct"] == 100 and t1["correct"] < t3["correct"]
    assert t3["active_prompt_tokens_max"] <= 20 and t1["active_prompt_tokens_max"] <= 20   # budget is per retrieval; multisession asks two
    (tmp_path / "f4_comparison_report.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
