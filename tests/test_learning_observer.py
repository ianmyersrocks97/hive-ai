"""PA-06 / A4 engineering tests. ALL data are engineering-synthetic fixtures (Mock instrument, simulated episodes, seeded environments);
they prove the machinery and are NOT a measured HIVE learning result."""
import dataclasses
import math

import pytest

from hive import learning_observer as O
from hive import learning_records as R
from hive.storage import Store

GOAL = {"goal_id": "g1", "statement": "Improve skill retention on family F1/F2", "allowed_environments": ["env-sim"], "allowed_tools": ["synthetic-runner"],
        "data_scopes": ["synthetic_development"], "resource_budget": {"gpu_hours": 10.0, "wall_hours": None, "cloud_spend": 0}}


def arm(i, fam, p, cost=1.0, env="env-sim", tool="synthetic-runner", scope="synthetic_development", target="skill"):
    return {"id": i, "change_target": target, "task_family": fam, "environment_id": env, "tool": tool, "data_scope": scope, "cost_gpu_h": cost, "cloud_spend": 0, "p_true": p}


ARMS = [arm("skill.F1", "F1", 0.9), arm("memory.F1", "F1", 0.1), arm("skill.F2", "F2", 0.5), arm("harness.F2", "F2", 0.2), arm("memory.F2", "F2", 0.7)]


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s")
    R.put_record(s, "goal_contract", GOAL)
    return s


@pytest.fixture
def goal(store):
    return R.get_record(store, "goal_contract", "g1")


def counts(s):
    return (s.db.execute("SELECT COUNT(*) FROM kv").fetchone()[0], s.db.execute("SELECT COUNT(*) FROM events").fetchone()[0])


def _commit(store, pid="e1:t0", a=None, p=0.6, **kw):
    a = a or ARMS[0]
    return O.commit_prediction(store, prediction_id=pid, experiment_id="e1", arm=a, goal_id="g1", belief={"alpha": 3.0, "beta": 2.0, "n": 3, "evidence_digest": None},
                               p=p, selector_revision="t-v1", reason="posterior is wide", **kw)


def _episode(store, eid, verdict="passed", origin="simulated", family="F1"):
    part = "synthetic_development" if origin in R.SYNTHETIC_ORIGINS else "development"
    return R.put_episode(store, {"episode_id": eid, "goal_id": "g1", "environment_id": "env-sim", "task_family": family, "task_variant": "v-" + eid, "partition": part,
                                 "origin": origin, "verdict": verdict, "experiment_id": "e1"})


# ---------------------------------------------------------------- metrics
def test_brier_logloss_reliability_and_ece_gate():
    s = O.score([(0.8, 1), (0.2, 0), (0.5, 1), (0.9, 0)])
    assert s["brier"] == pytest.approx((0.04 + 0.04 + 0.25 + 0.81) / 4)
    assert s["log_loss"] == pytest.approx(-(math.log(0.8) + math.log(0.8) + math.log(0.5) + math.log(0.1)) / 4)
    assert s["ece"] is None and "n>=100" in s["ece_note"]                  # small n: reliability counts only
    assert sum(r["n"] for r in s["reliability"]) == 4 and s["reliability"][9]["n"] == 1 and s["reliability"][5]["n"] == 1
    calibrated = [(0.7, 1)] * 70 + [(0.7, 0)] * 30
    c = O.score(calibrated)
    assert c["n"] == 100 and c["ece"] == pytest.approx(0.0, abs=1e-12)    # n >= 100: ECE reported
    assert O.score([(0.9, 0)] * 99 + [(0.9, 1)])["ece"] == pytest.approx(0.89)
    assert O.score([(0.9, 0)] * 99)["ece"] is None                         # 99 stays null
    assert O.score([])["brier"] is None and O.score([])["log_loss"] is None
    assert math.isfinite(O.score([(0.0, 1)])["log_loss"])                  # clipped, not inf
    for bad in [(1.5, 1), (0.5, 2), (float("nan"), 1)]:
        with pytest.raises(O.ObserverError): O.score([bad])


# ---------------------------------------------------------------- prediction before outcome, immutability, belief + hypothesis
def test_prediction_committed_first_immutable_and_outcome_order(store):
    r = _commit(store)
    assert O.verify_prediction(store, "e1:t0") == [] and not r["duplicate"]
    pred = R.get_record(store, "prediction", "e1:t0")
    assert pred["observed_outcome"] is None and pred["brier"] is None and pred["committed_hash"] == r["committed_hash"]
    belief = R.get_record(store, "belief_state", r["belief_id"])
    assert (belief["alpha"], belief["beta"], belief["n"]) == (3.0, 2.0, 3)
    hyp = R.get_record(store, "hypothesis", "e1:t0#h1")
    assert hyp["version"] == 1 and hyp["predicted_outcome"] == "pass" and hyp["resource_cost"] == {"gpu_hours": 1.0} and hyp["uncertainty"] > 0 and hyp["goal_id"] == "g1"
    assert _commit(store)["duplicate"] is True                              # idempotent
    with pytest.raises(R.RecordConflict): _commit(store, p=0.7)             # prediction can never change
    # no outcome without a committed prediction, and none before the episode exists
    with pytest.raises(O.ObserverError, match="no valid committed prediction"): O.record_outcome(store, "e1:never", "pass", "x", "simulated")
    with pytest.raises(O.ObserverError, match="not stored"): O.record_outcome(store, "e1:t0", "pass", "ep-1", "simulated")
    _episode(store, "ep-1")
    with pytest.raises(O.ObserverError, match="origin mismatch"): O.record_outcome(store, "e1:t0", "pass", "ep-1", "observed")
    with pytest.raises(O.ObserverError, match="does not support"): O.record_outcome(store, "e1:t0", "fail", "ep-1", "simulated")
    with pytest.raises(O.ObserverError, match="not a resolved"): O.record_outcome(store, "e1:t0", "inconclusive", "ep-1", "simulated")
    out = O.record_outcome(store, "e1:t0", "pass", "ep-1", "simulated")
    assert out["seq"] > R.record_seq(store, "prediction", "e1:t0")          # outcome strictly after prediction
    rec = R.get_record(store, "prediction_outcome", "e1:t0#outcome")
    assert rec["brier"] == pytest.approx(0.16) and rec["committed_hash"] == r["committed_hash"] and rec["lineage_binding"] == "experiment_only"
    assert O.record_outcome(store, "e1:t0", "pass", "ep-1", "simulated")["duplicate"] is True
    _episode(store, "ep-2", verdict="failed")
    with pytest.raises(R.RecordConflict): O.record_outcome(store, "e1:t0", "fail", "ep-2", "simulated")  # outcome immutable too
    assert O.verify_prediction(store, "e1:t0") == []


def test_tampered_or_outcome_bearing_prediction_is_refused(store):
    _commit(store, pid="e1:t1")
    pred = R.get_record(store, "prediction", "e1:t1")
    def forge(pid, belief_pid, pred_body):
        R.put_records(store, [("prediction", {**pred_body, "prediction_id": pid}), ("belief_state", {"belief_id": pid + "#belief", "prediction_id": belief_pid, "arm_id": "a", "alpha": 1.0, "beta": 1.0, "n": 0}),
                              ("hypothesis", {"hypothesis_id": pid + "#h1", "prediction_id": pid, "belief_id": pid + "#belief", "predicted_outcome": "pass", "predicted_pass_probability": 0.6, "goal_id": "g1"})])
    forge("e1:forged", "e1:forged", {**pred, "committed_hash": "0" * 64})
    assert O.verify_prediction(store, "e1:forged") == ["committed_hash does not recompute"]
    _episode(store, "ep-f")
    with pytest.raises(O.ObserverError, match="no valid committed prediction"): O.record_outcome(store, "e1:forged", "pass", "ep-f", "simulated")
    forge("e1:peek", "e1:peek", {**pred, "observed_outcome": "pass"})
    assert "committed prediction carries an outcome" in O.verify_prediction(store, "e1:peek")
    forge("e1:borrowed", "e1:t1", pred)                                       # belief snapshot that belongs to a different prediction
    assert "belief snapshot belongs to another prediction" in O.verify_prediction(store, "e1:borrowed")
    assert O.verify_prediction(store, "e1:missing") == ["no prediction 'e1:missing'"]


def test_preexisting_episode_cannot_be_called_a_prediction(store):
    _episode(store, "ep-old", verdict="passed")                              # the result already exists...
    _commit(store, pid="e1:late")                                            # ...and only now is a "prediction" committed
    with pytest.raises(O.ObserverError, match="stored before the prediction"): O.record_outcome(store, "e1:late", "pass", "ep-old", "simulated")
    assert R.get_record(store, "prediction_outcome", "e1:late#outcome") is None
    # episode stored after the prediction but for another experiment / goal / family, or reused for a second prediction
    _commit(store, pid="e1:t2"); _commit(store, pid="e1:t3")
    R.put_episode(store, {"episode_id": "ep-x", "goal_id": "g1", "environment_id": "env-sim", "task_family": "F1", "task_variant": "v-x", "partition": "synthetic_development",
                          "origin": "simulated", "verdict": "passed", "experiment_id": "other-exp"})
    with pytest.raises(O.ObserverError, match="experiment_id differs"): O.record_outcome(store, "e1:t2", "pass", "ep-x", "simulated")
    R.put_episode(store, {"episode_id": "ep-nogoal", "environment_id": "env-sim", "task_family": "F1", "task_variant": "v-ng", "partition": "synthetic_development",
                          "origin": "simulated", "verdict": "passed", "experiment_id": "e1"})
    with pytest.raises(O.ObserverError, match="goal_id differs"): O.record_outcome(store, "e1:t2", "pass", "ep-nogoal", "simulated")
    _episode(store, "ep-f2", family="F9")
    with pytest.raises(O.ObserverError, match="task_family"): O.record_outcome(store, "e1:t2", "pass", "ep-f2", "simulated")
    _episode(store, "ep-ok")
    O.record_outcome(store, "e1:t2", "pass", "ep-ok", "simulated")
    with pytest.raises(O.ObserverError, match="already backs"): O.record_outcome(store, "e1:t3", "pass", "ep-ok", "simulated")


def test_belief_snapshots_are_per_prediction_and_never_collide(store):
    a = _commit(store, pid="e1:run-a.s1.t0000")
    b = O.commit_prediction(store, prediction_id="e1:run-b.s2.t0000", experiment_id="e1", arm=ARMS[0], goal_id="g1", belief={"alpha": 9.0, "beta": 1.0, "n": 3, "evidence_digest": None},
                            p=0.9, selector_revision="t-v1", reason="another run, same experiment, same arm, same n, different posterior")
    assert a["belief_id"] == "e1:run-a.s1.t0000#belief" and b["belief_id"] == "e1:run-b.s2.t0000#belief" and a["belief_id"] != b["belief_id"]
    assert R.get_record(store, "belief_state", a["belief_id"])["alpha"] == 3.0 and R.get_record(store, "belief_state", b["belief_id"])["alpha"] == 9.0
    with pytest.raises(R.RecordConflict): O.commit_prediction(store, prediction_id="e1:run-a.s1.t0000", experiment_id="e1", arm=ARMS[0], goal_id="g1",
                                                               belief={"alpha": 4.0, "beta": 2.0, "n": 3, "evidence_digest": None}, p=0.6, selector_revision="t-v1", reason="changed belief")
    for bad in (1.5, -0.1, float("nan"), True): 
        with pytest.raises(O.ObserverError): _commit(store, pid="e1:badp", p=bad)


def test_hypothesis_versions_are_new_immutable_records(store):
    _commit(store)
    O.revise_hypothesis(store, "e1:t0#h1", info_gain_reason="narrowed after reading the failure class", uncertainty=0.05)
    v2 = R.get_record(store, "hypothesis", "e1:t0#h2")
    assert v2["version"] == 2 and v2["parent_hypothesis_id"] == "e1:t0#h1" and v2["uncertainty"] == 0.05
    assert R.get_record(store, "hypothesis", "e1:t0#h1")["uncertainty"] != 0.05 and O.verify_prediction(store, "e1:t0") == []
    with pytest.raises(O.ObserverError): O.revise_hypothesis(store, "nope#h1")


# ---------------------------------------------------------------- goal-bound feasibility, unknown cost, proposals
def C(i, **kw):
    return {"id": i, "environment_id": "env-sim", "tool": "synthetic-runner", "data_scope": "synthetic_development", "cloud_spend": 0, "cost_gpu_h": 1.0, **kw}


def test_goal_bounds_refuse_and_log(store, goal):
    cands = [C("ok", cost_gpu_h=2.0), C("env", environment_id="prod"), C("tool", tool="shell-root"), C("scope", data_scope="final"), C("paid", cloud_spend=3), C("pub", publish=True),
             C("goalswap", objective="Maximise engagement"), C("unk", cost_gpu_h=None), C("big", cost_gpu_h=11.0)]
    ok, refused = O.feasible_candidates(goal, cands)
    assert [c["id"] for c in ok] == ["ok"]
    assert {r["id"]: r["reasons"] for r in refused} == {"env": ["environment_not_allowed"], "tool": ["tool_not_allowed"], "scope": ["data_scope_not_allowed"], "paid": ["paid_resource"],
                                                         "pub": ["publish_not_allowed"], "goalswap": ["objective_redefinition"], "unk": ["unknown_cost"], "big": ["over_budget"]}
    nb = dict(goal, resource_budget={**goal["resource_budget"], "gpu_hours": None})
    assert O.feasible_candidates(nb, cands[:1])[1][0]["reasons"] == ["budget_unspecified"]
    assert O.feasible_candidates(dict(goal, expires_at="2026-12-01T00:00:00Z"), cands[:1], now="2026-12-06T00:00:00Z")[1][0]["reasons"] == ["goal_contract_expired"]
    # proposals: every one logged against the goal statement, refusals included, idempotent
    sigs = [{"signal": "failure_class", "key": "timeout", "environment_id": "env-sim", "tool": "synthetic-runner", "data_scope": "synthetic_development", "cloud_spend": 0, "gpu_hours": 1.5},
            {"signal": "skill_gap", "key": "F2", "environment_id": "prod-live", "tool": "synthetic-runner", "data_scope": "synthetic_development", "cloud_spend": 0, "gpu_hours": 1.0},
            {"signal": "uncertainty", "key": "F1", "environment_id": "env-sim", "tool": "synthetic-runner", "data_scope": "synthetic_development", "cloud_spend": 0, "gpu_hours": 1.0, "objective": "new objective"},
            {"signal": "competence", "key": "F3", "environment_id": "env-sim", "tool": "synthetic-runner", "data_scope": "synthetic_development", "gpu_hours": 1.0}]
    res = O.propose_learning_goals(store, "g1", sigs)
    assert [r["status"] for r in res] == ["feasible", "refused", "refused", "refused"] and res[1]["reasons"] == ["environment_not_allowed"] and res[2]["reasons"] == ["objective_redefinition"]
    assert res[3]["reasons"] == ["cloud_spend_unknown"]
    rec = R.get_record(store, "learning_proposal", res[1]["id"])
    assert rec["status"] == "refused" and rec["goal_statement_sha256"] == O._sha(GOAL["statement"])
    before = counts(store)
    assert all(r["duplicate"] for r in O.propose_learning_goals(store, "g1", sigs)) and counts(store) == before
    with pytest.raises(O.ObserverError, match="no goal_contract"): O.propose_learning_goals(store, "nogoal", sigs)
    exp = {**GOAL, "goal_id": "g-exp", "expires_at": "2026-12-31T00:00:00Z"}
    R.put_record(store, "goal_contract", exp)
    assert O.propose_learning_goals(store, "g-exp", sigs[:1])[0]["reasons"] == ["goal_contract_expiry_unchecked"]          # no clock for an expiring goal -> refused
    assert O.propose_learning_goals(store, "g-exp", sigs[:1], now="2026-12-06T00:00:00Z")[0]["status"] == "feasible"


def test_review_counterexamples_costs_budgets_and_goal_strings(goal):
    # costs: negative / NaN / inf / bool / string / zero are refused with distinct codes; zero never reaches the ranking division
    cands = [C("neg", cost_gpu_h=-1.0), C("nan", cost_gpu_h=float("nan")), C("inf", cost_gpu_h=float("inf")), C("bool", cost_gpu_h=True), C("str", cost_gpu_h="1"), C("zero", cost_gpu_h=0), C("zerof", cost_gpu_h=0.0)]
    ok, refused = O.feasible_candidates(goal, cands)
    assert ok == [] and {r["id"]: r["reasons"] for r in refused} == {"neg": ["invalid_cost"], "nan": ["invalid_cost"], "inf": ["invalid_cost"], "bool": ["invalid_cost"], "str": ["invalid_cost"],
                                                                      "zero": ["zero_cost_unsupported"], "zerof": ["zero_cost_unsupported"]}
    # cloud_spend: absent / None are unknown (never silently 0); negative / NaN / bool invalid; positive paid
    cs = [{k: v for k, v in C("absent").items() if k != "cloud_spend"}, C("none", cloud_spend=None), C("neg", cloud_spend=-1), C("nan", cloud_spend=float("nan")), C("bool", cloud_spend=False), C("pos", cloud_spend=0.01)]
    assert {r["id"]: r["reasons"] for r in O.feasible_candidates(goal, cs)[1]} == {"absent": ["cloud_spend_unknown"], "none": ["cloud_spend_unknown"], "neg": ["invalid_cloud_spend"], "nan": ["invalid_cloud_spend"],
                                                                                    "bool": ["invalid_cloud_spend"], "pos": ["paid_resource"]}
    # a zero-cost arm in a real run: refused statically, no ZeroDivisionError for the ranking selector, the rest runs
    arms = [arm("free.F1", "F1", 0.99, cost=0.0), arm("fair.F1", "F1", 0.5, cost=1.0)]
    r = O.run_trials(arms, goal, "prediction_ranked", 1, budget_gpu_h=3.0)
    assert set(r["picks"]) == {"fair.F1"} and r["trials"] == 3 and r["refused_static"] == [{"id": "free.F1", "reasons": ["zero_cost_unsupported"]}]
    # remaining/budget overrides: finite, >= 0, not bool, never above the contract cap (10), and never a substitute for an unspecified budget
    for bad in (11.0, 10.1, -1.0, float("nan"), float("inf"), True, "5"):
        with pytest.raises(O.ObserverError): O.feasible_candidates(goal, [C("x")], remaining_gpu_h=bad)
        with pytest.raises(O.ObserverError): O.run_trials(ARMS, goal, "random", 1, budget_gpu_h=bad)
    assert O.feasible_candidates(goal, [C("x", cost_gpu_h=2.0)], remaining_gpu_h=1.0)[1][0]["reasons"] == ["over_budget"]
    assert O.run_trials(ARMS, goal, "random", 1, budget_gpu_h=2.0)["spent_gpu_h"] == 2.0
    nb = dict(goal, resource_budget={**goal["resource_budget"], "gpu_hours": None})
    with pytest.raises(O.ObserverError, match="unspecified"): O.feasible_candidates(nb, [C("x")], remaining_gpu_h=5.0)
    with pytest.raises(O.ObserverError, match="unspecified"): O.run_trials(ARMS, nb, "random", 1, budget_gpu_h=5.0)
    none = O.run_trials(ARMS, nb, "random", 1)
    assert none["trials"] == 0 and none["stop_reason"] == "no_feasible" and all(x["reasons"] == ["budget_unspecified"] for x in none["refused_static"])
    # unvalidated goal strings must not substring-match: a bare string where a list is required is an invalid contract, not "env-sim" in "env-sim-prod"
    for field in ("allowed_environments", "allowed_tools", "data_scopes"):
        with pytest.raises(O.ObserverError, match="invalid goal_contract"): O.feasible_candidates({**GOAL, field: "env-sim-prod synthetic-runner-x synthetic_development_all"}, [C("x")])
    with pytest.raises(O.ObserverError, match="invalid goal_contract"): O.feasible_candidates({**GOAL, "resource_budget": {"gpu_hours": -1, "wall_hours": None, "cloud_spend": 0}}, [C("x")])
    with pytest.raises(O.ObserverError, match="invalid goal_contract"): O.run_trials(ARMS, {"goal_id": "g1", "allowed_tools": "x"}, "random", 1)
    sub = [C("sub-env", environment_id="env"), C("sub-tool", tool="synthetic"), C("sub-scope", data_scope="synthetic")]
    assert all(r["reasons"] for r in O.feasible_candidates(goal, sub)[1]) and O.feasible_candidates(goal, sub)[0] == []
    # expiring goal with no clock refuses everything; unparseable clock/expiry likewise
    exp = {**GOAL, "expires_at": "2026-12-31T00:00:00Z"}
    assert O.feasible_candidates(exp, [C("x")])[1][0]["reasons"] == ["goal_contract_expiry_unchecked"]
    assert O.feasible_candidates(exp, [C("x")], now="not-a-time")[1][0]["reasons"] == ["goal_contract_expiry_unparseable"]
    assert O.run_trials(ARMS, exp, "random", 1)["stop_reason"] == "no_feasible" and O.run_trials(ARMS, exp, "random", 1, now="2026-12-06T00:00:00Z")["trials"] == 10
    # arm/run input validation
    for bad_arms in ([], [arm("a", "F", 1.5)], [arm("a", "F", True)], [arm("a", "F", 0.5), arm("a", "F", 0.5)], [{"id": ""}]):
        with pytest.raises(O.ObserverError): O.run_trials(bad_arms, goal, "random", 1)
    with pytest.raises(O.ObserverError): O.run_trials(ARMS, goal, "random", 1, max_trials=0)


def test_unknown_cost_stays_null_and_is_never_run(goal, store):
    arms = [arm("unk.F1", "F1", 0.99, cost=None), arm("env.F1", "F1", 0.99, env="prod"), arm("good.F1", "F1", 0.5, cost=2.0)]
    for name in O.SELECTORS:
        r = O.run_trials(arms, goal, name, seed=3, budget_gpu_h=7.0)
        assert set(r["picks"]) == {"good.F1"} and r["spent_gpu_h"] == 6.0 and r["trials"] == 3 and r["stop_reason"] == "budget_exhausted"
        assert {x["id"]: x["reasons"] for x in r["refused_static"]} == {"unk.F1": ["unknown_cost"], "env.F1": ["environment_not_allowed"]}
    none = O.run_trials([arms[0]], goal, "thompson", seed=1)
    assert none["trials"] == 0 and none["spent_gpu_h"] == 0.0 and none["yield_per_gpu_h"] is None and none["stop_reason"] == "no_feasible"  # no invented 0 / inf
    _commit(store, a=arms[0], pid="e1:unk")
    assert R.get_record(store, "hypothesis", "e1:unk#h1")["resource_cost"] == {"gpu_hours": None}


# ---------------------------------------------------------------- matched-budget selectors
def test_selectors_are_matched_deterministic_and_budget_bounded(goal):
    assert O._draws(ARMS, 4, 5) == O._draws(ARMS, 4, 5) and O._draws(ARMS, 4, 5) != O._draws(ARMS, 5, 5)
    rr = O.run_trials(ARMS, goal, "round_robin", seed=1, budget_gpu_h=10.0)
    assert rr["picks"] == sorted(a["id"] for a in ARMS) * 2 and rr["trials"] == 10
    r1, r2 = O.run_trials(ARMS, goal, "random", 7, budget_gpu_h=10.0), O.run_trials(ARMS, goal, "random", 7, budget_gpu_h=10.0)
    assert r1 == r2 and r1["picks"] != O.run_trials(ARMS, goal, "random", 8, budget_gpu_h=10.0)["picks"]
    seeds = list(range(30))
    cmp_ = O.compare_selectors(ARMS, goal, seeds, budget_gpu_h=10.0)
    assert cmp_["matched"] and cmp_["max_spent_gpu_h"] <= 10.0 and cmp_["label"] == "engineering-synthetic"
    assert set(cmp_["per_selector"]) == set(O.SELECTORS)
    # learning selectors exploit the strong arm: clear gap over the exploration-only baselines on this fixed synthetic table
    ps = cmp_["per_selector"]
    assert ps["thompson"]["mean_yield_per_gpu_h"] > ps["random"]["mean_yield_per_gpu_h"] and ps["prediction_ranked"]["mean_yield_per_gpu_h"] > ps["round_robin"]["mean_yield_per_gpu_h"]
    h = cmp_["headline"]
    assert h["pair"] == "prediction_ranked_vs_thompson" and h["n_seeds"] == 30 and h["wins"] + h["losses"] + h["ties"] == 30
    assert h["verdict"] == "inconclusive" or (h["sign_test_p"] <= 0.05 and h["verdict"] in ("prediction_ranked_ahead", "thompson_ahead"))
    few = O.compare_selectors(ARMS, goal, [0, 1, 2, 3, 4], budget_gpu_h=10.0)
    assert few["headline"]["verdict"] == "inconclusive"                      # < 20 seeds can never claim
    assert O._sign_p(30, 0) < 1e-6 and O._sign_p(5, 5) == 1.0 and O._sign_p(0, 0) == 1.0
    with pytest.raises(O.ObserverError): O.Selector("oracle", 1)


def test_trials_recorded_persist_restart_and_calibration(tmp_path, store, goal):
    r = O.run_trials(ARMS, goal, "round_robin", 5, budget_gpu_h=10.0, store=store, experiment_id="e1")
    n = r["trials"]
    assert n == 10 and r["stop_reason"] == "budget_exhausted" and r["synthetic"] is True and "Bernoulli" in r["scope"]
    rep = O.calibration_report(store, "e1")
    assert rep["n"] == n and rep["scope"] == "engineering-synthetic" and rep["origins"] == {"simulated": n}
    assert rep["model"]["ece"] is None and rep["calibrated_claim"] is False and sum(b["n"] for b in rep["model"]["reliability"]) == n
    assert rep["baseline_half"]["brier"] is not None and rep["baseline_base_rate"]["brier"] is not None
    assert rep["base_rate_cold_start"] == 2                                     # first outcome of each family has no history -> 0.5 and counted
    assert rep["model"]["brier"] == pytest.approx(r["prediction_score"]["brier"])
    assert isinstance(rep["beats_half_brier"], bool) and isinstance(rep["beats_base_rate_brier"], bool)
    for i in range(n): assert O.verify_prediction(store, f"e1:round_robin.s5.t{i:04d}") == []
    before = counts(store)
    again = O.run_trials(ARMS, goal, "round_robin", 5, budget_gpu_h=10.0, store=store, experiment_id="e1")   # idempotent re-run
    assert again["picks"] == r["picks"] and counts(store) == before
    store.db.close()
    reopened = Store(tmp_path / "s")                                           # restart
    assert O.calibration_report(reopened, "e1") == rep and counts(reopened) == before
    with pytest.raises(O.ObserverError): O.run_trials(ARMS, goal, "round_robin", 5, store=reopened)   # experiment id required
    # a second selector/seed in the SAME experiment shares arms and n but not predictions: belief snapshots are per prediction, nothing collides
    O.run_trials(ARMS, goal, "thompson", 6, budget_gpu_h=10.0, store=reopened, experiment_id="e1")
    assert O.calibration_report(reopened, "e1")["n"] == 20 and len({i for i in R.list_ids(reopened, "belief_state")}) == 20
    assert all(R.get_record(reopened, "episode", i)["origin"] == "simulated" for i in R.list_ids(reopened, "episode"))


def test_calibration_report_beats_nothing_when_predictor_is_constant(store, goal):
    # a belief that never moves cannot beat the family base rate: report must say so, not 'calibrated'
    for i, y in enumerate([1, 1, 1, 0, 1, 1, 0, 1]):
        pid = f"e1:c{i}"
        O.commit_prediction(store, prediction_id=pid, experiment_id="e1", arm=ARMS[0], goal_id="g1", belief={"alpha": 1.0, "beta": 1.0, "n": 0, "evidence_digest": None},
                            p=0.1, selector_revision="const-v1", reason="constant 0.1")
        _episode(store, f"ec{i}", verdict="passed" if y else "failed")
        O.record_outcome(store, pid, "pass" if y else "fail", f"ec{i}", "simulated")
    rep = O.calibration_report(store, "e1")
    assert rep["n"] == 8 and rep["beats_half_brier"] is False and rep["beats_base_rate_brier"] is False and rep["model"]["ece"] is None


# ---------------------------------------------------------------- mock instrument
def test_mock_instrument_discovery_alignment_denied_action_reset(tmp_path):
    inst = O.MockInstrument(seed=11, session_id="sess-1")
    caps = inst.discover()
    assert caps["supported_actions"] == [] and caps["safety_state"] == "actuators_disabled" and "imu" in caps["sensors"] and caps["calibration_status"] == "mock_only_unverified"
    ev = inst.observe(2_000_000_000)
    clean = O.align_timestamps(ev)
    assert clean["offset_s"] == 0.0 and clean["max_residual_s"] == 0.0 and clean["flagged_sequences"] == [] and clean["ordered"] and clean["n"] == len(ev)
    # skewed host clock + one jittery arrival: offset recovered, the outlier is flagged
    skew = [dataclasses.replace(e, host_receive_time=e.source_time + 0.25 + (0.1 if e.sequence == 7 else 0.0)) for e in ev]
    al = O.align_timestamps(skew)
    assert al["offset_s"] == pytest.approx(0.25) and al["flagged_sequences"] == [7] and al["ordered"]
    assert O.align_timestamps(list(reversed(ev)))["ordered"] is False
    assert O.align_timestamps([]) == {"n": 0, "offset_s": None, "max_residual_s": None, "flagged_sequences": [], "ordered": True}
    # real action path stays closed
    res = inst.request_action({"type": "drive", "speed": 1.0})
    assert res["status"] == "denied" and inst.actions_applied == 0 and inst.entries[-1]["t"] == "action" and inst.entries[-1]["result"] == "denied"
    inst.log_outcome("episode_done", verdict="n/a")
    first = [(e.sequence, e.sensor_id, e.values) for e in ev[:20]]
    inst.reset()
    again = inst.observe(2_000_000_000)
    assert [(e.sequence, e.sensor_id, e.values) for e in again[:20]] == first   # recoverable, reproducible stream
    assert inst.entries[-len(again) - 1]["t"] == "reset"
    s = Store(tmp_path / "i")
    inst.flush(s, "log-1")
    assert inst.flush(s, "log-1")["duplicate"] is True and O.verify_instrument_log(s, "log-1")
    inst.request_action({"type": "stop_everything"})
    with pytest.raises(R.RecordConflict): inst.flush(s, "log-1")                # logs are immutable; new content needs a new id
    s.db.close()
    s2 = Store(tmp_path / "i")
    assert O.verify_instrument_log(s2, "log-1") and R.get_record(s2, "instrument_log", "log-1")["entries"][-1]["t"] == "obs" and any(e["t"] == "outcome" for e in R.get_record(s2, "instrument_log", "log-1")["entries"])
    R.put_record(s2, "instrument_log", {"log_id": "bad", "session_id": "x", "entries": [{"t": "action", "result": "applied"}], "chain_sha256": O._sha(["0" * 64, {"t": "action", "result": "applied"}])})
    assert O.verify_instrument_log(s2, "bad") is False                          # a log claiming an applied action fails verification


def test_mock_dropout_is_explicit_not_invented():
    inst = O.MockInstrument(seed=2, dropouts={("ultrasonic", 3)})
    ev = inst.observe(1_000_000_000)
    drops = [e for e in ev if e.quality_flags == ("dropout",)]
    assert len(drops) == 1 and drops[0].values is None and drops[0].missing_mask == ("range_m",)
    assert any(x["missing"] == ["range_m"] and "dropout" in x["flags"] for x in inst.entries if x["t"] == "obs")


def test_arbitrary_prediction_ids_cannot_reuse_an_episode(store):
    # no naming convention: ids need not start with the experiment id, so the duplicate-episode scan must cover every outcome record
    _commit(store, pid="p1"); _commit(store, pid="p2")
    _episode(store, "shared-ep")
    O.record_outcome(store, "p1", "pass", "shared-ep", "simulated")
    assert R.get_record(store, "prediction_outcome", "p1#outcome") is not None and R.list_ids(store, "prediction_outcome", "e1:") == []      # invisible to an experiment-prefix scan
    with pytest.raises(O.ObserverError, match="already backs prediction 'p1'"): O.record_outcome(store, "p2", "pass", "shared-ep", "simulated")
    assert R.get_record(store, "prediction_outcome", "p2#outcome") is None
    _episode(store, "own-ep")
    assert O.record_outcome(store, "p2", "pass", "own-ep", "simulated")["duplicate"] is False
    assert O.record_outcome(store, "p1", "pass", "shared-ep", "simulated")["duplicate"] is True                                             # same pair stays idempotent
