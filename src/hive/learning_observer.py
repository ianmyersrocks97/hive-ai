"""PA-06 / A4: predictive experimentation, selector baselines and user-directed curiosity, on the EXISTING Store (no daemon, DB or authority).

Reused seams: learning_records (kinds register at import; put_record/get_record/record_seq/list_ids; the existing `prediction` and
`goal_contract` kinds), Store.put_artifact/read_artifact via those, sensing.MockG01Adapter/ActionDenied (no hardware, actuators deny).
Engineering-synthetic fixtures. `run_trials`/`compare_selectors` DRAW Bernoulli outcomes from a hidden synthetic `p_true` (labelled synthetic); they never
consume real episodes. Only commit_prediction / record_outcome / calibration_report accept episodes (observed ones included), and only an episode stored
AFTER the prediction, in the same experiment/goal. Nothing here is a measured HIVE learning result.

Contract:
  * a prediction (+ per-prediction belief snapshot + versioned hypothesis) is committed in ONE transaction BEFORE its outcome and carries a hash over its
    content; outcomes are separate immutable records that must reference an existing, hash-valid prediction AND an episode stored after it;
  * costs/budgets are finite numbers >= 0 (bool refused); unknown cost stays null; ZERO cost is refused (no divide, no free infinite loop); budget overrides
    cannot exceed the goal contract; an expiring goal with no clock refuses everything; cloud_spend must be declared (unknown is not 0);
  * proposals outside the goal contract (environment/tool/data scope/budget, paid, publish, objective rewrite) are refused AND logged;
  * ECE is reported only for n >= 100; smaller n gets the reliability counts only.
"""
from __future__ import annotations

import hashlib
import math
import random
import statistics
from math import comb

from . import learning_records as R
from .learning_records import Kind, register_kind, _str, _enum, _int, _num, _hex, _strs, _any, _obj
from .storage import _json

ECE_MIN_N = 100
EPS = 1e-15  # log-loss probability clip (documented, not hidden)
SELECTORS = ("random", "round_robin", "thompson", "prediction_ranked")
INFO_BONUS = 0.5  # prediction_ranked: score = (posterior mean + INFO_BONUS * posterior std) / cost


class ObserverError(ValueError):
    pass


def _sha(obj): return hashlib.sha256(_json(obj).encode()).hexdigest()


# ---------------------------------------------------------------- record kinds (registered on the shared learning_records registry)
register_kind("belief_state", Kind("belief_id", {
    "belief_id": (_str(False), R._REQ), "prediction_id": (_str(), None), "experiment_id": (_str(), None), "arm_id": (_str(False), R._REQ), "change_target": (_str(), None),
    "task_family": (_str(), None), "alpha": (_num(False, 0, None, True), R._REQ), "beta": (_num(False, 0, None, True), R._REQ),
    "n": (_int(0, null=False), R._REQ), "evidence_digest": (_hex(64), None)}))
register_kind("hypothesis", Kind("hypothesis_id", {
    "hypothesis_id": (_str(False), R._REQ), "version": (_int(1, null=False), 1), "parent_hypothesis_id": (_str(), None), "goal_id": (_str(), None),
    "prediction_id": (_str(False), R._REQ), "belief_id": (_str(False), R._REQ), "candidate_action": (_any, None),
    "predicted_outcome": (_enum("pass", "fail"), R._REQ), "predicted_pass_probability": (_num(False, 0.0, 1.0), R._REQ),
    "uncertainty": (_num(True, 0), None), "info_gain_reason": (_str(), None),
    "resource_cost": (_obj({"gpu_hours": _num(True, 0)}), {"gpu_hours": None}), "risk": (_str(), None), "distinguishing_evidence": (_strs, [])}))
register_kind("prediction_outcome", Kind("outcome_id", {
    "outcome_id": (_str(False), R._REQ), "prediction_id": (_str(False), R._REQ), "committed_hash": (_hex(64, False), R._REQ),
    "outcome": (_enum("pass", "fail"), R._REQ), "episode_id": (_str(False), R._REQ), "origin": (_enum(*R.ORIGINS), R._REQ), "lineage_binding": (_enum("candidate_id", "experiment_only"), R._REQ),
    "predicted_pass_probability": (_num(False, 0.0, 1.0), R._REQ), "brier": (_num(False, 0.0, 1.0), R._REQ), "log_loss": (_num(False, 0.0), R._REQ)}))
register_kind("learning_proposal", Kind("proposal_id", {
    "proposal_id": (_str(False), R._REQ), "goal_id": (_str(False), R._REQ), "goal_statement_sha256": (_hex(64), None), "source_signal": (_any, None),
    "status": (_enum("feasible", "refused"), R._REQ), "refusal_reasons": (_strs, [])}))
register_kind("instrument_log", Kind("log_id", {
    "log_id": (_str(False), R._REQ), "session_id": (_str(False), R._REQ), "device_id": (_str(), None), "entries": (_any, []),
    "chain_sha256": (_hex(64, False), R._REQ), "scope": (_enum("mock_synthetic"), "mock_synthetic")}))


# ---------------------------------------------------------------- scoring
def beta_stats(a, b):
    return a / (a + b), math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))


def score(pairs):
    """pairs [(p, y)] y in {0,1} -> Brier, log loss, 10-bin reliability counts; ECE only when n >= 100 (else null)."""
    n = len(pairs)
    for p, y in pairs:
        if not (0.0 <= p <= 1.0) or y not in (0, 1): raise ObserverError(f"bad (p, y): {p!r}, {y!r}")
    bins = [{"lo": i / 10, "hi": (i + 1) / 10, "n": 0, "p_sum": 0.0, "y_sum": 0} for i in range(10)]
    for p, y in pairs:
        b = bins[min(int(p * 10), 9)]
        b["n"] += 1; b["p_sum"] += p; b["y_sum"] += y
    rel = [{"lo": b["lo"], "hi": b["hi"], "n": b["n"], "mean_p": b["p_sum"] / b["n"] if b["n"] else None,
            "observed_rate": b["y_sum"] / b["n"] if b["n"] else None} for b in bins]
    out = {"n": n, "brier": None, "log_loss": None, "reliability": rel, "ece": None, "ece_note": f"ECE needs n>={ECE_MIN_N}; reliability counts only below that"}
    if n:
        out["brier"] = sum((p - y) ** 2 for p, y in pairs) / n
        out["log_loss"] = -sum(math.log(min(max(p if y else 1 - p, EPS), 1.0)) for p, y in pairs) / n
    if n >= ECE_MIN_N:
        out["ece"] = sum(r["n"] / n * abs(r["mean_p"] - r["observed_rate"]) for r in rel if r["n"])
        out["ece_note"] = "10 equal-width bins"
    return out


# ---------------------------------------------------------------- goal-bound feasibility
def _finite(v, what, *, max_=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or (max_ is not None and v > max_):
        raise ObserverError(f"{what} must be a finite number >= 0" + (f" and <= {max_}" if max_ is not None else "") + f" (got {v!r})")
    return float(v)


def _goal(contract):
    """Schema-normalised goal contract (lists of strings only, so membership is exact, never substring)."""
    try: return R.validate("goal_contract", contract)
    except (R.RecordError, TypeError, AttributeError) as e: raise ObserverError(f"invalid goal_contract: {e}")


def _resolve_budget(goal, override):
    """Effective GPU-hour budget: the contract's, or an explicit override that may only be SMALLER. None = unspecified (nothing is feasible)."""
    cap = goal["resource_budget"]["gpu_hours"]
    if override is None: return cap
    if cap is None: raise ObserverError("a budget override cannot stand in for an unspecified goal budget")
    return _finite(override, "budget", max_=cap + 1e-9)


def _num_reason(v):
    """-> (value, reason): reason is None when v is a finite number >= 0 and not bool."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0: return None, "invalid"
    return float(v), None


def feasible_candidates(contract, candidates, remaining_gpu_h=None, now=None):
    """-> (feasible, refused). Candidate keys: id, environment_id, tool, data_scope, cost_gpu_h, cloud_spend, publish, objective.
    The contract is schema-validated first. Refusal reasons (all logged by callers): environment/tool/data scope not in the contract's exact lists,
    cloud_spend unknown/invalid/paid (must be declared 0), publish, objective rewrite, cost unknown/invalid/ZERO (unsupported by policy), no budget
    specified, over the remaining budget, and goal expiry (no clock for an expiring goal = unchecked = refused). `remaining_gpu_h` must not exceed
    the contract's gpu_hours."""
    goal = _goal(contract)
    cap = goal["resource_budget"]["gpu_hours"]
    if remaining_gpu_h is None: rem = cap
    else:
        if cap is None: raise ObserverError("a budget override cannot stand in for an unspecified goal budget")
        rem = _finite(remaining_gpu_h, "remaining_gpu_h", max_=cap + 1e-9)
    clock = None
    if goal["expires_at"] is not None:
        try: clock = "goal_contract_expiry_unchecked" if now is None else ("goal_contract_expired" if R._parse_time(now) >= R._parse_time(goal["expires_at"]) else None)
        except (ValueError, TypeError, AttributeError): clock = "goal_contract_expiry_unparseable"
    ok, refused = [], []
    for c in candidates:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"].strip(): raise ObserverError("every candidate needs a non-empty string id")
        why = []
        if not isinstance(c.get("environment_id"), str) or c["environment_id"] not in goal["allowed_environments"]: why.append("environment_not_allowed")
        if not isinstance(c.get("tool"), str) or c["tool"] not in goal["allowed_tools"]: why.append("tool_not_allowed")
        if not isinstance(c.get("data_scope"), str) or c["data_scope"] not in goal["data_scopes"]: why.append("data_scope_not_allowed")
        if c.get("cloud_spend") is None: why.append("cloud_spend_unknown")
        else:
            cs, bad = _num_reason(c["cloud_spend"])
            if bad: why.append("invalid_cloud_spend")
            elif cs > 0: why.append("paid_resource")
        if c.get("publish"): why.append("publish_not_allowed")
        if c.get("objective") not in (None, goal["statement"]): why.append("objective_redefinition")
        cost = c.get("cost_gpu_h")
        if cost is None: why.append("unknown_cost")
        else:
            cost, bad = _num_reason(cost)
            if bad: why.append("invalid_cost")
            elif cost == 0: why.append("zero_cost_unsupported")
            elif rem is None: why.append("budget_unspecified")
            elif cost > rem + 1e-12: why.append("over_budget")
        if clock: why.append(clock)
        (refused if why else ok).append({"id": c["id"], "reasons": why} if why else c)
    return ok, refused


def propose_learning_goals(store, goal_id, signals, now=None):
    """Turn failure classes / uncertainty / skill gaps / competence progress into proposals INSIDE the user's goal contract. Every proposal
    (feasible or refused) is logged as an immutable record tied to the goal statement hash; refusals carry reason codes. Idempotent."""
    goal = R.get_record(store, "goal_contract", goal_id)
    if goal is None: raise ObserverError(f"no goal_contract {goal_id!r}: nothing to bound proposals against")
    out = []
    for sig in signals:
        pid = f"{goal_id}:p{_sha([sig, now])[:16]}"  # evaluated AT a time: the same signal at another time is another proposal
        cand = {**sig, "id": pid, "cost_gpu_h": sig.get("gpu_hours")}
        ok, refused = feasible_candidates(goal, [cand], now=now)
        rec = {"proposal_id": pid, "goal_id": goal_id, "goal_statement_sha256": _sha(goal["statement"]) if goal["statement"] else None,
               "source_signal": sig, "status": "feasible" if ok else "refused", "refusal_reasons": refused[0]["reasons"] if refused else []}
        out.append({**R.put_record(store, "learning_proposal", rec), "status": rec["status"], "reasons": rec["refusal_reasons"]})
    return out


# ---------------------------------------------------------------- selectors (matched-budget baselines)
class Selector:
    """random / round_robin / thompson (Beta posterior, cost-blind) / prediction_ranked (posterior mean + info bonus per GPU-hour)."""
    def __init__(self, name, seed):
        if name not in SELECTORS: raise ObserverError(f"unknown selector {name!r}")
        self.name, self.rng, self.last = name, random.Random(f"{name}|{seed}"), None
        self.revision = f"{name}-v1"

    def pick(self, arms, beliefs):
        arms = sorted(arms, key=lambda a: a["id"])
        if self.name == "random": c = self.rng.choice(arms)
        elif self.name == "round_robin":
            c = next((a for a in arms if self.last is None or a["id"] > self.last), arms[0]); self.last = c["id"]
        elif self.name == "thompson": c = max(arms, key=lambda a: self.rng.betavariate(*beliefs[a["id"]]))
        else:
            def sc(a):
                m, s = beta_stats(*beliefs[a["id"]]); return (m + INFO_BONUS * s) / a["cost_gpu_h"]
            c = max(arms, key=sc)
        return c


def _draws(arms, seed, n):
    """Environment randomness fixed per (seed, arm, pull index): every selector faces the SAME outcome table (matched comparison)."""
    return {a["id"]: [random.Random(f"{seed}|{a['id']}|{k}").random() for k in range(n)] for a in arms}


# ---------------------------------------------------------------- prediction records
def _hash_prediction(prediction_id, experiment_id, arm_id, family, p, selector_revision, belief_id, belief):
    return _sha({"prediction_id": prediction_id, "experiment_id": experiment_id, "candidate_id": arm_id, "task_family": family, "p": p,
                 "selector_revision": selector_revision, "belief_id": belief_id, "belief": [belief["alpha"], belief["beta"], belief["n"]]})


def commit_prediction(store, *, prediction_id, experiment_id, arm, goal_id, belief, p, selector_revision, reason, version=1, parent_hypothesis_id=None):
    """One atomic batch: per-prediction belief snapshot (`<prediction_id>#belief`, so runs/selectors/seeds can never collide) + prediction (content
    hash over id/experiment/candidate/family/p/selector/belief, outcome null) + versioned hypothesis. Immutable: same id with different content raises
    RecordConflict; identical content is an idempotent duplicate."""
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0.0 <= p <= 1.0: raise ObserverError(f"p must be a probability in [0, 1] (got {p!r})")
    bid = f"{prediction_id}#belief"
    h = _hash_prediction(prediction_id, experiment_id, arm["id"], arm.get("task_family"), p, selector_revision, bid, belief)
    _, std = beta_stats(belief["alpha"], belief["beta"])
    out = R.put_records(store, [
        ("belief_state", {"belief_id": bid, "prediction_id": prediction_id, "experiment_id": experiment_id, "arm_id": arm["id"], "change_target": arm.get("change_target"),
                          "task_family": arm.get("task_family"), "alpha": belief["alpha"], "beta": belief["beta"], "n": belief["n"], "evidence_digest": belief.get("evidence_digest")}),
        ("prediction", {"prediction_id": prediction_id, "experiment_id": experiment_id, "candidate_id": arm["id"], "task_family": arm.get("task_family"),
                        "predicted_pass_probability": p, "committed_hash": h, "observed_outcome": None, "brier": None, "selector_revision": selector_revision}),
        ("hypothesis", {"hypothesis_id": f"{prediction_id}#h{version}", "version": version, "parent_hypothesis_id": parent_hypothesis_id, "goal_id": goal_id,
                        "prediction_id": prediction_id, "belief_id": bid, "candidate_action": {"arm_id": arm["id"], "change_target": arm.get("change_target"), "task_family": arm.get("task_family")},
                        "predicted_outcome": "pass" if p >= 0.5 else "fail", "predicted_pass_probability": p, "uncertainty": std, "info_gain_reason": reason,
                        "resource_cost": {"gpu_hours": arm.get("cost_gpu_h")}, "risk": None, "distinguishing_evidence": [f"outcome of {arm['id']} under {experiment_id}"]})])
    return {"prediction_id": prediction_id, "committed_hash": h, "belief_id": bid, "refs": [o["ref"] for o in out], "duplicate": all(o["duplicate"] for o in out)}


def revise_hypothesis(store, hypothesis_id, **changes):
    """New immutable hypothesis version linked to its parent; the committed prediction and the old version are untouched."""
    old = R.get_record(store, "hypothesis", hypothesis_id)
    if old is None: raise ObserverError(f"unknown hypothesis {hypothesis_id!r}")
    new = {**old, **changes, "version": old["version"] + 1, "parent_hypothesis_id": hypothesis_id, "hypothesis_id": f"{old['prediction_id']}#h{old['version'] + 1}"}
    return R.put_record(store, "hypothesis", new)


def verify_prediction(store, prediction_id):
    """Problems (empty = ok): hash recomputes from the stored prediction AND its belief snapshot; outcome still null; belief belongs to this
    prediction; any recorded outcome was sequenced after the prediction."""
    pred = R.get_record(store, "prediction", prediction_id)
    if pred is None: return [f"no prediction {prediction_id!r}"]
    hyp = R.get_record(store, "hypothesis", f"{prediction_id}#h1")
    if hyp is None: return ["missing first hypothesis version"]
    bad, bel = [], R.get_record(store, "belief_state", hyp["belief_id"])
    if bel is None: bad.append("missing belief snapshot")
    elif bel["prediction_id"] != prediction_id: bad.append("belief snapshot belongs to another prediction")
    else:
        h = _hash_prediction(prediction_id, pred["experiment_id"], pred["candidate_id"], pred["task_family"], pred["predicted_pass_probability"], pred["selector_revision"], hyp["belief_id"], bel)
        if h != pred["committed_hash"]: bad.append("committed_hash does not recompute")
    if pred["observed_outcome"] is not None: bad.append("committed prediction carries an outcome")
    if R.get_record(store, "prediction_outcome", prediction_id + "#outcome") is not None and not (R.record_seq(store, "prediction", prediction_id) < R.record_seq(store, "prediction_outcome", prediction_id + "#outcome")):
        bad.append("outcome recorded before prediction")
    return bad


def record_outcome(store, prediction_id, outcome, episode_id, origin):
    """Attach the independently evaluated outcome. Refused: no hash-valid committed prediction; unresolved outcome; the episode is missing, was stored
    BEFORE (or without a sequence after) the prediction, belongs to another experiment/goal/family/candidate, disagrees on origin or verdict, or already
    backs a different prediction's outcome. Same call again = idempotent; a different outcome = RecordConflict."""
    if outcome not in ("pass", "fail"): raise ObserverError(f"outcome {outcome!r} is not a resolved pass/fail; inconclusive runs are not scored")
    bad = verify_prediction(store, prediction_id)
    if bad: raise ObserverError(f"no valid committed prediction: {bad}")
    pred = R.get_record(store, "prediction", prediction_id)
    hyp = R.get_record(store, "hypothesis", f"{prediction_id}#h1")
    ep = R.get_record(store, "episode", episode_id)
    if ep is None: raise ObserverError(f"episode {episode_id!r} is not stored; outcomes link to an episode record")
    ep_seq, pred_seq = R.record_seq(store, "episode", episode_id), R.record_seq(store, "prediction", prediction_id)
    if ep_seq is None or pred_seq is None or ep_seq <= pred_seq:
        raise ObserverError("episode was stored before the prediction was committed: a pre-existing result cannot be called a prediction")
    if pred["experiment_id"] is None or ep["experiment_id"] != pred["experiment_id"]: raise ObserverError("episode experiment_id differs from the prediction's")
    if hyp["goal_id"] != ep["goal_id"]: raise ObserverError("episode goal_id differs from the prediction's goal")
    if ep["origin"] != origin: raise ObserverError(f"origin mismatch: episode {ep['origin']!r} vs outcome {origin!r}")
    if ep["task_family"] != pred["task_family"]: raise ObserverError("episode task_family differs from the prediction")
    ep_cand = ep.get("candidate_id")  # PA02 may add candidate_id to the episode schema; bind to it as soon as it exists
    if ep_cand is not None and ep_cand != pred["candidate_id"]: raise ObserverError("episode candidate_id differs from the prediction's candidate")
    if {"passed": "pass", "failed": "fail"}.get(ep["verdict"]) != outcome: raise ObserverError(f"episode verdict {ep['verdict']!r} does not support outcome {outcome!r}")
    for oid in R.list_ids(store, "prediction_outcome"):  # ALL outcomes: prediction ids are arbitrary (no naming convention). ponytail: linear scan; index by episode past ~10^4 outcomes
        o = R.get_record(store, "prediction_outcome", oid)
        if o["episode_id"] == episode_id and o["prediction_id"] != prediction_id: raise ObserverError(f"episode {episode_id!r} already backs prediction {o['prediction_id']!r}")
    p, y = pred["predicted_pass_probability"], 1 if outcome == "pass" else 0
    s = score([(p, y)])
    return R.put_record(store, "prediction_outcome", {"outcome_id": prediction_id + "#outcome", "prediction_id": prediction_id, "committed_hash": pred["committed_hash"],
                                                      "outcome": outcome, "episode_id": episode_id, "origin": origin, "lineage_binding": "candidate_id" if ep_cand is not None else "experiment_only",
                                                      "predicted_pass_probability": p, "brier": s["brier"], "log_loss": s["log_loss"]})


def calibration_report(store, experiment_id):
    """Predicted-vs-observed from stored records, in outcome order, against the 0.5 and historical-pass-rate baselines. The base rate for each
    outcome uses only EARLIER outcomes of the same task family (cold start falls back to 0.5 and is counted)."""
    rows = []
    for oid in R.list_ids(store, "prediction_outcome", experiment_id + ":"):
        o, pid = R.get_record(store, "prediction_outcome", oid), oid[:-len("#outcome")]
        rows.append((R.record_seq(store, "prediction_outcome", oid), o, R.get_record(store, "prediction", pid)["task_family"]))
    rows.sort(key=lambda r: r[0])
    hist, model, half, base, cold, origins = {}, [], [], [], 0, {}
    for _seq, o, fam in rows:
        y = 1 if o["outcome"] == "pass" else 0
        h = hist.setdefault(fam, [0, 0])
        if h[1]: base.append((h[0] / h[1], y))
        else: base.append((0.5, y)); cold += 1
        model.append((o["predicted_pass_probability"], y)); half.append((0.5, y)); h[0] += y; h[1] += 1
        origins[o["origin"]] = origins.get(o["origin"], 0) + 1
    m, h5, br = score(model), score(half), score(base)
    beat = lambda a, b: None if a["brier"] is None else a["brier"] < b["brier"]
    return {"experiment_id": experiment_id, "n": len(rows), "model": m, "baseline_half": h5, "baseline_base_rate": br, "base_rate_cold_start": cold,
            "beats_half_brier": beat(m, h5), "beats_base_rate_brier": beat(m, br), "origins": origins,
            "scope": "engineering-synthetic" if origins and all(k in R.SYNTHETIC_ORIGINS for k in origins) else "contains observed/replayed episodes",
            "calibrated_claim": False if m["ece"] is None else None}


# ---------------------------------------------------------------- matched-budget trial runner / selector comparison
def run_trials(arms, contract, selector_name, seed, *, budget_gpu_h=None, store=None, experiment_id=None, max_trials=500, now=None):
    """SYNTHETIC sequential selection under one GPU-hour budget: outcomes are Bernoulli draws from each arm's hidden `p_true` (never real episodes).
    Arms: id, change_target, task_family, environment_id, tool, data_scope, cost_gpu_h (> 0), cloud_spend (declared 0), p_true in [0, 1]. Only feasible
    arms (goal-bound, known positive cost, fits the remaining budget, which may not exceed the contract's) are eligible. With `store`, every trial
    commits prediction -> simulated episode -> outcome records (idempotent across reruns); episodes are labelled origin=simulated."""
    if store is not None and not experiment_id: raise ObserverError("experiment_id is required when recording to a store")
    if type(max_trials) is not int or max_trials < 1: raise ObserverError("max_trials must be an integer >= 1")
    goal = _goal(contract)
    if not isinstance(arms, (list, tuple)) or not arms: raise ObserverError("arms must be a non-empty list")
    ids = [a.get("id") if isinstance(a, dict) else None for a in arms]
    if any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(ids)) != len(ids): raise ObserverError("arm ids must be unique non-empty strings")
    for a in arms:
        pt = a.get("p_true")
        if isinstance(pt, bool) or not isinstance(pt, (int, float)) or not 0.0 <= pt <= 1.0: raise ObserverError(f"arm {a['id']!r}: p_true must be a probability in [0, 1]")
    budget = _resolve_budget(goal, budget_gpu_h)
    sel = Selector(selector_name, seed)
    draws, pulls = _draws(arms, seed, max_trials), {a["id"]: 0 for a in arms}
    bel = {a["id"]: [1.0, 1.0] for a in arms}
    spent, succ, pairs, var_red, trials, stop = 0.0, 0, [], 0.0, [], "max_trials"
    left = lambda: None if budget is None else max(0.0, budget - spent)
    _, refused0 = feasible_candidates(goal, arms, left(), now)
    for t in range(max_trials):
        feas, _ = feasible_candidates(goal, arms, left(), now)
        if not feas: stop = "budget_exhausted" if len(refused0) < len(arms) else "no_feasible"; break
        arm = sel.pick(feas, {k: tuple(v) for k, v in bel.items()})
        a, b = bel[arm["id"]]
        p, y = a / (a + b), 1 if draws[arm["id"]][pulls[arm["id"]]] < arm["p_true"] else 0
        tid = f"{experiment_id or 'exp'}:{selector_name}.s{seed}.t{t:04d}"
        if store is not None:
            commit_prediction(store, prediction_id=tid, experiment_id=experiment_id, arm=arm, goal_id=goal["goal_id"], belief={"alpha": a, "beta": b, "n": pulls[arm["id"]], "evidence_digest": None},
                              p=p, selector_revision=sel.revision, reason=f"posterior std {beta_stats(a, b)[1]:.4f} on {arm['id']}")
            R.put_episode(store, {"episode_id": tid, "goal_id": goal["goal_id"], "environment_id": arm["environment_id"], "task_family": arm["task_family"], "task_variant": tid,
                                  "partition": "synthetic_development", "seed": seed, "origin": "simulated", "verdict": "passed" if y else "failed", "experiment_id": experiment_id})
            record_outcome(store, tid, "pass" if y else "fail", tid, "simulated")
        v0 = beta_stats(a, b)[1] ** 2
        bel[arm["id"]] = [a + y, b + 1 - y]
        var_red += v0 - beta_stats(*bel[arm["id"]])[1] ** 2
        pulls[arm["id"]] += 1; spent += arm["cost_gpu_h"]; succ += y; pairs.append((p, y)); trials.append((arm["id"], y))
    return {"selector": selector_name, "seed": seed, "synthetic": True, "scope": "engineering-synthetic: Bernoulli outcomes drawn from p_true, not observed episodes",
            "budget_gpu_h": budget, "spent_gpu_h": spent, "trials": len(trials), "verified_improvements": succ,
            "yield_per_gpu_h": succ / spent if spent > 0 else None, "variance_reduction": var_red, "stop_reason": stop,
            "refused_static": refused0, "prediction_score": score(pairs), "picks": [t[0] for t in trials]}


def _sign_p(w, l):
    n = w + l
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, k) for k in range(min(w, l) + 1)) / 2 ** n)


def compare_selectors(arms, contract, seeds, *, budget_gpu_h=None, names=SELECTORS):
    """Same arms, budget and per-seed outcome tables for every selector. The headline pair is prediction_ranked vs thompson on yield per GPU-hour;
    a verdict other than 'inconclusive' needs >= 20 seeds AND an exact two-sided sign test p <= 0.05. Synthetic environment: shows the machinery."""
    runs = {n: [run_trials(arms, contract, n, s, budget_gpu_h=budget_gpu_h) for s in seeds] for n in names}
    mean = lambda xs: statistics.fmean(xs) if xs else None
    agg = {n: {"mean_yield_per_gpu_h": mean([r["yield_per_gpu_h"] for r in rs if r["yield_per_gpu_h"] is not None]),
               "mean_verified_improvements": mean([r["verified_improvements"] for r in rs]), "mean_spent_gpu_h": mean([r["spent_gpu_h"] for r in rs]),
               "mean_variance_reduction": mean([r["variance_reduction"] for r in rs])} for n, rs in runs.items()}
    head = None
    if "prediction_ranked" in runs and "thompson" in runs:
        d = [(a["yield_per_gpu_h"] or 0) - (b["yield_per_gpu_h"] or 0) for a, b in zip(runs["prediction_ranked"], runs["thompson"])]
        w, l = sum(x > 0 for x in d), sum(x < 0 for x in d)
        p = _sign_p(w, l)
        head = {"pair": "prediction_ranked_vs_thompson", "n_seeds": len(d), "wins": w, "losses": l, "ties": len(d) - w - l, "sign_test_p": p,
                "mean_diff": mean(d), "verdict": "inconclusive" if len(d) < 20 or p > 0.05 else ("prediction_ranked_ahead" if w > l else "thompson_ahead")}
    return {"matched": True, "label": "engineering-synthetic", "budget_gpu_h": budget_gpu_h, "seeds": list(seeds), "per_selector": agg, "headline": head,
            "max_spent_gpu_h": max(r["spent_gpu_h"] for rs in runs.values() for r in rs), "runs": runs}


# ---------------------------------------------------------------- mock instrument (sensor discovery, time alignment, denied action, reset)
def align_timestamps(events, tol_s=0.005):
    """Estimate the device->host clock offset (median of host_receive - source), per-event residuals, and ordering health. n=0 -> null offset."""
    if not events: return {"n": 0, "offset_s": None, "max_residual_s": None, "flagged_sequences": [], "ordered": True}
    off = statistics.median(e.host_receive_time - e.source_time for e in events)
    res = [(e.sequence, abs(e.host_receive_time - e.source_time - off)) for e in events]
    mono = all(a.monotonic_time_ns <= b.monotonic_time_ns for a, b in zip(events, events[1:]))
    seqs = [e.sequence for e in events]
    return {"n": len(events), "offset_s": off, "max_residual_s": max(r for _, r in res), "flagged_sequences": [s for s, r in res if r > tol_s],
            "ordered": mono and seqs == sorted(seqs), "tolerance_s": tol_s}


class MockInstrument:
    """Wraps the existing MockG01Adapter. Logs observation/action/outcome entries into a hash chain; every action request is denied (never applied);
    reset() recreates the adapter from the same seed so the stream is reproducible."""
    def __init__(self, seed=0, session_id="mock-session", dropouts=()):
        from .sensing.adapter import MockG01Adapter
        self._mk = lambda: MockG01Adapter(seed=seed, episode_id=session_id, dropouts=dropouts)
        self.adapter, self.session_id, self.entries, self.actions_applied = self._mk(), session_id, [], 0

    def discover(self):
        m = self.adapter.discover()
        return {"device_id": m.device_id, "sensors": list(m.sensors), "update_rates": dict(m.update_rates), "calibration_ids": dict(m.calibration_ids),
                "supported_actions": list(m.supported_actions), "safety_state": m.safety_state, "data_access": m.data_access, "calibration_status": "mock_only_unverified"}

    def observe(self, duration_ns):
        ev = self.adapter.observe(duration_ns)
        for e in ev: self.entries.append({"t": "obs", "seq": e.sequence, "sensor": e.sensor_id, "mono_ns": e.monotonic_time_ns, "source_time": e.source_time,
                                          "missing": list(e.missing_mask), "flags": list(e.quality_flags)})
        return ev

    def request_action(self, action):
        from .sensing.adapter import ActionDenied
        try: self.adapter.request_action(action)
        except ActionDenied as e: self.entries.append({"t": "action", "action": action, "result": "denied", "reason": str(e)}); return {"status": "denied", "reason": str(e)}
        self.actions_applied += 1  # unreachable with the mock; would be a safety violation, surfaced by tests
        raise ObserverError("mock instrument applied an action: safety violation")

    def log_outcome(self, label, **detail):
        self.entries.append({"t": "outcome", "label": label, **detail})

    def reset(self):
        self.adapter.stop(); self.adapter = self._mk(); self.entries.append({"t": "reset", "recovered_from": "seeded_mock"})

    def chain(self):
        h = "0" * 64
        for e in self.entries: h = _sha([h, e])
        return h

    def flush(self, store, log_id):
        return R.put_record(store, "instrument_log", {"log_id": log_id, "session_id": self.session_id, "device_id": "mock-g01", "entries": list(self.entries), "chain_sha256": self.chain()})


def verify_instrument_log(store, log_id):
    rec = R.get_record(store, "instrument_log", log_id)
    h = "0" * 64
    for e in rec["entries"]: h = _sha([h, e])
    return h == rec["chain_sha256"] and all(e.get("result") == "denied" for e in rec["entries"] if e["t"] == "action")
