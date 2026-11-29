"""WO-10 (c5d): the sleep cycle acquires a gap a supervisor job recorded through the production campaign driver (scripts/g3_qualify.py acquire_gap), when the
store-wide ad-hoc discovery budget is not the route. Same stub world as test_change_impact_route (stub proposer endpoint, oracle-answering container stub, real
planner / evaluator / supervisor / ssh-keygen authority); no Docker, no model."""
import time
from datetime import datetime, timezone

import pytest

from hive import capability_registry as CR
from hive import discovery as D
from hive import maintenance as MT
from hive import supervisor as SV
from hive.storage import Store

import test_change_impact_route as _route  # noqa: E402,F401  (puts scripts/ and tests/ on sys.path)
import hive_admission as H  # noqa: E402
from test_change_impact_route import DIFF, IMPACT, SOURCES, TEXT, exps, job_cycle, kv, world  # noqa: F401  (world is the fixture)
from test_capability_admission import auth  # noqa: F401  (real ssh-keygen authority fixture)

pytestmark = pytest.mark.skipif(not CR.keygen(), reason="ssh-keygen unavailable")


@pytest.fixture
def w(world, monkeypatch):
    monkeypatch.setattr(H, "DEFAULT_KEY", world.auth)  # acquire_gap admits with the default key path: the test key stands in for it
    monkeypatch.setattr(MT, "_day_start", lambda day: time.time() - 3600 + day * 86400)
    return world


def gap_job(w):
    """A supervisor job with the gap recorded and NO ad-hoc discovery (the store-wide discovery budget is spent): FAILED job + episode, no experiment."""
    jid = SV.submit(w.root, TEXT, SOURCES, w.allowed, "change_impact_report", allow_discovery=False)["job_id"]
    sv = SV.Supervisor(w.root)
    try:
        sv.run(once=True)
    finally:
        sv.close()
    return jid, kv(w, "supervisor/job/" + jid)


def cyc(w, waiting=lambda: False):
    return MT.run_cycle(w.root, dict(MT.default_ctx(w.root), queue_waiting=waiting, now=time.time(), stub_endpoint=w.url))


def acq_exps(w):
    s = Store(w.root)
    try:
        return [e for e in D.experiments(s) if e["frozen"].get("acq_run")]
    finally:
        s.close()


def admits(w):
    s = Store(w.root)
    try:
        return [e for e in CR.history(s, IMPACT) if e["type"] == "admit"] if CR.head(s, IMPACT) else []
    finally:
        s.close()


def gap_keys(w):
    s = Store(w.root)
    try:
        return [k for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE 'operator/gap/%'").fetchall()]  # includes the authored capability's own gap
    finally:
        s.close()


def test_a_recorded_gap_is_acquired_once_admitted_recorded_and_the_goal_then_runs_with_zero_calls(w, monkeypatch):
    jid, j = gap_job(w)
    assert j["state"] == "FAILED" and j["episode_id"] == "episode:" + jid and not exps(w) and not admits(w)
    assert IMPACT in kv(w, SV.EPI)[0]["signature"]  # the operator sees which capability is missing, not "-"

    acq = cyc(w)["acquisition"]
    assert acq["state"] == "ADMITTED" and acq["capability"] == IMPACT and acq["attempts"] >= 1 and len(admits(w)) == 1
    es = acq_exps(w)
    assert 1 <= len(es) <= 3 and all(e["frozen"]["acq_run"] == "g3-composition-campaign" for e in es) and es[-1]["state"] == "CANDIDATE_PASSED"
    assert sum(e["ledger"]["calls"] for e in es) <= 9 and es[0]["frozen"]["budget"]["calls"] == 3
    rec = kv(w, MT.IMPR + es[-1]["exp_id"])
    assert rec["change_type"] == "new capability (composition)" and rec["rollback_target"] is None and rec["producer_model"] == "openai/gpt-oss-20b"
    assert rec["assistance_level"] == "LOCAL_HIVE" and rec["motivating_job_ids"] == [jid] and rec["motivating_episode_ids"] == ["episode:" + jid]
    assert rec["admission_receipt"]["state"] == "ADMITTED" and rec["admission_receipt"]["admission"] and rec["cost"]["calls"] >= 1 and rec["attempts"]
    assert kv(w, MT.ACQ + rec["gap_key"])["state"] == "ADMITTED"

    n = len(acq_exps(w))  # the next cycle never repeats it
    assert "acquisition" not in cyc(w) and len(acq_exps(w)) == n and len(admits(w)) == 1

    jid2, j2 = job_cycle(w, monkeypatch, text=TEXT + " Again.")  # the original goal now plans the 4-op chain and runs with no model call
    assert j2["state"] == "COMPLETE" and j2["actual_usage"]["model_calls"] == 0
    s = Store(w.root)
    try:
        r = s.read_artifact(j2["receipt_ref"])
    finally:
        s.close()
    assert r["state"] == "VERIFIED" and r["usage"]["model_calls"] == 0 and [x["op"] for x in r["plan"]["steps"]][-2:] == [DIFF, IMPACT]


def test_the_day_limit_and_the_nine_attempt_reserve_are_respected(w, monkeypatch):
    gap_job(w)
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 8}]})
    assert "fewer than 9" in cyc(w)["acquisition"]["skipped"] and not acq_exps(w)
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 50}]})
    s = Store(w.root)
    for n in range(1, 5):  # four improvement experiments opened today fill the day
        s.set(D.KEY + f"d-{n}", {"exp_id": f"d-{n}", "opened_at": datetime.now(timezone.utc).isoformat(), "gap_key": "g", "frozen": {"improve": {"cap_id": "x", "base_version": n}}})
    s.close()
    assert "4 model-using" in cyc(w)["acquisition"]["skipped"] and not acq_exps(w)
    assert all(kv(w, MT.ACQ + k) is None for k in gap_keys(w))  # nothing claimed: a later cycle may still run it
    s = Store(w.root)
    s.db.execute("DELETE FROM kv WHERE key = ?", (D.KEY + "d-4",))
    s.close()
    assert cyc(w)["acquisition"]["state"] == "ADMITTED"  # three improvements + this acquisition = four


def test_a_queued_job_makes_the_cycle_yield_before_any_campaign(w):
    gap_job(w)
    answers = iter([False, True])  # the cycle's own first look, then acquire's look before it claims anything
    assert cyc(w, waiting=lambda: next(answers, True)) == {"yielded": True, "at_step": "acquire"}
    assert not acq_exps(w) and all(kv(w, MT.ACQ + k) is None for k in gap_keys(w))
    assert cyc(w)["acquisition"]["state"] == "ADMITTED"  # nothing was lost


def test_no_campaign_without_a_repo_contract_or_with_a_retained_capability(w, monkeypatch):
    gap_job(w)
    with monkeypatch.context() as m:
        m.setattr(MT.CC, "contract_for_gap", lambda sig: None)
        assert "acquisition" not in cyc(w) and not acq_exps(w)
    with monkeypatch.context() as m:
        m.setattr(MT._g3(), "retained", lambda store, cap: {"version": 1})
        assert "acquisition" not in cyc(w) and not acq_exps(w)


def test_a_refused_campaign_is_recorded_once_and_never_retried(w, monkeypatch):
    gap_job(w)
    calls = []

    def refuse(store, exp_id, key):
        calls.append(exp_id)
        raise MT.Refused("admission refused: check: the authority said no")
    monkeypatch.setattr(H, "admit", refuse)
    assert cyc(w)["acquisition"]["state"] == "CANDIDATE_PASSED_UNADMITTED" and len(calls) == 1 and not admits(w)
    (k,) = [x for x in gap_keys(w) if kv(w, MT.ACQ + x)]  # the one acquisition claim (the other gap key is the authored capability's own)
    assert "authority said no" in kv(w, MT.ACQ + k)["admission_receipt"]["reason"]
    n = len(acq_exps(w))
    assert "acquisition" not in cyc(w) and "acquisition" not in cyc(w) and len(calls) == 1 and len(acq_exps(w)) == n


def _three_used(w):
    s = Store(w.root)
    for n in range(1, 4):
        s.set(D.KEY + f"d-{n}", {"exp_id": f"d-{n}", "opened_at": datetime.now(timezone.utc).isoformat(), "gap_key": "g", "frozen": {"improve": {"cap_id": "x", "base_version": n}}})
    s.close()


def test_two_overlapping_cycles_on_two_gaps_start_at_most_one_campaign_with_three_used(w, monkeypatch):
    gap_job(w)
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 50}]})
    _three_used(w)
    s = Store(w.root)
    (k,) = [x[0] for x in MT._acq_gaps(s, MT._g3())]
    s.set("operator/gap/zzzzzzzzzzzzzzzz", kv(w, k))  # a second recorded gap
    s.close()
    monkeypatch.setattr(MT, "_gap_mismatch", lambda *a: None)
    ran = []
    monkeypatch.setattr(MT._g3(), "acquire_gap", lambda *a, **kw: ran.append(1) or {"state": "NO_QUALIFYING_CANDIDATE", "gap_ref": None})
    real, n = MT._acq_inputs, []

    def hook(gap, jobs):
        n.append(1)
        if len(n) == 1:  # the outer cycle has passed its day check; a second cycle runs now and skips the first gap
            MT.acquire(w.root, dict(MT.default_ctx(w.root), stub_endpoint=w.url), lambda: False)
        elif len(n) == 2:
            return None
        return real(gap, jobs)
    monkeypatch.setattr(MT, "_acq_inputs", hook)
    cyc(w)
    assert len(ran) == 1


def test_a_gap_that_no_longer_matches_its_recorded_job_is_not_claimed_and_a_wrong_gap_ref_is_an_error(w, monkeypatch):
    gap_job(w)
    ran = []
    monkeypatch.setattr(MT._g3(), "acquire_gap", lambda *a, **kw: ran.append(1) or {"state": "NO_QUALIFYING_CANDIDATE", "gap_ref": "operator/gap/other"})
    s = Store(w.root)
    (k,) = [x[0] for x in MT._acq_gaps(s, MT._g3())]
    s.close()
    from hive import goal_runner as G
    real = G.missing_step
    with monkeypatch.context() as m:  # the job's inputs now plan a different missing step
        m.setattr(G, "missing_step", lambda s, c: (lambda r: r and (dict(r[0], arity=r[0]["arity"] + 1), r[1]))(real(s, c)))
        assert "gap mismatch" in cyc(w)["acquisition"]["skipped"] and not ran and kv(w, MT.ACQ + k) is None
    r = cyc(w)["acquisition"]
    assert r["state"] == "ACQUISITION_ERROR" and "gap mismatch" in kv(w, MT.ACQ + k)["admission_receipt"]["reason"] and len(ran) == 1


def test_a_passed_candidate_whose_admission_failed_says_so_with_the_operator_command(w, monkeypatch):
    gap_job(w)
    monkeypatch.setattr(H, "admit", lambda store, exp_id, key: (_ for _ in ()).throw(MT.Refused("no")))
    cyc(w)
    (k,) = [x for x in gap_keys(w) if kv(w, MT.ACQ + x)]
    rec, e = kv(w, MT.ACQ + k), acq_exps(w)[-1]
    assert rec["state"] == "CANDIDATE_PASSED_UNADMITTED" and rec["exp_id"] == e["exp_id"]
    assert rec["admission_receipt"]["next"] == f"python scripts/hive_admission.py admit --store {w.root} --exp {e['exp_id']} --key {H.DEFAULT_KEY}"


def test_the_acquisition_summary_survives_a_yield_at_the_improve_step(w, monkeypatch):
    gap_job(w)
    monkeypatch.setattr(MT, "_target", lambda s, row: ({"cap": "x", "version": 1}, None))
    monkeypatch.setattr(MT, "_pending", lambda *a: None)
    waiting = lambda: any(kv(w, MT.ACQ + x) for x in gap_keys(w))  # true only once the acquisition has run
    r = cyc(w, waiting=waiting)
    assert r.get("at_step") == "improve" and r["acquisition"]["state"] == "ADMITTED"
