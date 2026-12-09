"""PA-08 / A5 engineering tests. ALL data are engineering-synthetic fixtures; they prove the lineage/ledger/comparison machinery and are NOT a
measured HIVE improver comparison (no real candidates were evaluated, no X3 isolation, no held-out evaluator)."""
import pytest

from hive import learning_lineage as L
from hive import learning_records as R
from hive.storage import Store

BASE = "manifest-incumbent-1"


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "s")


def counts(s):
    return (s.db.execute("SELECT COUNT(*) FROM kv").fetchone()[0], s.db.execute("SELECT COUNT(*) FROM events").fetchone()[0])


def improver(s, iid="imp-v0", version=1, parent=None, by="outside:alice", text=None):
    ref, sha = L.store_source(s, {"improver": iid, "text": text or f"outside-authored policy {iid}"})
    return L.register_improver(s, {"improver_id": iid, "version": version, "parent_improver_id": parent, "authored_by": by, "component": "experiment_selector", "source_ref": ref, "source_sha256": sha})


def cand(s, cid, imp="imp-v0", parents=(), base=BASE, cohort="cohort-A", target="skill", at=0.0, est=None, evidence=(), **kw):
    ref, sha = L.store_source(s, {"candidate": cid})
    return L.register_candidate(s, {"candidate_id": cid, "parent_candidate_ids": list(parents), "improver_id": imp, "base_manifest_id": base, "cohort_id": cohort, "change_target": target,
                                    "source_ref": ref, "source_sha256": sha, "evidence_refs": list(evidence), "resource_estimate": est or {}, "proposed_at": at, **kw})


def known(g=1.0, w=10.0, t=1000): return {"gpu_hours": g, "wall_s": w, "tokens": t}


def populate(s, imp, prefix, outcomes, base=BASE, cohort="cohort-A"):
    """outcomes: list of status; failed/aborted/rejected get reason codes and UNKNOWN resources for failed/aborted."""
    for i, st in enumerate(outcomes):
        cid = f"{prefix}{i}"
        cand(s, cid, imp=imp, base=base, cohort=cohort, at=float(i))
        res = None if st in ("failed", "aborted") else known(1.0 + i * 0.1)
        L.record_outcome(s, cid, st, reason_code={"failed": "failed:sandbox_error", "aborted": "aborted:budget", "rejected": "rejected:no_gain"}.get(st), resource=res,
                         score=None if st in ("failed", "aborted") else (0.6 if st == "accepted" else 0.3), resolved_at=float(i) + 5.0)


# ---------------------------------------------------------------- external-only improvers, no self-edit
def test_only_externally_authored_improvers(store):
    for bad in ("internal", "hive", "outside:", "", None, "self:edit"):
        with pytest.raises(R.RecordError): improver(store, "imp-bad", by=bad)
    imp = improver(store)
    assert imp["id"] == "imp-v0" and not imp["duplicate"]
    with pytest.raises(R.RecordError): improver(store, "imp-v1", version=2)                       # revision needs a parent
    with pytest.raises(L.LineageError): improver(store, "imp-v1", version=2, parent="imp-ghost")
    with pytest.raises(L.LineageError, match="external author"): improver(store, "imp-v1", version=2, parent="imp-v0", by="outside:bob")   # same family keeps its author
    with pytest.raises(L.LineageError, match="consecutive"): improver(store, "imp-v1", version=3, parent="imp-v0")
    with pytest.raises(L.LineageError, match="component"):
        ref, sha = L.store_source(store, {"other": 1})
        L.register_improver(store, {"improver_id": "imp-v1", "version": 2, "parent_improver_id": "imp-v0", "authored_by": "outside:alice", "component": "skill_extractor", "source_ref": ref, "source_sha256": sha})
    with pytest.raises(R.RecordError): improver(store, "imp-x", version=1, parent="imp-v0")                                # version 1 has no parent
    with pytest.raises(R.RecordError): improver(store, "imp-self", version=2, parent="imp-self")
    improver(store, "imp-v1", version=2, parent="imp-v0")
    assert R.get_record(store, "improver_revision", "imp-v1")["authored_by"] == "outside:alice"
    improver(store, "imp-bob", by="outside:bob")                                                                          # a different author starts a new family
    with pytest.raises(R.RecordError, match="component"): L.register_improver(store, {"improver_id": "imp-nocomp", "version": 1, "authored_by": "outside:eve", "source_ref": L.store_source(store, {"z": 1})[0], "source_sha256": L.store_source(store, {"z": 1})[1]})
    ref, sha = L.store_source(store, {"x": 1})
    with pytest.raises(R.RecordError): L.register_improver(store, {"improver_id": "imp-forged", "version": 1, "authored_by": "outside:eve", "source_ref": ref, "source_sha256": "a" * 64})  # ref != digest
    with pytest.raises(Exception): L.register_improver(store, {"improver_id": "imp-miss", "version": 1, "authored_by": "outside:eve", "source_ref": "artifacts/" + "b" * 64 + ".json", "source_sha256": "b" * 64})
    assert not hasattr(L, "edit_improver") and not hasattr(L, "promote")
    # candidates cannot target the improver, evaluator or supervisor, and internally generated candidate records are refused
    for t in ("improver", "self", "evaluator", "supervisor"):
        with pytest.raises(R.RecordError): cand(store, "c-" + t, target=t)
    R.put_record(store, "candidate", {"candidate_id": "c-int", "change_target": "skill", "generator": "internal", "base_manifest_id": BASE})
    with pytest.raises(L.LineageError, match="internally generated"): cand(store, "c-int")
    R.put_record(store, "candidate", {"candidate_id": "c-out", "change_target": "skill", "generator": "outside:alice", "base_manifest_id": BASE, "parent_ids": ["c-other"]})
    with pytest.raises(L.LineageError): cand(store, "c-out")                                       # parents differ from stored candidate
    with pytest.raises(R.RecordError): cand(store, "c-selfparent", parents=["c-selfparent"])


# ---------------------------------------------------------------- complete lineage including rejected candidates
def test_lineage_is_complete_and_keeps_rejected_branches(store):
    improver(store)
    ev_ref = store.put_artifact({"evidence": "held-out smoke receipt (synthetic)"})
    cand(store, "c1", at=0.0, est={"gpu_hours": 2.0}, evidence=[ev_ref])
    L.record_outcome(store, "c1", "rejected", reason_code="rejected:protected_regression", evidence_refs=[ev_ref], resource=known(2.5), resolved_at=3.0)
    cand(store, "c2", parents=["c1"], at=4.0)
    L.record_outcome(store, "c2", "failed", reason_code="failed:timeout", resolved_at=6.0)                 # resources unknown stay null
    cand(store, "c3", parents=["c2"], at=7.0)
    L.record_outcome(store, "c3", "accepted", resource=known(1.0), score=0.7, resolved_at=9.0)
    assert L.lineage_problems(store, "c3") == []
    anc = L.ancestry(store, "c3")
    assert anc["missing"] == [] and {a["candidate_id"]: a["status"] for a in anc["ancestors"]} == {"c2": "failed", "c1": "rejected"}
    c1 = R.get_record(store, "candidate_lineage", "c1")
    assert (c1["improver_id"], c1["base_manifest_id"], c1["evidence_refs"], c1["resource_estimate"]) == ("imp-v0", BASE, [ev_ref], {"gpu_hours": 2.0, "wall_s": None, "tokens": None})
    assert R.get_record(store, "candidate_outcome", "c2#outcome")["resource"] == {"gpu_hours": None, "wall_s": None, "tokens": None}
    cand(store, "cx")
    with pytest.raises(R.RecordError, match="reason code"): L.record_outcome(store, "cx", "rejected")
    with pytest.raises(L.LineageError): cand(store, "c9", parents=["nope"])
    with pytest.raises(L.LineageError): cand(store, "c9", imp="imp-ghost")
    with pytest.raises(L.LineageError): L.record_outcome(store, "ghost", "accepted")
    # audit catches a dangling evidence ref and a missing improver reference made outside the API
    dangling = "artifacts/" + "c" * 64 + ".json"
    with pytest.raises(L.LineageError, match="evidence"): cand(store, "c-dangling", evidence=[dangling])                        # refused at registration
    cand(store, "c1x")
    with pytest.raises(L.LineageError, match="evidence"): L.record_outcome(store, "c1x", "accepted", evidence_refs=[dangling])
    ref, sha = L.store_source(store, {"candidate": "c-bypass"})
    R.put_record(store, "candidate_lineage", {"candidate_id": "c-bypass", "improver_id": "imp-v0", "base_manifest_id": BASE, "change_target": "skill", "source_ref": ref, "source_sha256": sha, "evidence_refs": [dangling]})
    assert any("evidence" in p for p in L.lineage_problems(store, "c-bypass"))                                                  # the audit still catches a record written around the API
    with pytest.raises(L.LineageError, match="goal"): cand(store, "c-goal", goal_id="no-such-goal")
    assert L.lineage_problems(store, "ghost") == ["unknown candidate 'ghost'"]


def test_genome_link_reuses_existing_lineage_store(store):
    from hive import lineage as G
    improver(store)
    root = G.register(store, "p0 incumbent", [], {"class": "P0"}, "e" * 64, {"root": "P0"})
    child = G.register_metadata(store, {"hypothesis": "synthetic metadata candidate"}, [root], "e" * 64, {"source": "outside:alice"})
    cand(store, "cg", genome_hash=child)
    assert L.lineage_problems(store, "cg") == []
    cand(store, "cg-bad", genome_hash="d" * 64)
    assert any("d" * 64 in p for p in L.lineage_problems(store, "cg-bad"))


# ---------------------------------------------------------------- persistence, restart, idempotency
def test_idempotent_immutable_and_restart_safe(tmp_path, store):
    improver(store)
    populate(store, "imp-v0", "a", ["accepted", "rejected", "failed", "aborted", "inconclusive"])
    before, led = counts(store), L.improver_ledger(store, "imp-v0")
    assert cand(store, "a0", at=0.0)["duplicate"] is True and improver(store)["duplicate"] is True and counts(store) == before     # same body: duplicate
    with pytest.raises(R.RecordConflict): cand(store, "a0", at=99.0)                                                              # same id, new body
    with pytest.raises(R.RecordConflict): L.record_outcome(store, "a0", "rejected", reason_code="rejected:late_change")           # outcomes are final
    with pytest.raises(R.RecordConflict): improver(store, text="a different source under the same id")
    assert counts(store) == before
    store.db.close()
    s2 = Store(tmp_path / "s")
    assert L.improver_ledger(s2, "imp-v0") == led and counts(s2) == before and L.lineage_problems(s2, "a0") == []


# ---------------------------------------------------------------- ledger
def test_ledger_counts_resources_and_time_to_useful(store):
    improver(store)
    populate(store, "imp-v0", "a", ["accepted", "accepted", "rejected", "inconclusive", "failed", "aborted"])
    cand(store, "a-open", at=50.0)                                                      # proposed, no outcome yet
    led = L.improver_ledger(store, "imp-v0")
    assert led["proposed"] == 7 and (led["accepted"], led["rejected"], led["inconclusive"], led["failed"], led["aborted"], led["open"]) == (2, 1, 1, 1, 1, 1)
    assert led["measured_labelled"] == 4 and led["measured_trusted"] == 0 and led["measured"] == 0   # failed/aborted retained but not measured; labels alone are not trusted
    assert led["time_to_useful_change"] == [5.0, 5.0]
    g = led["resources"]["gpu_hours"]
    assert g["total"] is None and g["n_unknown"] == 2 and g["known_total"] == pytest.approx(1.0 + 1.1 + 1.2 + 1.3)   # unknown cost is never summed as 0
    empty = L.improver_ledger(store, "imp-none")
    assert empty["proposed"] == 0 and empty["measured"] == 0 and empty["resources"]["gpu_hours"]["total"] is None


# ---------------------------------------------------------------- matched comparison
def test_counts_only_below_ten_each(store):
    improver(store); improver(store, "imp-v1", version=2, parent="imp-v0")
    kw = dict(base_manifest_id=BASE, cohort_id="cohort-A", synthetic_fixture=True)
    r0 = L.compare_improvers(store, "imp-v0", "imp-v1", **kw)
    assert r0["status"] == "counts_only" and r0["claim"] is None and r0["promoted"] is False and r0["counts"]["imp-v0"]["proposed"] == 0     # zero descendants
    populate(store, "imp-v0", "a", ["accepted"] * 5 + ["rejected"] * 4 + ["failed"])           # 9 labelled measured
    populate(store, "imp-v1", "b", ["accepted"] * 10)                                           # 10 labelled measured
    r = L.compare_improvers(store, "imp-v0", "imp-v1", **kw)
    assert r["status"] == "counts_only" and "rates" not in r and r["claim"] is None and r["counts"]["imp-v0"]["measured_labelled"] == 9 and r["counts"]["imp-v1"]["measured_labelled"] == 10
    assert r["retained_failed_rejected_aborted"]["imp-v0"] == ["a5", "a6", "a7", "a8", "a9"] and r["counts"]["imp-v0"]["failed"] == 1   # failures stay visible
    populate(store, "imp-v0", "a2-", ["inconclusive"])                                          # 10th labelled measured descendant
    f = L.compare_improvers(store, "imp-v0", "imp-v1", **kw)
    assert f["status"] == "compared_synthetic_fixture" and f["claim"] is None and "NOT trusted" in f["label"] and f["evidence_mode"] == "synthetic_fixture_labels"
    # the same labels WITHOUT the fixture flag are not measured: counts only, and the reason says so
    d = L.compare_improvers(store, "imp-v0", "imp-v1", base_manifest_id=BASE, cohort_id="cohort-A")
    assert d["status"] == "counts_only" and d["claim"] is None and "TRUSTED" in d["reason"] and d["counts"]["imp-v1"]["measured_trusted"] == 0


def test_comparison_preconditions_and_floor_cannot_be_bypassed(store):
    improver(store); improver(store, "imp-v1", version=2, parent="imp-v0"); improver(store, "imp-bob", by="outside:bob")
    ref, sha = L.store_source(store, {"o": 1})
    L.register_improver(store, {"improver_id": "imp-other", "version": 1, "authored_by": "outside:cy", "component": "skill_extractor", "source_ref": ref, "source_sha256": sha})
    ok = dict(base_manifest_id=BASE, cohort_id="cohort-A")
    for floor in (0, 1, 9, -5, True, 10.0, "10", None):
        with pytest.raises(L.LineageError, match="min_measured"): L.compare_improvers(store, "imp-v0", "imp-v1", min_measured=floor, **ok)
    assert L.compare_improvers(store, "imp-v0", "imp-v1", min_measured=25, **ok)["min_measured"] == 25
    for bad in ({}, {"base_manifest_id": BASE}, {"cohort_id": "c"}, {"base_manifest_id": "", "cohort_id": "c"}, {"base_manifest_id": BASE, "cohort_id": "  "}, {"base_manifest_id": None, "cohort_id": None}):
        with pytest.raises((L.LineageError, TypeError)): L.compare_improvers(store, "imp-v0", "imp-v1", **bad)
    with pytest.raises(L.LineageError, match="itself"): L.compare_improvers(store, "imp-v0", "imp-v0", **ok)
    with pytest.raises(L.LineageError, match="registered"): L.compare_improvers(store, "imp-v0", "imp-ghost", **ok)
    with pytest.raises(L.LineageError, match="registered"): L.compare_improvers(store, "imp-v0", "", **ok)
    with pytest.raises(L.LineageError, match="components"): L.compare_improvers(store, "imp-v0", "imp-other", **ok)


def _registry(store):
    R.put_trust_registry(store, {"registry_id": "reg-1", "entries": [{"identity": "verifier-1", "roles": ["verifier"], "evaluator_revision": "eval-v1"}, {"identity": "reviewer-1", "roles": ["reviewer"], "evaluator_revision": "eval-v1"},
                                                              {"identity": "verifier-multi", "roles": ["verifier"], "evaluator_revision": "eval-v0"}, {"identity": "verifier-multi", "roles": ["verifier"], "evaluator_revision": "eval-v1"},
                                                              {"identity": "verifier-unpinned", "roles": ["verifier"]}]})
    R.put_record(store, "goal_contract", {"goal_id": "g1", "statement": "synthetic goal", "trust_registry_id": "reg-1"})


def trusted_outcomes(s, imp, prefix, statuses, actor="verifier-1", producer="worker-1", registry="reg-1", tamper=False, ev="eval-v1"):
    for i, st in enumerate(statuses):
        cid = f"{prefix}{i}"
        cand(s, cid, imp=imp, at=float(i), goal_id="g1")
        kw = dict(reason_code="rejected:no_gain" if st == "rejected" else None, resource=known(1.0), score=0.6 if st == "accepted" else 0.3, resolved_at=float(i) + 5.0, producer_id=producer)
        body = L.prepare_outcome(cid, st, **kw)
        digest = L.outcome_core_digest(L.prepare_outcome(cid, st, **{**kw, "score": 0.99})) if tamper else L.outcome_core_digest(body)
        R.put_verification_receipt(s, {"receipt_id": f"rcpt-{cid}", "receipt_kind": "verification", "subject_id": body["outcome_id"], "subject_sha256": digest, "verdict": "passed",
                                      "actor_id": actor, "producer_id": producer, "registry_id": registry, "evaluator_revision": ev})
        L.record_outcome(s, cid, st, verification_ref=f"rcpt-{cid}", **kw)


def test_accepted_label_needs_trusted_evidence_to_count(store):
    improver(store); improver(store, "imp-v1", version=2, parent="imp-v0"); _registry(store)
    trusted_outcomes(store, "imp-v0", "a", ["accepted"] * 2 + ["rejected"] * 8)
    trusted_outcomes(store, "imp-v1", "b", ["accepted"] * 10)
    assert L.outcome_trust_problems(store, "a0") == [] and L.improver_ledger(store, "imp-v1")["measured_trusted"] == 10
    # counterexamples: each leaves the outcome as a LABEL only (not measured), with a precise reason
    bad = {"forged_digest": dict(tamper=True, prefix="t1-"), "actor_is_producer": dict(actor="worker-1", prefix="t2-"), "actor_not_trusted": dict(actor="stranger", prefix="t3-"),
           "registry_unbound": dict(registry="reg-x", prefix="t4-")}
    want = {"forged_digest": "subject_mismatch", "actor_is_producer": "actor_is_producer", "actor_not_trusted": "actor_not_trusted", "registry_unbound": "registry_unbound"}
    for name, kw in bad.items():
        pre = kw.pop("prefix")
        trusted_outcomes(store, "imp-v0", pre, ["accepted"], **kw)
        assert want[name] in L.outcome_trust_problems(store, pre + "0"), name
    led = L.improver_ledger(store, "imp-v0")
    assert led["accepted"] >= 3 and led["accepted_trusted"] == 2                                                      # extra 'accepted' labels did not become measured accepts
    cand(store, "naked", imp="imp-v0", goal_id="g1"); L.record_outcome(store, "naked", "accepted", resource=known(), score=0.9, resolved_at=9.0)
    assert L.outcome_trust_problems(store, "naked") == ["no_verification_ref"] and L.outcome_trust_problems(store, "ghost") == ["unknown_candidate"]
    r = L.compare_improvers(store, "imp-v0", "imp-v1", base_manifest_id=BASE, cohort_id="cohort-A")
    assert r["status"] == "compared" and r["evidence_mode"] == "trusted_receipts_only" and r["promoted"] is False
    assert r["rates"]["imp-v0"]["yield"] == pytest.approx(2 / L.improver_ledger(store, "imp-v0")["proposed"]) and r["claim"] == "b_higher_yield"             # untrusted labels never lift a yield, but stay in the denominator
    with pytest.raises(R.RecordError, match="producing identity"): L.prepare_outcome("naked2", "accepted", verification_ref="rcpt-x")


def test_matched_comparison_keeps_failures_and_excludes_unmatched(store):
    improver(store); improver(store, "imp-v1", version=2, parent="imp-v0")
    populate(store, "imp-v0", "a", ["accepted"] * 2 + ["rejected"] * 6 + ["inconclusive"] * 2 + ["failed"] * 2 + ["aborted"] * 2)          # 14 proposed, 10 measured
    populate(store, "imp-v1", "b", ["accepted"] * 10 + ["rejected", "inconclusive"])                                                         # 12 proposed, 12 measured
    populate(store, "imp-v1", "off", ["accepted"] * 5, base="manifest-other")                                                               # different incumbent: not matched
    r = L.compare_improvers(store, "imp-v0", "imp-v1", base_manifest_id=BASE, cohort_id="cohort-A", synthetic_fixture=True)
    assert r["status"] == "compared_synthetic_fixture" and r["promoted"] is False
    assert r["counts"]["imp-v0"]["proposed"] == 14 and r["counts"]["imp-v1"]["proposed"] == 12
    assert r["rates"]["imp-v0"]["yield"] == pytest.approx(2 / 14)                              # failed/aborted stay in the denominator (not 2/10)
    assert r["rates"]["imp-v1"]["yield"] == pytest.approx(10 / 12)
    assert r["excluded_unmatched"]["imp-v1"] == [f"off{i}" for i in range(5)] and r["excluded_unmatched"]["imp-v0"] == []
    assert len(r["retained_failed_rejected_aborted"]["imp-v0"]) == 10 and r["retained_failed_rejected_aborted"]["imp-v1"] == ["b10"]
    assert r["rates"]["imp-v0"]["resources"]["gpu_hours"]["total"] is None                      # unknown costs (failed/aborted) -> null total
    assert r["rates"]["imp-v1"]["mean_score"] == pytest.approx((10 * 0.6 + 2 * 0.3) / 12) and r["rates"]["imp-v0"]["mean_score"] == pytest.approx((2 * 0.6 + 8 * 0.3) / 10)
    assert r["verdict"] == "separated_descriptive" and r["claim"] is None and r["fixture_leader"] == "b_higher_yield"   # fixture labels never become a claim
    with pytest.raises(Exception): L.compare_improvers(store, "imp-v0", "imp-v1", base_manifest_id=BASE)   # cohort is mandatory


def test_similar_improvers_stay_inconclusive(store):
    improver(store); improver(store, "imp-v1", version=2, parent="imp-v0")
    populate(store, "imp-v0", "a", ["accepted"] * 4 + ["rejected"] * 8)
    populate(store, "imp-v1", "b", ["accepted"] * 5 + ["rejected"] * 7)
    r = L.compare_improvers(store, "imp-v0", "imp-v1", base_manifest_id=BASE, cohort_id="cohort-A", synthetic_fixture=True)
    assert r["status"] == "compared_synthetic_fixture" and r["verdict"] == "inconclusive" and r["claim"] is None and r["fixture_leader"] is None


# ---------------------------------------------------------------- contained organizational fixtures
SPEC = {"alpha": {"skills": ["parse", "plan"], "cost_gpu_h": 2.0, "base": 0.8}, "beta": {"skills": ["parse"], "cost_gpu_h": 1.0, "base": 0.6},
        "gamma": {"skills": ["plan"], "cost_gpu_h": None, "base": 0.7}}
TASKS = [{"id": f"t{i:02d}", "skill": "parse" if i % 2 else "plan"} for i in range(12)]


def test_org_policy_fixtures_deterministic_and_matched():
    rows = {p: L.run_org_policy(p, TASKS, SPEC, seed=4) for p in L.POLICIES}
    assert rows == {p: L.run_org_policy(p, TASKS, SPEC, seed=4) for p in L.POLICIES}
    assert all(len(r) == 12 for r in rows.values())
    ra = rows["resource_aware"]
    assert {r["assignee"] for r in ra} <= {"alpha", "beta"} and all(r["assignee"] != "gamma" for r in ra)   # unknown-cost specialist never auto-picked
    assert {r["assignee"] for r in rows["static_team"]} == {"alpha", "beta", "gamma"}
    no_skill = L.run_org_policy("resource_aware", [{"id": "x", "skill": "weld"}], SPEC, seed=1)
    assert no_skill == [{"task_id": "x", "assignee": None, "status": "unassigned", "cost_gpu_h": None}]
    with pytest.raises(L.LineageError): L.run_org_policy("freestyle", TASKS, SPEC, 1)


def test_org_comparison_claims_need_measured_known_costs(store):
    def mk(passed, cost, n=12, unassigned=0):
        rows = [{"task_id": f"t{i:02d}", "assignee": "alpha", "status": "passed" if i < passed else "failed", "cost_gpu_h": cost / n} for i in range(n)]
        for i in range(unassigned): rows[-1 - i] = {"task_id": f"t{n - 1 - i:02d}", "assignee": None, "status": "unassigned", "cost_gpu_h": None}
        return rows
    ok = L.compare_org(store, "org-1", {"resource_aware": mk(10, 6.0), "static_team": mk(8, 9.0)})
    assert ok["claim"] == "resource_aware_dominates_static_team" and ok["metrics"]["static_team"]["pass_rate"] == pytest.approx(8 / 12)
    assert R.get_record(store, "org_comparison", "org-1")["scope"].startswith("synthetic fixture")
    assert L.compare_org(store, "org-1", {"resource_aware": mk(10, 6.0), "static_team": mk(8, 9.0)})["duplicate"] is True
    with pytest.raises(R.RecordConflict): L.compare_org(store, "org-1", {"resource_aware": mk(9, 6.0), "static_team": mk(8, 9.0)})
    # better pass rate but worse cost: tradeoff, no superiority claim
    assert L.compare_org(store, "org-2", {"a": mk(11, 12.0), "b": mk(8, 6.0)})["claim"] is None
    # unknown cost (here via an unknown-cost assignee) -> cost null -> no claim
    unk = mk(10, 6.0); unk[0]["cost_gpu_h"] = None
    r = L.compare_org(store, "org-3", {"a": unk, "b": mk(8, 9.0)})
    assert r["claim"] is None and r["metrics"]["a"]["cost_gpu_h"] is None
    # too few tasks, constraint violation, and unassigned tasks counted as non-passes
    assert L.compare_org(store, "org-4", {"a": mk(5, 3.0, n=5), "b": mk(3, 4.0, n=5)})["claim"] is None
    assert L.compare_org(store, "org-5", {"a": mk(10, 6.0), "b": mk(8, 9.0)}, max_task_cost=0.4)["claim"] is None      # a's 0.5/task breaks the cap; b's 0.75 does too
    un = L.compare_org(store, "org-6", {"a": mk(12, 6.0, unassigned=3), "b": mk(8, 9.0)})
    assert un["metrics"]["a"]["unassigned"] == 3 and un["metrics"]["a"]["pass_rate"] == pytest.approx(9 / 12)
    with pytest.raises(L.LineageError, match="identical task sets"): L.compare_org(store, "org-7", {"a": mk(10, 6.0), "b": mk(8, 9.0, n=11)})
    # end-to-end through the fixtures: whatever the numbers, a claim only appears if the metrics justify it
    fx = {p: L.run_org_policy(p, TASKS, SPEC, 4) for p in ("static_team", "resource_aware")}
    res = L.compare_org(store, "org-fx", fx)
    m = res["metrics"]
    if res["claim"]: assert m["static_team"]["cost_gpu_h"] is not None and m["resource_aware"]["cost_gpu_h"] is not None
    assert m["static_team"]["cost_gpu_h"] is None                  # static round-robin reaches the unknown-cost specialist: cost stays null, not 0


def test_org_inputs_counterexamples(store):
    row = lambda tid, st="passed", cost=0.5: {"task_id": tid, "assignee": "alpha", "status": st, "cost_gpu_h": cost}
    good = [row(f"t{i:02d}") for i in range(12)]
    dup12 = [row("same") for _ in range(12)]                                  # 12 rows, ONE task: must not clear the 10-task floor
    bad = {"empty rows": {"a": [], "b": good}, "dup ids": {"a": dup12, "b": dup12}, "one policy": {"a": good}, "not a dict": [good, good], "empty id": {"a": [row("")] + good[1:], "b": good},
           "non-str id": {"a": [row(5)] + good[1:], "b": good}, "missing id": {"a": [{"status": "passed", "cost_gpu_h": 1}] + good[1:], "b": good},
           "negative cost": {"a": [row("t00", cost=-1.0)] + good[1:], "b": good}, "nan cost": {"a": [row("t00", cost=float("nan"))] + good[1:], "b": good},
           "inf cost": {"a": [row("t00", cost=float("inf"))] + good[1:], "b": good}, "bool cost": {"a": [row("t00", cost=True)] + good[1:], "b": good},
           "bad status": {"a": [row("t00", st="won")] + good[1:], "b": good}, "unassigned with cost": {"a": [row("t00", st="unassigned", cost=1.0)] + good[1:], "b": good}}
    for name, rows in bad.items():
        with pytest.raises(L.LineageError): L.compare_org(store, "org-bad", rows)
    for cap in (-1.0, float("nan"), float("inf"), True, "3"):
        with pytest.raises(L.LineageError): L.compare_org(store, "org-bad", {"a": good, "b": good}, max_task_cost=cap)
    assert R.get_record(store, "org_comparison", "org-bad") is None                      # nothing stored for refused inputs
    assert L.compare_org(store, "org-zero-cost", {"a": [row(f"t{i:02d}", cost=0.0) for i in range(12)], "b": good})["metrics"]["a"]["cost_gpu_h"] == 0.0   # zero cost is legal here (no division)
    spec = {"alpha": {"skills": ["parse"], "cost_gpu_h": 1.0, "base": 0.8}}
    tasks = [{"id": f"t{i}", "skill": "parse"} for i in range(3)]
    for bad_spec in ({}, None, {"x": {"skills": "parse", "cost_gpu_h": 1.0, "base": 0.5}}, {"x": {"skills": [], "cost_gpu_h": -1.0, "base": 0.5}}, {"x": {"skills": [], "cost_gpu_h": float("nan"), "base": 0.5}},
                     {"x": {"skills": [], "cost_gpu_h": 1.0, "base": 1.5}}, {"x": {"skills": [], "cost_gpu_h": 1.0, "base": True}}):
        with pytest.raises(L.LineageError): L.run_org_policy("static_team", tasks, bad_spec, 1)                      # {} used to ZeroDivisionError
    for bad_tasks in ([], None, [{"id": "t", "skill": "parse"}, {"id": "t", "skill": "parse"}], [{"id": "", "skill": "parse"}], [{"id": "t"}], ["t"]):
        with pytest.raises(L.LineageError): L.run_org_policy("static_team", bad_tasks, spec, 1)
    assert len(L.run_org_policy("static_team", tasks, spec, 1)) == 3


def test_trusted_requires_receipt_evaluator_revision_matching_registry(store):
    improver(store); _registry(store)
    cases = {"ok": dict(), "ok_second_entry": dict(actor="verifier-multi"),                                       # positive: actor has several revisions, one matches
             "receipt_missing": dict(ev=None), "mismatched": dict(ev="eval-v2"), "unknown_to_registry": dict(ev="never-registered"),
             "registry_entry_unpinned": dict(actor="verifier-unpinned"), "unpinned_actor_null_receipt": dict(actor="verifier-unpinned", ev=None)}
    want = {"ok": [], "ok_second_entry": [], "receipt_missing": ["evaluator_revision_missing"], "mismatched": ["evaluator_revision"],
            "unknown_to_registry": ["evaluator_revision"], "registry_entry_unpinned": ["evaluator_revision"], "unpinned_actor_null_receipt": ["evaluator_revision_missing"]}
    for i, (name, kw) in enumerate(cases.items()):
        trusted_outcomes(store, "imp-v0", f"r{i}-", ["accepted"], **kw)
        assert L.outcome_trust_problems(store, f"r{i}-0") == want[name], name
    led = L.improver_ledger(store, "imp-v0")
    assert led["proposed"] == 7 and led["accepted"] == 7 and led["accepted_trusted"] == 2 and led["measured_trusted"] == 2 and led["measured_labelled"] == 7   # (an empty-string revision is refused by the PA-02 schema); only the two matching revisions count
    # an untrusted revision keeps the comparison counts-only even with enough labelled outcomes
    improver(store, "imp-v1", version=2, parent="imp-v0")
    trusted_outcomes(store, "imp-v0", "m", ["accepted"] * 10, ev="eval-v9"); trusted_outcomes(store, "imp-v1", "n", ["accepted"] * 10, ev="eval-v9")
    r = L.compare_improvers(store, "imp-v0", "imp-v1", base_manifest_id=BASE, cohort_id="cohort-A")
    assert r["status"] == "counts_only" and r["claim"] is None and r["counts"]["imp-v1"]["measured_trusted"] == 0 and r["counts"]["imp-v1"]["measured_labelled"] == 10
    trusted_outcomes(store, "imp-v0", "p", ["accepted"] * 10); trusted_outcomes(store, "imp-v1", "q", ["accepted"] * 10)
    assert L.compare_improvers(store, "imp-v0", "imp-v1", base_manifest_id=BASE, cohort_id="cohort-A")["status"] == "compared"
