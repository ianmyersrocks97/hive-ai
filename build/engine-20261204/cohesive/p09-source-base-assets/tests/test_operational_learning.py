"""P09 lane F: runtime-owned operational source-improvement loop. Controlled fixtures in tmp stores: source-job records are written directly (no model, no repository, no
network); selection comparisons use the real selection_pipeline. Nothing here is natural-task evidence and nothing is promoted."""
import hashlib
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
    monkeypatch.setattr(OL, "_diagnose", lambda o, real=OL._diagnose: (diag.append(o["job_id"]), real(o))[1])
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
    def boom(*a, **k):
        raise RuntimeError("process died inside submit")
    monkeypatch.setattr(SW, "submit", boom)
    with pytest.raises(RuntimeError):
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
    real = RL.eligible
    monkeypatch.setattr(RL, "eligible", lambda *a, **k: (False, "another lease is live (rf-1): local workload slots occupied"))
    r = OL.tick(root, FREE)
    assert r["status"] == "LOCAL_RESOURCE_LIMIT" and state(root, h)["state"] == "REGISTERED" and submits == []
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


def cand(s, name, author, extra=()):
    return SP.register_candidate(s, kind="artifact_method", requirement=REQ, candidate_ref=s.put_artifact({"method": name}), output_refs=[out_of(s, name, k) for k in ("e1", "e2", "r1")] + list(extra),
                                 method_lineage=["method:" + name], source_refs=["src:x"], applicability={"preconditions": [name + " precondition"]}, predictions=[{"claim": name + " improves"}], author=author)


CASES = [{"case_id": "e1", "group": "g1", "split": "evaluation", "refs": ["in:e1"]}, {"case_id": "e2", "group": "g2", "split": "evaluation", "refs": ["in:e2"]},
         {"case_id": "r1", "group": "g3", "split": "retention", "refs": ["in:r1"]}]


def compare(root, evaluator, delivered, identity=EVAL, with_candidate=True, incumbent=True, sha=None):
    s = Store(root)
    try:
        inc = cand(s, "incumbent", "worker-b")
        mine = cand(s, "patched", "worker-a", extra=delivered) if with_candidate else cand(s, "other", "worker-a")
        ev = {"identity": identity, "version": "1", "sha256": sha or hashlib.sha256(evaluator.read_bytes()).hexdigest(), "path": str(evaluator)}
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
