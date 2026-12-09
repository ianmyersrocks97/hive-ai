"""P09 lane F: runtime-owned operational source-improvement loop. Controlled fixtures in tmp stores: source-job records are written directly (no model, no repository, no
network); selection comparisons use the real selection_pipeline. Nothing here is natural-task evidence and nothing is promoted."""
import hashlib
import sqlite3
import threading

import pytest

from hive import maintenance as M
from hive import operational_learning as OL
from hive import resource_leases as RL
from hive import selection_pipeline as SP
from hive import source_workflow as SW
from hive import lineage as L
from hive.operator_runtime import Refused
from hive.storage import Store

REQ = {"id": "oplearn-fixture", "revision": "r1"}
EVAL = "indep-eval"
FREE = {"queue_waiting": lambda: False}
EFFECT = {"statement": "the failed step no longer fails", "measure": "independent whole-result comparison"}


def contract(objective="repair the failing step", files=("src/a.py",), repo="C:/nonexistent-fixture-repo"):
    return {"schema": SW.SCHEMA, "objective": objective, "source_group": "fixture", "repository": {"path": repo, "revision": "abc1234"}, "allowed_files": list(files),
            "regions": [{"discover": True, "max_windows": 1, "max_lines": 10}], "checks": [{"name": "unit", "argv": ["python", "-V"], "timeout_s": 30}]}


def mark(root, jid, state, err=None, attempts=0, **extra):
    s = Store(root)
    try:
        def f(j):
            j["state"], j["attempts"] = state, attempts
            if state == "FAILED":
                j["outcome"], j["blocker"], j["steps"] = "FAILED", {"kind": "failed", "reason": err, "items": []}, {"prepare": {"state": "FAILED", "error": err}}
            j.update(extra)
        SW._mut(s, jid, f)
    finally:
        s.close()


def failed(root, tag="a", err="FileNotFoundError: path too long"):
    jid = SW.submit(root, contract(objective="observed " + tag))["job_id"]
    mark(root, jid, "FAILED", err)
    return jid


@pytest.fixture
def evaluator(tmp_path):
    p = tmp_path / "evaluator.py"
    p.write_text("def check(x): return x\n")
    return p


def acc(evaluator, **kw):
    return {"evaluator_identity": EVAL, "evaluator_sha256": hashlib.sha256(evaluator.read_bytes()).hexdigest(), "requirement": REQ, "evaluator_path": str(evaluator), **kw}


def hyp(root, evaluator, jid, **kw):
    d = dict(family="fam", defect="step fails before any proposal", evidence={"job_id": jid, "expect": {"state": "FAILED", "attempts": 0, "reason_contains": "FileNotFoundError"}},
             contract=contract(), acceptance=acc(evaluator), expected_effect=EFFECT, author="builder")
    d.update(kw)
    return OL.register(root, **d)


def state(root, hid):
    s = Store(root)
    try:
        return s.get(OL.STATE + hid)
    finally:
        s.close()


def jobs_with(root, objective):
    s = Store(root)
    try:
        return [i for i in s.get(SW.IDX, []) if s.read_artifact(s.get(SW.JOB + i)["contract_ref"])["objective"] == objective]
    finally:
        s.close()


@pytest.fixture
def root(tmp_path):
    return tmp_path / "store"


@pytest.fixture
def submits(monkeypatch):
    calls, real = [], SW.submit
    monkeypatch.setattr(SW, "submit", lambda *a, **k: ((calls.append(k["intent_id"]) if k.get("intent_id") else None), real(*a, **k))[1])  # only the runtime's own (intent-keyed) submissions
    return calls


# ---------------------------------------------------------------- registration
def test_registration_validates_retained_evidence_and_is_idempotent(root, evaluator):
    jid = failed(root)
    with pytest.raises(Refused, match="does not show"):
        hyp(root, evaluator, jid, evidence={"job_id": jid, "expect": {"state": "FAILED", "attempts": 3}})
    with pytest.raises(Refused, match="no retained source job"):
        hyp(root, evaluator, "sj-000000000000")
    with pytest.raises(Refused, match="expect"):
        hyp(root, evaluator, jid, evidence={"job_id": jid, "expect": {}})
    a = hyp(root, evaluator, jid)
    assert a["created"] and a["revision"] == 1 and hyp(root, evaluator, jid) == dict(a, created=False)
    with pytest.raises(Refused, match="must supersede"):  # the family exists: a different contract on the same evidence is not a free second hypothesis
        hyp(root, evaluator, jid, contract=contract("repair differently"))
    with pytest.raises(Refused, match="NO_NEW_EVIDENCE"):
        hyp(root, evaluator, jid, contract=contract("repair differently"), supersedes=a["hid"])
    assert len(OL.status(root)["hypotheses"]) == 1


def test_registration_refuses_author_certifiable_or_held_acceptance(root, evaluator, tmp_path):
    jid = failed(root)
    with pytest.raises(Refused, match="independent"):
        hyp(root, evaluator, jid, acceptance=acc(evaluator, evaluator_identity="Builder"))
    repo = tmp_path / "repo"; (repo / "checks").mkdir(parents=True); chk = repo / "checks" / "accept.py"; chk.write_text("x\n")
    with pytest.raises(Refused, match="may edit"):
        hyp(root, evaluator, jid, contract=contract(files=("checks/accept.py",), repo=str(repo)), acceptance=acc(chk))
    with pytest.raises(Refused, match="held evaluator"):
        hyp(root, evaluator, jid, contract=contract(files=("evaluation-reservation/x.py",)))
    with pytest.raises(Refused, match="invalid source contract"):
        hyp(root, evaluator, jid, contract={"schema": "nope"})
    assert OL.status(root)["hypotheses"] == []


def test_tampered_registration_is_never_submitted(root, evaluator, submits):
    jid = failed(root)
    h = hyp(root, evaluator, jid)["hid"]
    s = Store(root); rec = s.get(OL.HYP + h); rec["expected_effect"] = {"statement": "weaker", "measure": "none"}; s.set(OL.HYP + h, rec); s.close()
    r = OL.tick(root, FREE)
    assert state(root, h)["state"] == "REGISTRATION_TAMPERED" and r["did_work"] and submits == []
    assert [u for u in OL.units(root) if u["kind"] == "oplearn_submit"] == []  # a final state generates no further submit


def test_changed_retained_evidence_refuses_before_submit(root, evaluator, submits):
    jid = failed(root)
    h = hyp(root, evaluator, jid)["hid"]
    mark(root, jid, "FAILED", "FileNotFoundError: a different path")
    OL.tick(root, FREE)
    assert state(root, h)["state"] == "EVIDENCE_REFUSED" and submits == []


# ---------------------------------------------------------------- observe / dedupe / diagnose once
def test_repeat_defect_is_coalesced_and_diagnosed_once(root, evaluator, monkeypatch):
    for t in "abc":
        failed(root, t)
    diag = []
    monkeypatch.setattr(OL, "_diagnose", lambda o, n, real=OL._diagnose: (diag.append(o["job_id"]), real(o, n))[1])
    r = OL.tick(root, FREE)
    st = OL.status(root)["observations"]
    assert r["kind"] == "oplearn_observe" and len(st) == 1 and st[0]["count"] == 3 and st[0]["layer"] == "code" and diag == [st[0]["first_job"]]
    assert OL.tick(root, FREE) is None and len(diag) == 1  # nothing new: no unit, no reanalysis
    failed(root, "d")  # the same signature again later: counted, never re-diagnosed
    OL.tick(root, FREE)
    assert OL.status(root)["observations"][0]["count"] == 4 and len(diag) == 1
    failed(root, "e", err="TimeoutError: other defect")  # a different signature is a new observation
    OL.tick(root, FREE)
    assert len(OL.status(root)["observations"]) == 2


def test_candidate_job_is_background_and_one_per_hypothesis(root, evaluator, submits):
    h = hyp(root, evaluator, failed(root))["hid"]
    r = OL.tick(root, FREE)
    st = state(root, h)
    assert r["kind"] == "oplearn_submit" and st["state"] == "SUBMITTED" and submits == ["oplearn:" + h] and st["background"] is True
    assert len(jobs_with(root, "repair the failing step")) == 1
    for _ in range(3):  # repeated cycles: observe the failed evidence job once, then idle; never resubmit
        r = OL.tick(root, FREE)
        assert r is None or r["kind"] == "oplearn_observe"
    assert submits == ["oplearn:" + h]


def test_preexisting_identical_job_is_not_adopted(root, evaluator, submits):
    jid = failed(root)
    SW.submit(root, contract())  # somebody else already queued the exact candidate contract
    h = hyp(root, evaluator, jid)["hid"]
    OL.tick(root, FREE)
    assert state(root, h)["state"] == "OWNERSHIP_CONFLICT" and submits == []


# ---------------------------------------------------------------- concurrency / interruption / foreground
def test_concurrent_submit_makes_one_job(root, evaluator, submits):
    h = hyp(root, evaluator, failed(root))["hid"]
    gate, out = threading.Barrier(4), []
    def go():
        gate.wait()
        out.append(OL._do_submit(root, h, FREE))
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]; [t.join(60) for t in ts]
    assert len(out) == 4 and not any(t.is_alive() for t in ts)
    assert len(jobs_with(root, "repair the failing step")) == 1 and state(root, h)["state"] == "SUBMITTED"
    assert {i for i in submits} == {"oplearn:" + h}


def test_interrupted_submit_resumes_without_duplicates(root, evaluator, monkeypatch):
    h = hyp(root, evaluator, failed(root))["hid"]
    real = SW.submit
    class Died(BaseException):  # a killed process, not an error the unit can quarantine
        pass
    def boom(*a, **k):
        raise Died("process died inside submit")
    monkeypatch.setattr(SW, "submit", boom)
    with pytest.raises(Died):
        OL.tick(root, FREE)
    st = state(root, h)
    assert st["state"] == "SUBMITTING" and st["expected_job_id"] and jobs_with(root, "repair the failing step") == []
    monkeypatch.setattr(SW, "submit", real)
    real(root, contract(), intent_id="oplearn:" + h)  # the dead process had in fact created the job before it died
    r = OL.tick(root, FREE)
    st = state(root, h)
    assert r["kind"] == "oplearn_submit" and st["state"] == "SUBMITTED" and st["job_id"] == st["expected_job_id"] and len(jobs_with(root, "repair the failing step")) == 1


def test_foreground_pause_and_resource_rules_skip_without_writing(root, evaluator, submits, monkeypatch):
    from hive import supervisor as SV
    h = hyp(root, evaluator, failed(root))["hid"]
    assert OL.tick(root, {"queue_waiting": lambda: True}) == {"yielded": True}
    s = Store(root); s.set(SV.CTL, {"pause": True}); s.close()
    assert OL.tick(root) == {"yielded": True}  # default ctx honours the supervisor pause control
    s = Store(root); s.set(SV.CTL, {}); s.close()
    real, real_units = RL.eligible, OL.units
    monkeypatch.setattr(RL, "eligible", lambda *a, **k: (False, "another lease is live (rf-1): local workload slots occupied"))
    monkeypatch.setattr(OL, "units", lambda r, observe=True: [{"tier": 1, "kind": "oplearn_submit", "id": h, "need": (0, 0, 30), "category": "maintenance"}])  # a unit that does need a lease is still gated
    r = OL.tick(root, FREE)
    assert r["status"] == "LOCAL_RESOURCE_LIMIT" and state(root, h)["state"] == "REGISTERED" and submits == []
    monkeypatch.setattr(OL, "units", real_units)
    monkeypatch.setattr(RL, "eligible", lambda *a, **k: (False, "occupied"))  # the real submit unit needs none: a live/UNKNOWN lease never blocks queueing
    assert all(not any(u["need"]) for u in OL.units(root))
    monkeypatch.setattr(RL, "eligible", real)
    ask = iter([False, True, True, True])  # foreground work arrives right after the claim
    monkeypatch.setattr(SW, "submit", lambda *a, **k: pytest.fail("must not submit"))
    r = OL.run_unit(root, {"kind": "oplearn_submit", "id": h}, {"queue_waiting": lambda: next(ask)})
    assert r.get("yielded") and state(root, h)["state"] == "SUBMITTING"


def test_a_runnable_candidate_job_makes_the_standalone_cycle_yield(root, evaluator):
    hyp(root, evaluator, failed(root))
    OL.tick(root, FREE)  # submitted: the QUEUED source job now belongs to the ordinary supervisor
    assert OL.tick(root) == {"yielded": True}


# ---------------------------------------------------------------- maintenance integration
def test_maintenance_runs_the_units_one_per_cycle(root, evaluator, submits):
    h = hyp(root, evaluator, failed(root))["hid"]
    assert any(u["kind"] == "oplearn_submit" for u in M._skill_units(root, FREE))
    assert M.learning_status(root, FREE)["status"] == "READY"
    r = M.learning_unit(root, FREE)  # the real hook: resource gate -> run_unit
    assert r["kind"] == "oplearn_submit" and r["did_work"] and state(root, h)["state"] == "SUBMITTED"
    assert M.learning_unit(root, {"queue_waiting": lambda: True}) is None  # a waiting foreground job yields the learning unit
    r2 = M.learning_unit(root, FREE)  # next cycle: nothing for the hypothesis (job not finished); the failed evidence job is observed instead
    assert r2["kind"] == "oplearn_observe"


def test_broken_records_surface_without_stopping_other_units(root, evaluator, monkeypatch):
    monkeypatch.setattr(OL, "units", lambda r: (_ for _ in ()).throw(OSError("unreadable")))
    u = [x for x in M._skill_units(root, FREE) if x["kind"] == "oplearn_unavailable"]
    assert u and "OSError" in u[0]["error"]
    assert M.learning_unit(root, FREE)["status"] == "NEEDS_INPUT"


# ---------------------------------------------------------------- candidate result, retention, successors
def submitted(root, evaluator, **kw):
    h = hyp(root, evaluator, failed(root), **kw)["hid"]
    OL.tick(root, FREE)
    OL._do_observe(root, "observe", FREE)  # the failed evidence job is observed once; later cycles are idle
    return h, state(root, h)["job_id"]


def test_failed_candidate_is_retained_and_a_successor_needs_new_evidence(root, evaluator):
    h, job = submitted(root, evaluator)
    mark(root, job, "FAILED", "RuntimeError: patch did not apply", attempts=2)
    r = OL.tick(root, FREE)
    st = state(root, h)
    assert r["kind"] == "oplearn_watch" and st["state"] == "CANDIDATE_FAILED" and st["retained"] and st["job_evidence"]["reason"].startswith("RuntimeError")
    assert OL.tick(root, FREE) is None  # the candidate's own failure is the hypothesis's evidence, not a new observation
    s = Store(root); assert s.get(SW.JOB + job)["state"] == "FAILED"; s.close()
    ev = {"job_id": job, "expect": {"state": "FAILED", "attempts": 2, "reason_contains": "patch did not apply"}}
    succ = hyp(root, evaluator, failed(root, "a"), contract=contract("repair with a narrower change"), evidence=ev, supersedes=h)
    assert succ["created"] and succ["revision"] == 2
    old, new = state(root, h), state(root, succ["hid"])
    assert old["state"] == "SUPERSEDED" and old["superseded_by"] == succ["hid"] and [x["state"] for x in old["history"]][:3] == ["REGISTERED", "SUBMITTING", "SUBMITTED"]
    assert new["state"] == "REGISTERED"
    assert hyp(root, evaluator, failed(root, "a"), contract=contract("repair with a narrower change"), evidence=ev, supersedes=h)["created"] is False
    with pytest.raises(Refused, match="NO_NEW_EVIDENCE"):  # a third try on evidence the family already used
        hyp(root, evaluator, failed(root, "a"), contract=contract("yet another"), evidence=ev, supersedes=succ["hid"])


def deliver(root, job, changed=("src/a.py",)):
    s = Store(root)
    try:
        ev = s.put_artifact({"kind": "source_evidence", "job_id": job, "changed_files": list(changed), "checks": [{"name": "unit", "status": "PASS"}]})
        man = s.put_artifact({"kind": "source_delivery_manifest", "job_id": job, "files": {"change.patch": "x"}})
    finally:
        s.close()
    mark(root, job, "DELIVERED", steps={"deliver": {"state": "DONE", "receipt": {"evidence_ref": ev, "manifest_ref": man, "patch_sha256": "p" * 64}}})
    return ev, man


def test_delivery_self_receipts_never_certify_and_checker_edits_fail(root, evaluator, tmp_path):
    h, job = submitted(root, evaluator)
    deliver(root, job)
    OL.tick(root, FREE)
    st = state(root, h)
    assert st["state"] == "AWAITING_COMPARISON" and st["delivery"]["author_receipts"]["certify_acceptance"] is False and st["delivery"]["author_receipts"]["checks"][0]["status"] == "PASS"
    # a candidate that edits the acceptance checker is a failed candidate, whatever its own checks say
    repo = tmp_path / "repo"; (repo / "checks").mkdir(parents=True); chk = repo / "checks" / "accept.py"; chk.write_text("x\n")
    h2 = hyp(root, evaluator, failed(root, "b"), family="fam2", contract=contract("fam2 repair", files=("src/a.py",), repo=str(repo)), acceptance=acc(chk))["hid"]
    OL.tick(root, FREE)
    j2 = state(root, h2)["job_id"]
    deliver(root, j2, changed=("src/a.py", "checks/accept.py"))
    OL.tick(root, FREE)
    assert state(root, h2)["state"] == "CANDIDATE_FAILED" and "acceptance checker" in state(root, h2)["history"][-1]["detail"]


# ---------------------------------------------------------------- independent comparison (real selection_pipeline)
def out_of(s, name, case):
    return s.put_artifact({"out": name, "case": case, "stage_zip_sha256": hashlib.sha256((name + case).encode()).hexdigest()})


def cand(s, name, author, extra=(), src=()):
    return SP.register_candidate(s, kind="artifact_method", requirement=REQ, candidate_ref=s.put_artifact({"method": name}), output_refs=[out_of(s, name, k) for k in ("e1", "e2", "r1")] + list(extra),
                                 method_lineage=["method:" + name], source_refs=["src:x", *src], applicability={"preconditions": [name + " precondition"]}, predictions=[{"claim": name + " improves"}], author=author)


CASES = [{"case_id": "e1", "group": "g1", "split": "evaluation", "refs": ["in:e1"]}, {"case_id": "e2", "group": "g2", "split": "evaluation", "refs": ["in:e2"]},
         {"case_id": "r1", "group": "g3", "split": "retention", "refs": ["in:r1"]}]


def compare(root, evaluator, delivered, identity=EVAL, with_candidate=True, incumbent=True, sha=None, src=(), path=True):
    s = Store(root)
    try:
        inc = cand(s, "incumbent", "worker-b")
        mine = cand(s, "patched", "worker-a", extra=delivered, src=src) if with_candidate else cand(s, "other", "worker-a")
        ev = {"identity": identity, "version": "1", "sha256": sha or hashlib.sha256(evaluator.read_bytes()).hexdigest(), **({"path": str(evaluator)} if path else {})}
        cid = SP.freeze(s, requirement=REQ, candidates=[inc, mine], incumbent=inc if incumbent else None, evaluator=ev, cases=CASES, operating_conditions={"machine": "fixture"},
                        retention={"holder": identity, "case_ids": ["r1"]}, output_type="code", author="coordinator")
        return s.root, cid, inc, mine, ev
    finally:
        s.close()


def ingest(root, cid, ev, plan):
    s = Store(root)
    try:
        for (c, case), v in plan.items():
            out = out_of(s, s.read_artifact(L.metadata_of(s, c)["candidate_ref"])["method"], case)
            rcp = s.put_artifact({"kind": "external_checker_receipt", "evaluator_sha256": ev["sha256"], "candidate": c, "case_id": case, "output_sha256": out[len("artifacts/"):-len(".json")], "verdict": v})
            chk = SP.make_check(s, comparison=cid, candidate=c, case_id=case, output_ref=out, evaluator_sha256=ev["sha256"], checker=ev["identity"], independence_key="k", scope="whole_result",
                                output_type="code", verdict=v, receipt_refs=[rcp])
            SP.ingest(s, cid, {"comparison": cid, "frozen_ref": SP.frozen(s, cid)[1], "candidate": c, "case_id": case, "attempt": 1, "evaluator": {k: ev[k] for k in ("identity", "version", "sha256")},
                               "status": "COMPLETED", "output_ref": out, "check_refs": [chk], "effort": {"calls": 1, "wall_s": 0.5}})
    finally:
        s.close()


def delivered_world(root, evaluator):
    h, job = submitted(root, evaluator)
    ev, man = deliver(root, job)
    OL.tick(root, FREE)
    assert state(root, h)["state"] == "AWAITING_COMPARISON"
    return h, [ev, man]


def test_comparison_must_be_independent_exact_and_frozen_at_registration(root, evaluator, tmp_path):
    h, refs = delivered_world(root, evaluator)
    _, c1, *_ = compare(root, evaluator, refs, with_candidate=False)
    with pytest.raises(Refused, match="exactly one candidate"):
        OL.attach_comparison(root, h, c1)
    _, c2, *_ = compare(root, evaluator, refs, incumbent=False)
    with pytest.raises(Refused, match="incumbent"):
        OL.attach_comparison(root, h, c2)
    other = tmp_path / "other-evaluator.py"; other.write_text("def check(x): return 0\n")
    _, c3, *_ = compare(root, other, refs)
    with pytest.raises(Refused, match="not the one frozen at registration"):
        OL.attach_comparison(root, h, c3)
    _, c4, *_ = compare(root, evaluator, refs, identity="builder")  # the hypothesis author as evaluator (freeze only checks candidate authors)
    with pytest.raises(Refused, match="not the one frozen|author or a producer"):
        OL.attach_comparison(root, h, c4)
    assert state(root, h)["state"] == "AWAITING_COMPARISON"
    _, cid, inc, mine, ev = compare(root, evaluator, refs)
    assert OL.attach_comparison(root, h, cid)["candidate"] == mine
    with pytest.raises(Refused, match="only a delivered"):
        OL.attach_comparison(root, h, cid)


def test_evaluation_waits_records_nonpromotion_and_never_activates(root, evaluator, monkeypatch):
    h, refs = delivered_world(root, evaluator)
    _, cid, inc, mine, ev = compare(root, evaluator, refs)
    OL.attach_comparison(root, h, cid)
    calls = []
    monkeypatch.setattr(SP, "activate", lambda *a, **k: pytest.fail("the runtime never activates"))
    monkeypatch.setattr(SP, "decide", lambda *a, **k: pytest.fail("the runtime never decides"))
    real = SP.evaluate
    monkeypatch.setattr(SP, "evaluate", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    r = OL.tick(root, FREE)
    st = state(root, h)
    assert r["kind"] == "oplearn_evaluate" and st["state"] == "AWAITING_EVALUATION" and st["unknown"] > 0 and st["promoted"] is False and len(calls) == 1
    assert [u for u in OL.units(root) if u["kind"] == "oplearn_evaluate"] == [] and OL.tick(root, FREE) is None and len(calls) == 1  # unchanged evidence: no reanalysis
    ingest(root, cid, ev, {(mine, "e1"): "PASS", (mine, "e2"): "PASS", (mine, "r1"): "PASS", (inc, "e1"): "FAIL", (inc, "e2"): "FAIL", (inc, "r1"): "PASS"})
    r = OL.tick(root, FREE)
    st = state(root, h)
    assert r["kind"] == "oplearn_evaluate" and st["state"] == "SELECTED_AWAITING_ACTIVATION" and st["promoted"] is False and len(calls) == 2
    res = Store(root); rec = res.read_artifact(st["result_ref"]); res.close()
    assert rec["promoted"] is False and rec["candidate"] == mine and rec["independent_dataset_holdout"] is True and rec["evidence_class"] == "natural"
    assert OL.tick(root, FREE) is None


def test_losing_candidate_is_a_retained_nonpromotion(root, evaluator):
    h, refs = delivered_world(root, evaluator)
    _, cid, inc, mine, ev = compare(root, evaluator, refs)
    OL.attach_comparison(root, h, cid)
    ingest(root, cid, ev, {(mine, "e1"): "FAIL", (mine, "e2"): "FAIL", (mine, "r1"): "PASS", (inc, "e1"): "PASS", (inc, "e2"): "PASS", (inc, "r1"): "PASS"})
    OL.tick(root, FREE)
    st = state(root, h)
    assert st["state"] == "NONPROMOTED" and st["decision"] == "KEEP_INCUMBENT" and st["promoted"] is False and "successor" in st["next"]


# ================================================================ P09 independent-review fixes (B1-B4, S1-S6) + the supervisor seam
OLD = "2000-01-01T00:00:00+00:00"
LATER = "2999-01-01T00:00:00+00:00"
STALE = {"state": "FAILED"}


def proposed(root, jid, err, calls=3):
    """A job that really made `calls` model proposals but, like every real source job, has attempts == 0 (source_workflow never writes it)."""
    mark(root, jid, "FAILED", err, steps={f"propose#{i}": {"state": "DONE"} for i in range(1, calls + 1)}, usage={"in": 1, "out": 1, "active_s": 1.0, "calls": calls})


def another(root, evaluator, tag, **kw):
    """A second independent family with its own failed evidence job and its own contract."""
    jid = failed(root, tag, err=kw.pop("err", "FileNotFoundError: path too long"))
    return hyp(root, evaluator, jid, family="fam-" + tag, contract=contract("repair " + tag), evidence={"job_id": jid, "expect": STALE}, **kw)["hid"]


def test_b1_counts_proposals_and_never_merges_unrelated_runtime_errors(root, evaluator):
    zero = failed(root, "zero", err="RuntimeError: preparation never ran")
    b = failed(root, "b", err="x"); proposed(root, b, "RuntimeError: no verified change after 3 attempts")
    c = failed(root, "c", err="x"); proposed(root, c, "RuntimeError: no verified change after 5 attempts")  # same defect, other digits
    d = failed(root, "d", err="x"); proposed(root, d, "RuntimeError: behaviour evidence failed")  # unrelated RuntimeError
    OL.tick(root, FREE)
    by = {o["first_job"]: o for o in OL.status(root)["observations"]}
    assert set(by) == {zero, b, d} and by[b]["count"] == 2 and by[d]["count"] == 1 and by[zero]["count"] == 1
    assert by[zero]["layer"] == "code" and by[b]["layer"] == "procedure" and by[d]["layer"] == "procedure"  # attempts was 0 for all four: the proposals say otherwise
    assert len({o["signature"] for o in by.values()}) == 3


def test_b1_observed_stays_byte_compatible_so_registered_evidence_hashes_hold(root, evaluator):
    b = failed(root, "b", err="x"); proposed(root, b, "RuntimeError: no verified change after 3 attempts")
    s = Store(root)
    try:
        o = OL._observed(s, b)
        assert o == {"job_id": b, "state": "FAILED", "outcome": "FAILED", "attempts": 0, "blocker_kind": "failed", "failed_step": None, "reason_class": "RuntimeError",
                     "reason": "RuntimeError: no verified change after 3 attempts", "contract_ref": o["contract_ref"], "steps": {"propose#1": "DONE", "propose#2": "DONE", "propose#3": "DONE"}}
    finally:
        s.close()
    h = hyp(root, evaluator, b, evidence={"job_id": b, "expect": {"state": "FAILED", "attempts": 0}})["hid"]  # the registered kind of expectation still validates
    s = Store(root)
    try:
        rec = s.get(OL.HYP + h)
        assert rec["diagnosis"]["layer"] == "procedure" and rec["evidence_sha256"] == OL._sha(OL._json(rec["evidence"]["observed"]))
    finally:
        s.close()


def test_b2_poisoned_records_are_quarantined_and_other_units_progress(root, evaluator, submits):
    h1 = another(root, evaluator, "one")
    h2 = another(root, evaluator, "two")
    s = Store(root); s.set(OL.STATE + h1, "garbage"); s.close()
    seen = []
    for _ in range(2):  # never raises, whichever unit is first
        seen.append(OL.tick(root, FREE, observe=False))
    assert state(root, h1)["state"] == "RUNTIME_REFUSED" and "garbage" in state(root, h1)["corrupt_state"]
    assert state(root, h2)["state"] == "SUBMITTED" and submits == ["oplearn:" + h2]
    assert OL.tick(root, FREE, observe=False) is None  # the quarantined record schedules nothing further
    assert [r["state"] for r in OL.status(root)["hypotheses"] if r["hid"] == h1] == ["RUNTIME_REFUSED"]


def test_b2_a_raising_submit_is_refused_retained_and_others_continue(root, evaluator, monkeypatch):
    h1, h2 = another(root, evaluator, "one"), another(root, evaluator, "two")
    real = SW.submit
    def selective(r, c, **k):
        if k.get("intent_id") == "oplearn:" + h1:
            raise RuntimeError("submitted sj-x but claimed sj-y")
        return real(r, c, **k)
    monkeypatch.setattr(SW, "submit", selective)
    out = [OL.tick(root, FREE, observe=False) for _ in range(2)]
    assert all(o and o["did_work"] for o in out)
    st = state(root, h1)
    assert st["state"] == "RUNTIME_REFUSED" and "RuntimeError" in st["history"][-1]["detail"] and st["next"]
    assert state(root, h2)["state"] == "SUBMITTED"
    assert OL.status(root)["hypotheses"][0]["runtime_error"].startswith("RuntimeError")
    assert "RUNTIME_REFUSED" in OL.FINAL  # a refused head may be superseded


def test_b2_storage_error_is_retained_without_an_invented_retry_budget(root, evaluator, monkeypatch):
    h = hyp(root, evaluator, failed(root))["hid"]
    monkeypatch.setattr(SW, "submit", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    r = OL.tick(root, FREE, observe=False)
    assert r["did_work"] and state(root, h)["state"] == "RUNTIME_REFUSED"
    assert "database is locked" in state(root, h)["history"][-1]["detail"]
    assert OL.tick(root, FREE, observe=False) is None


def test_b2_watch_and_evaluate_refuse_tampering_without_raising(root, evaluator):
    h, job = submitted(root, evaluator)
    mark(root, job, "FAILED", "RuntimeError: x")
    s = Store(root); rec = s.get(OL.HYP + h); rec["expected_effect"] = {"statement": "weaker", "measure": "none"}; s.set(OL.HYP + h, rec); s.close()
    assert OL.tick(root, FREE, observe=False)["did_work"] and state(root, h)["state"] == "REGISTRATION_TAMPERED"
    root2 = root.parent / "store2"
    h2, refs = delivered_world(root2, evaluator)
    _, cid, *_ = compare(root2, evaluator, refs)
    OL.attach_comparison(root2, h2, cid)
    s = Store(root2); rec = s.get(OL.HYP + h2); rec["defect"] = "edited"; s.set(OL.HYP + h2, rec); s.close()
    assert OL.tick(root2, FREE, observe=False)["did_work"] and state(root2, h2)["state"] == "REGISTRATION_TAMPERED"


def test_b2_malformed_delivery_evidence_is_a_retained_candidate_failure(root, evaluator):
    h, job = submitted(root, evaluator)
    s = Store(root); ev, man = s.put_artifact({"kind": "no changed_files here"}), s.put_artifact({"kind": "m"}); s.close()
    mark(root, job, "DELIVERED", steps={"deliver": {"state": "DONE", "receipt": {"evidence_ref": ev, "manifest_ref": man}}})
    r = OL.tick(root, FREE, observe=False)
    assert r["did_work"] and state(root, h)["state"] == "CANDIDATE_FAILED" and "malformed" in state(root, h)["history"][-1]["detail"]


def test_b2_a_malformed_failed_job_cannot_starve_observation(root, evaluator, monkeypatch):
    good1 = failed(root, "g1")
    bad = failed(root, "bad"); mark(root, bad, "FAILED", "x", steps=5)  # steps is not a mapping: _observed raises
    good2 = failed(root, "g2", err="TimeoutError: other")
    r = OL.tick(root, FREE)
    assert r["kind"] == "oplearn_observe" and r["did_work"] and r["detail"]["quarantined"] == [bad]
    st = OL.status(root)
    assert {o["first_job"] for o in st["observations"]} == {good1, good2} and [q["job_id"] for q in st["quarantined_jobs"]] == [bad] and "AttributeError" in st["quarantined_jobs"][0]["error"]
    assert OL.tick(root, FREE) is None and not [u for u in OL.units(root) if u["kind"] == "oplearn_observe"]  # quarantined once, never re-scanned
    monkeypatch.setattr(OL, "_unobserved", lambda s: (_ for _ in ()).throw(OSError("unreadable index")))  # and observe itself cannot raise out of run_unit
    r = OL.run_unit(root, {"kind": "oplearn_observe", "id": "observe"}, FREE)
    assert r["did_work"] is False and r["status"] == "NEEDS_INPUT" and "OSError" in r["outcome"]


def test_tick_continues_past_a_unit_that_did_no_work(root, monkeypatch):
    us = [{"tier": 1, "kind": "oplearn_submit", "id": i, "need": (0, 0, 0), "category": "maintenance"} for i in "ab"]
    monkeypatch.setattr(OL, "units", lambda r, observe=True: us)
    monkeypatch.setattr(OL, "run_unit", lambda r, u, c: {"did_work": u["id"] == "b", "outcome": u["id"]})
    assert OL.tick(root, FREE)["id"] == "b"


def test_b3_candidate_must_carry_both_delivered_artifacts_as_outputs_not_sources(root, evaluator):
    h, refs = delivered_world(root, evaluator)
    for kw in ({"delivered": [], "src": refs},  # cites the delivery as a source: a derived variant
               {"delivered": refs[:1]},  # evidence only
               {"delivered": refs[1:]},  # manifest only
               {"delivered": refs[:1], "src": refs[1:]}):
        _, c, *_ = compare(root, evaluator, **kw)
        with pytest.raises(Refused, match="exactly one candidate"):
            OL.attach_comparison(root, h, c)
    assert state(root, h)["state"] == "AWAITING_COMPARISON"
    _, ok, _, mine, _ = compare(root, evaluator, refs, src=refs)  # both as outputs: also citing them as sources changes nothing
    assert OL.attach_comparison(root, h, ok)["candidate"] == mine


def test_b4_evaluator_is_content_verified_at_registration(root, evaluator, tmp_path):
    jid = failed(root)
    with pytest.raises(Refused, match="content does not match"):
        hyp(root, evaluator, jid, acceptance=acc(evaluator, evaluator_sha256="0" * 64))
    a = acc(evaluator); a.pop("evaluator_path")
    with pytest.raises(Refused, match="evaluator_path is required"):
        hyp(root, evaluator, jid, acceptance=a)
    with pytest.raises(Refused, match="unreadable"):
        hyp(root, evaluator, jid, acceptance=acc(evaluator, evaluator_path=str(tmp_path / "missing.py")))
    assert OL.status(root)["hypotheses"] == []


def test_b4_attach_requires_the_exact_registered_path_and_unchanged_content(root, evaluator, tmp_path):
    h, refs = delivered_world(root, evaluator)
    _, nopath, *_ = compare(root, evaluator, refs, path=False)
    with pytest.raises(Refused, match="exact registered path"):
        OL.attach_comparison(root, h, nopath)
    twin = tmp_path / "twin.py"; twin.write_bytes(evaluator.read_bytes())
    _, other, *_ = compare(root, twin, refs)  # identical bytes at another path
    with pytest.raises(Refused, match="exact registered path"):
        OL.attach_comparison(root, h, other)
    _, cid, *_ = compare(root, evaluator, refs)
    evaluator.write_text("def check(x): return 'changed after registration'\n")
    with pytest.raises(Refused, match="content changed"):
        OL.attach_comparison(root, h, cid)
    assert state(root, h)["state"] == "AWAITING_COMPARISON"


def test_s1_a_successor_needs_evidence_that_is_actually_new(root, evaluator):
    old = failed(root, "old"); mark(root, old, "FAILED", "FileNotFoundError: path too long", created_at=OLD)
    h = hyp(root, evaluator, old)["hid"]
    older = failed(root, "older"); mark(root, older, "FAILED", "FileNotFoundError: path too long", created_at=OLD)  # same defect, created before the head existed
    ev = lambda j: {"job_id": j, "expect": STALE}
    with pytest.raises(Refused, match="older repeat"):
        hyp(root, evaluator, older, evidence=ev(older), contract=contract("try again"), supersedes=h)
    other = failed(root, "other", err="TimeoutError: something else"); mark(root, other, "FAILED", "TimeoutError: something else", created_at=OLD)
    s2 = hyp(root, evaluator, other, evidence=ev(other), contract=contract("another defect"), supersedes=h)  # a different defect is new information even if old
    assert s2["created"] and s2["revision"] == 2
    fresh = failed(root, "fresh"); mark(root, fresh, "FAILED", "FileNotFoundError: path too long", created_at=LATER)  # the family's first defect again, but a new occurrence
    s3 = hyp(root, evaluator, fresh, evidence=ev(fresh), contract=contract("after the head"), supersedes=s2["hid"])
    assert s3["created"] and s3["revision"] == 3


def test_s2_a_parked_candidate_is_visible_in_status(root, evaluator):
    h, job = submitted(root, evaluator)
    mark(root, job, "BLOCKED", blocker={"kind": "resource", "reason": "resource envelope: occupied", "items": []}, next_action="wait for resource availability")
    row = OL.status(root)["hypotheses"][0]
    assert row["state"] == "SUBMITTED" and row["job"]["state"] == "BLOCKED" and row["job"]["parked"] is True and row["job"]["blocker_kind"] == "resource" and "wait" in row["job"]["next_action"]
    s = Store(root)
    try:
        assert OL.actionable(s) == []  # parked is not terminal: nothing for the runtime to do, but it is no longer invisible
    finally:
        s.close()


def test_s3_s4_resident_context_and_native_producers(root, evaluator):
    jid = failed(root)
    c = contract(); c["resident_context"] = True
    with pytest.raises(Refused, match="resident_context"):
        hyp(root, evaluator, jid, contract=c)
    native = contract(); native["harness"] = {"route": "t3-claude", "model": "claude-sonnet-5-5"}
    for ident in ("T3-Claude", "claude-sonnet-5-5"):
        with pytest.raises(Refused, match="independent"):
            hyp(root, evaluator, jid, contract=native, acceptance=acc(evaluator, evaluator_identity=ident))
    assert hyp(root, evaluator, jid, contract=native)["created"]
    assert OL._producers("Ann", native, {"provenance": {"requested_models": ["X"], "provider_reported_models": ["Y"]}}) == {"ann", "t3-claude", "claude-sonnet-5-5", "x", "y"}


def test_s5_a_job_that_appears_after_the_claim_is_not_adopted(root, evaluator, submits, monkeypatch):
    h = hyp(root, evaluator, failed(root))["hid"]
    ask = iter([False, True, True, True])
    assert OL.run_unit(root, {"kind": "oplearn_submit", "id": h}, {"queue_waiting": lambda: next(ask)}).get("yielded") and state(root, h)["state"] == "SUBMITTING"
    SW.submit(root, contract())  # another actor queues the identical contract between our claim and our submit
    OL.tick(root, FREE, observe=False)
    assert state(root, h)["state"] == "OWNERSHIP_CONFLICT" and submits == []
    s = Store(root); assert s.get("task/submission/oplearn:" + h) is None; s.close()


def test_s5_a_submitted_job_that_predates_the_claim_is_not_ours(root, evaluator, monkeypatch):
    h = hyp(root, evaluator, failed(root))["hid"]
    real = SW.submit
    monkeypatch.setattr(SW, "submit", lambda r, c, **k: dict(real(r, c, **k), created_at=OLD))
    OL.tick(root, FREE, observe=False)
    st = state(root, h)
    assert st["state"] == "OWNERSHIP_CONFLICT" and "predates" in st["history"][-1]["detail"]


def test_s5_foreign_submit_in_the_final_race_window_cannot_be_adopted(root, evaluator, monkeypatch):
    h = hyp(root, evaluator, failed(root))["hid"]
    real = SW.submit
    foreign = []
    def raced(r, c, **kw):
        foreign.append(real(r, c)["job_id"])  # after OL's last check, before SW's transaction
        return real(r, c, **kw)
    monkeypatch.setattr(SW, "submit", raced)
    assert OL.tick(root, FREE, observe=False)["did_work"]
    assert state(root, h)["state"] == "OWNERSHIP_CONFLICT"
    s = Store(root)
    try:
        assert s.get("task/submission/oplearn:" + h) is None
        assert s.get(SW.JOB + foreign[0])["state"] == "QUEUED"
        assert jobs_with(root, contract()["objective"]) == foreign
    finally:
        s.close()


def test_exclusive_source_intent_resumes_only_its_own_exact_contract(root):
    with pytest.raises(ValueError, match="requires intent_id"):
        SW.submit(root, contract(), exclusive_intent=True)
    first = SW.submit(root, contract(), intent_id="owner", exclusive_intent=True)
    assert SW.submit(root, contract(), intent_id="owner", exclusive_intent=True)["job_id"] == first["job_id"]
    with pytest.raises(SW.SubmissionConflict):
        SW.submit(root, contract(), intent_id="foreign", exclusive_intent=True)
    with pytest.raises(SW.SubmissionConflict):
        SW.submit(root, contract("other"), intent_id="owner", exclusive_intent=True)


def test_quarantine_keeps_the_created_job_when_final_state_write_fails(root, evaluator, monkeypatch):
    h = hyp(root, evaluator, failed(root))["hid"]
    real = OL._move
    def fail_after_submit(s, hid, state, *args, **kw):
        if state == "SUBMITTED": raise RuntimeError("interrupted final state write")
        return real(s, hid, state, *args, **kw)
    monkeypatch.setattr(OL, "_move", fail_after_submit)
    OL.tick(root, FREE, observe=False)
    st = state(root, h)
    assert st["state"] == "RUNTIME_REFUSED"
    assert st["job_id"] == st["expected_job_id"]
    assert jobs_with(root, contract()["objective"]) == [st["job_id"]]


def test_s6_evidence_must_be_a_terminal_nondelivered_job(root, evaluator):
    jid = failed(root)
    mark(root, jid, "RUNNING")
    with pytest.raises(Refused, match="terminal, non-delivered"):
        hyp(root, evaluator, jid, evidence={"job_id": jid, "expect": {"state": "RUNNING"}})
    deliver(root, jid)
    with pytest.raises(Refused, match="terminal, non-delivered"):
        hyp(root, evaluator, jid, evidence={"job_id": jid, "expect": {"state": "DELIVERED"}})


def test_s6_a_rollback_retires_the_comparison_at_attach_and_at_evaluate(root, evaluator):
    h, refs = delivered_world(root, evaluator)
    job = state(root, h)["job_id"]
    _, c1, *_ = compare(root, evaluator, refs)
    mark(root, job, "ROLLED_BACK")
    with pytest.raises(Refused, match="no longer DELIVERED"):
        OL.attach_comparison(root, h, c1)
    assert state(root, h)["state"] == "CANDIDATE_FAILED" and state(root, h)["retained"]
    root2 = root.parent / "store2"
    h2, refs2 = delivered_world(root2, evaluator)
    _, c2, *_ = compare(root2, evaluator, refs2)
    OL.attach_comparison(root2, h2, c2)
    mark(root2, state(root2, h2)["job_id"], "ROLLED_BACK")
    r = OL.tick(root2, FREE, observe=False)
    assert r["kind"] == "oplearn_evaluate" and state(root2, h2)["state"] == "CANDIDATE_FAILED" and "no longer DELIVERED" in state(root2, h2)["history"][-1]["detail"]


def test_seam_actionable_is_a_pure_borrowed_read_and_observe_can_be_excluded(root, evaluator):
    h = hyp(root, evaluator, failed(root))["hid"]
    s = Store(root)
    try:
        before = s.db.total_changes
        assert OL.actionable(s) == [h] and s.db.total_changes == before and not s.db.in_transaction  # kv reads only, nothing opened, nothing written
        s.db.execute("BEGIN IMMEDIATE")  # callable inside the caller's own transaction: no second Store, no RunStates
        assert OL.actionable(s) == [h]
        s.db.execute("ROLLBACK")
        assert s.get(OL.IDX) == [h]  # still usable: the seam never closed the caller's store
    finally:
        s.close()
    assert [u["kind"] for u in OL.units(root)] == ["oplearn_submit", "oplearn_observe"] and [u["kind"] for u in OL.units(root, observe=False)] == ["oplearn_submit"]
    assert OL.tick(root, FREE, observe=False)["kind"] == "oplearn_submit"
    s = Store(root)
    try:
        assert OL.actionable(s) == []  # QUEUED: nothing to do until the ordinary supervisor finishes it
        job = s.get(OL.STATE + h)["job_id"]
    finally:
        s.close()
    mark(root, job, "FAILED", "RuntimeError: x")
    s = Store(root)
    try:
        assert OL.actionable(s) == [h]
    finally:
        s.close()
    assert OL.tick(root, FREE, observe=False)["kind"] == "oplearn_watch"
    assert OL.tick(root, FREE, observe=False) is None  # the failed evidence job is still unobserved, but observe=False leaves it (and its OBS writes) alone
    s = Store(root); assert not s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (OL.OBS + "%",)).fetchall(); s.close()
    assert OL.tick(root, FREE)["kind"] == "oplearn_observe"


# A selected delivery may be refused by separate activation review. The source
# job remains DELIVERED; only the bound, retained review permits a successor.
def retained_candidate_world(root, evaluator):
    h, refs = delivered_world(root, evaluator)
    _, cid, inc, mine, ev = compare(root, evaluator, refs)
    OL.attach_comparison(root, h, cid)
    ingest(root, cid, ev, {(mine, "e1"): "PASS", (mine, "e2"): "PASS", (mine, "r1"): "PASS",
                         (inc, "e1"): "FAIL", (inc, "e2"): "FAIL", (inc, "r1"): "PASS"})
    OL.tick(root, FREE)
    st = state(root, h)
    assert st["state"] == "SELECTED_AWAITING_ACTIVATION"
    s = Store(root)
    try:
        review = s.put_artifact({"kind": "independent_review", "job_id": st["job_id"], "comparison": cid,
                                 "candidate": mine, "finding": "detached writer survives release"})
    finally:
        s.close()
    return h, review


def test_reviewed_delivery_can_seed_successor_without_rewriting_job_or_selection(root, evaluator, monkeypatch):
    h, review = retained_candidate_world(root, evaluator)
    before = state(root, h)
    s = Store(root)
    try:
        job_before = s.get(SW.JOB + before["job_id"])
        result_before = s.read_artifact(before["result_ref"])
        decision_before = SP.evaluate(s, before["comparison"])
    finally:
        s.close()
    monkeypatch.setattr(SP, "activate", lambda *a, **k: pytest.fail("retention cannot activate"))
    monkeypatch.setattr(SP, "decide", lambda *a, **k: pytest.fail("retention cannot decide"))
    args = dict(reason="independent extra case found a writer", evidence_refs=[review], authority="release-reviewer")
    ret = OL.retain_candidate(root, h, **args)
    st = state(root, h)
    assert ret["created"] and st["state"] == "NONPROMOTED" and st["promoted"] is False
    assert st["history"][:-1] == before["history"]
    assert OL.retain_candidate(root, h, **args)["created"] is False
    assert state(root, h) == st
    ev = {"job_id": st["job_id"], "expect": {"state": "DELIVERED"}, "retention_ref": ret["retention_ref"]}
    succ = hyp(root, evaluator, st["job_id"], evidence=ev, contract=contract("confirm all writer lifetimes"), supersedes=h)
    assert succ["revision"] == 2 and state(root, h)["state"] == "SUPERSEDED"
    OL.tick(root, FREE, observe=False)
    assert state(root, succ["hid"])["state"] == "SUBMITTED"
    s = Store(root)
    try:
        assert s.get(SW.JOB + st["job_id"]) == job_before
        assert s.read_artifact(before["result_ref"]) == result_before
        assert SP.evaluate(s, before["comparison"]) == decision_before
        assert s.get("current_checkpoint") is None
        assert s.get(OL.HYP + succ["hid"])["diagnosis"]["layer"] == "unknown"
    finally:
        s.close()


def test_retention_refuses_author_unbound_or_unreadable_evidence(root, evaluator):
    h, review = retained_candidate_world(root, evaluator)
    before = state(root, h)
    s = Store(root)
    try:
        doc = s.read_artifact(review)
        wrong = s.put_artifact({**doc, "candidate": "different"})
    finally:
        s.close()
    for refs, authority, match in (([review], "builder", "author"), ([wrong], "reviewer", "bind"),
                                   (["artifacts/" + "0" * 64 + ".json"], "reviewer", "unreadable"),
                                   ([{}], "reviewer", "structured")):
        with pytest.raises(Refused, match=match):
            OL.retain_candidate(root, h, reason="unsafe", evidence_refs=refs, authority=authority)
    assert state(root, h) == before
    mark(root, before["job_id"], "ROLLED_BACK")
    with pytest.raises(Refused, match="delivery"):
        OL.retain_candidate(root, h, reason="unsafe", evidence_refs=[review], authority="reviewer")


@pytest.mark.parametrize("damage", ["not_canonical", "tampered_review", "delivery_changed", "wrong_state", "scalar_review"])
def test_successor_requires_present_canonical_review_and_unchanged_delivery(root, evaluator, damage):
    h, review = retained_candidate_world(root, evaluator)
    ret = OL.retain_candidate(root, h, reason="unsafe", evidence_refs=[review], authority="reviewer")
    st = state(root, h)
    ev = {"job_id": st["job_id"], "expect": {"state": "DELIVERED"}, "retention_ref": ret["retention_ref"]}
    s = Store(root)
    try:
        if damage == "not_canonical":
            rec = s.read_artifact(ret["retention_ref"])
            ev["retention_ref"] = s.put_artifact({**rec, "authority": "someone_else"})
        elif damage == "tampered_review":
            (s.root / review).write_text("{}")
        elif damage == "delivery_changed":
            j = s.get(SW.JOB + st["job_id"])
            j["steps"]["deliver"]["receipt"]["manifest_ref"] = review
            s.set(SW.JOB + st["job_id"], j)
        elif damage == "wrong_state":
            s.set(OL.STATE + h, {**st, "state": "SELECTED_AWAITING_ACTIVATION"})
        else:
            ev["retention_ref"] = s.put_artifact("not a review")
    finally:
        s.close()
    with pytest.raises(Refused, match="canonical bound retention"):
        hyp(root, evaluator, st["job_id"], evidence=ev, contract=contract("new writer check"), supersedes=h)


def test_successor_rechecks_retained_review_before_submit(root, evaluator):
    h, review = retained_candidate_world(root, evaluator)
    ret = OL.retain_candidate(root, h, reason="unsafe", evidence_refs=[review], authority="reviewer")
    st = state(root, h)
    ev = {"job_id": st["job_id"], "expect": {"state": "DELIVERED"}, "retention_ref": ret["retention_ref"]}
    succ = hyp(root, evaluator, st["job_id"], evidence=ev, contract=contract("new writer check"), supersedes=h)["hid"]
    s = Store(root)
    try:
        (s.root / review).write_text("{}")
    finally:
        s.close()
    OL.tick(root, FREE, observe=False)
    assert state(root, succ)["state"] == "EVIDENCE_REFUSED"
    assert jobs_with(root, "new writer check") == []
