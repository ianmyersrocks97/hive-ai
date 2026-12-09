"""PA-08 / A5: improver lineage, descendant-yield ledger, matched improver comparison, contained organizational-policy fixtures.

Reused seams: learning_records (kinds register at import; put_record/get_record/list_ids/record_seq; the existing `candidate` record is
cross-checked when present), Store.put_artifact/read_artifact (immutable artifacts/<sha>.json refs), optional hive.lineage genome link.
No scheduler, database or promotion authority: nothing here promotes, edits an improver or touches evaluation/authorization state.

Contract (engineering-synthetic unless fed real records):
  * improvers are EXTERNALLY authored versioned records (`authored_by` = outside:<name>); there is no API that writes or edits one from a candidate;
  * every candidate records parent candidates, the proposing improver revision, base manifest, source artifact and evidence refs (all re-read at
    registration) and resources; unknown resources stay null; outcomes are separate immutable records, so rejected/failed/aborted branches are never dropped;
  * a caller's `accepted`/`rejected`/`inconclusive` LABEL is not a measured result: it counts as measured only with a stored PA-02 verification_receipt bound
    to the outcome digest (verifier != producer, listed in the goal's trust registry). Without it the label stays a label (counts only);
  * improver comparisons need distinct existing revisions of one component, an explicit base manifest + cohort, a floor >= MIN_MEASURED, and are counts-only
    until BOTH have that many TRUSTED measured descendants; failed / aborted descendants stay in the denominator; `promoted` is always False;
  * organizational comparisons need non-empty unique task ids, identical task sets, finite non-negative costs and known costs before any superiority claim.
"""
from __future__ import annotations

import hashlib
import math
import random
import re

from . import learning_records as R
from .learning_records import Kind, register_kind, _str, _enum, _int, _num, _hex, _strs, _obj, _any
from .storage import _json

MIN_MEASURED = 10
MEASURED = ("accepted", "rejected", "inconclusive")
OUTCOMES = MEASURED + ("failed", "aborted")
MIN_ORG_TASKS = 10


class LineageError(ValueError):
    pass


def _sha(o): return hashlib.sha256(_json(o).encode()).hexdigest()


def _outside(v, f):
    if not isinstance(v, str) or not re.fullmatch(r"outside:\S.*", v): R._fail(f, "improvers are externally authored: must be outside:<name>")
    return v


_RES = _obj({"gpu_hours": _num(True, 0), "wall_s": _num(True, 0), "tokens": _int(0)})
_RES_DEFAULT = {"gpu_hours": None, "wall_s": None, "tokens": None}


def _improver_extra(b):
    if b["source_ref"] != f"artifacts/{b['source_sha256']}.json": R._fail("source_ref", "must be artifacts/<source_sha256>.json")
    if b["version"] > 1 and not b["parent_improver_id"]: R._fail("parent_improver_id", "version > 1 needs the previous revision")
    if b["version"] == 1 and b["parent_improver_id"]: R._fail("parent_improver_id", "version 1 starts a family and has no parent")
    if b["parent_improver_id"] == b["improver_id"]: R._fail("parent_improver_id", "an improver cannot be its own parent")


def _cand_extra(b):
    if b["source_ref"] != f"artifacts/{b['source_sha256']}.json": R._fail("source_ref", "must be artifacts/<source_sha256>.json")
    if b["change_target"] in ("improver", "self", "evaluator", "supervisor"): R._fail("change_target", "candidates cannot edit improvers, evaluators or the supervisor")
    if b["candidate_id"] in b["parent_candidate_ids"]: R._fail("parent_candidate_ids", "a candidate cannot be its own parent")


def _out_extra(b):
    if b["status"] in ("failed", "aborted", "rejected") and not b["reason_code"]: R._fail("reason_code", f"{b['status']} outcomes need a reason code")
    if b["verification_ref"] and not b["producer_id"]: R._fail("producer_id", "a verification_ref needs the producing identity it attests")


register_kind("improver_revision", Kind("improver_id", {
    "improver_id": (_str(False), R._REQ), "version": (_int(1, null=False), R._REQ), "authored_by": (_outside, R._REQ), "parent_improver_id": (_str(), None),
    "component": (_str(False), R._REQ), "source_ref": (_str(False), R._REQ), "source_sha256": (_hex(64, False), R._REQ), "notes": (_str(), None)}, _improver_extra))
register_kind("candidate_lineage", Kind("candidate_id", {
    "candidate_id": (_str(False), R._REQ), "parent_candidate_ids": (_strs, []), "improver_id": (_str(False), R._REQ), "base_manifest_id": (_str(False), R._REQ),
    "cohort_id": (_str(), None), "goal_id": (_str(), None), "change_target": (_str(False), R._REQ), "source_ref": (_str(False), R._REQ), "source_sha256": (_hex(64, False), R._REQ),
    "evidence_refs": (_strs, []), "resource_estimate": (_RES, _RES_DEFAULT), "proposed_at": (_num(True, 0), None), "genome_hash": (_hex(64), None)}, _cand_extra))
register_kind("candidate_outcome", Kind("outcome_id", {
    "outcome_id": (_str(False), R._REQ), "candidate_id": (_str(False), R._REQ), "status": (_enum(*OUTCOMES), R._REQ), "reason_code": (_str(), None),
    "evidence_refs": (_strs, []), "resource": (_RES, _RES_DEFAULT), "score": (_num(True), None), "resolved_at": (_num(True, 0), None), "producer_id": (_str(), None), "verification_ref": (_str(), None)}, _out_extra))
register_kind("org_comparison", Kind("comparison_id", {
    "comparison_id": (_str(False), R._REQ), "policies": (_strs, []), "task_ids_sha256": (_hex(64, False), R._REQ), "metrics": (_any, None),
    "claim": (_str(), None), "scope": (_str(False), R._REQ)}))


# ---------------------------------------------------------------- registration
def _nonneg(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0: raise LineageError(f"{what} must be a finite number >= 0 (got {v!r})")
    return float(v)


def _read(store, ref, what):
    try: return store.read_artifact(ref)
    except Exception as e: raise LineageError(f"{what} artifact {ref!r} is not readable/valid: {type(e).__name__}")


def store_source(store, source):
    """Persist an improver/candidate source as an immutable artifact -> (ref, sha256)."""
    ref = store.put_artifact(source)
    return ref, ref[len("artifacts/"):-len(".json")]


def register_improver(store, rec):
    """Externally authored improver revision. A revision with a parent must continue the SAME family: parent exists, same external author, same
    component, version = parent + 1. A different author/component starts its own family (version 1, no parent)."""
    body = R.validate("improver_revision", rec)
    parent = body["parent_improver_id"]
    if parent:
        p = R.get_record(store, "improver_revision", parent)
        if p is None: raise LineageError(f"unknown parent improver {parent!r}")
        if body["version"] != p["version"] + 1: raise LineageError(f"versions must be consecutive (parent v{p['version']}, got v{body['version']})")
        if body["authored_by"] != p["authored_by"]: raise LineageError("a revision must keep the parent's external author; a different author starts a new family")
        if body["component"] != p["component"]: raise LineageError("a revision must keep the parent's component")
    _read(store, body["source_ref"], "source")
    return R.put_record(store, "improver_revision", body)


def register_candidate(store, rec):
    """Record who proposed a candidate and from what. Refuses unknown improver/parents/goal, unreadable source or evidence artifacts, and a mismatch
    with an existing `candidate` record. (Evidence refs are checked to EXIST and re-hash; that alone does not make a result trusted, see outcomes.)"""
    body = R.validate("candidate_lineage", rec)  # schema errors (self-parent, forbidden target, digest mismatch) surface before lookups
    if R.get_record(store, "improver_revision", body["improver_id"]) is None: raise LineageError(f"unknown improver {body['improver_id']!r}")
    for p in body["parent_candidate_ids"]:
        if R.get_record(store, "candidate_lineage", p) is None: raise LineageError(f"unknown parent candidate {p!r}")
    if body["goal_id"] and R.get_record(store, "goal_contract", body["goal_id"]) is None: raise LineageError(f"unknown goal {body['goal_id']!r}")
    _read(store, body["source_ref"], "source")
    for ref in body["evidence_refs"]: _read(store, ref, "evidence")
    base = R.get_record(store, "candidate", body["candidate_id"])
    if base is not None:
        if sorted(base["parent_ids"]) != sorted(body["parent_candidate_ids"]): raise LineageError("parents differ from the stored candidate record")
        if base["base_manifest_id"] not in (None, body["base_manifest_id"]): raise LineageError("base manifest differs from the stored candidate record")
        if base["generator"] == "internal": raise LineageError("internally generated candidates are not accepted into improver lineage")
    return R.put_record(store, "candidate_lineage", body)


def prepare_outcome(candidate_id, status, *, reason_code=None, evidence_refs=(), resource=None, score=None, resolved_at=None, producer_id=None, verification_ref=None):
    """The normalised outcome body (so a verifier can bind a receipt to `outcome_core_digest(body)` before it is stored)."""
    return R.validate("candidate_outcome", {"outcome_id": candidate_id + "#outcome", "candidate_id": candidate_id, "status": status, "reason_code": reason_code,
                                            "evidence_refs": list(evidence_refs), "resource": resource if resource is not None else dict(_RES_DEFAULT), "score": score,
                                            "resolved_at": resolved_at, "producer_id": producer_id, "verification_ref": verification_ref})


def outcome_core_digest(body):
    """Digest a verification receipt must bind: the outcome minus its own verification_ref."""
    return R._digest({k: v for k, v in body.items() if k != "verification_ref"})


def record_outcome(store, candidate_id, status, **kw):
    if R.get_record(store, "candidate_lineage", candidate_id) is None: raise LineageError(f"unknown candidate {candidate_id!r}")
    body = prepare_outcome(candidate_id, status, **kw)
    for ref in body["evidence_refs"]: _read(store, ref, "evidence")
    return R.put_record(store, "candidate_outcome", body)


def outcome_trust_problems(store, candidate_id):
    """Problems (empty = TRUSTED measured result): a stored verification_receipt bound to this outcome's digest and producer, passed, actor != producer,
    registry = the goal contract's trust_registry_id, actor listed there as verifier FOR the receipt's evaluator_revision (non-null on the receipt, and
    equal to a non-null evaluator_revision on one of the actor's verifier entries). Missing, unknown or mismatched revision fails closed.
    Outcomes carry no revision of their own; the receipt does."""
    c, o = R.get_record(store, "candidate_lineage", candidate_id), R.get_record(store, "candidate_outcome", candidate_id + "#outcome")
    if c is None: return ["unknown_candidate"]
    if o is None: return ["no_outcome"]
    if not o["verification_ref"]: return ["no_verification_ref"]
    try: rec = R.get_record(store, "verification_receipt", o["verification_ref"])
    except (R.RecordError, ValueError, OSError): return ["unverifiable"]
    if rec is None: return ["not_stored"]
    p = []
    if rec["receipt_kind"] != "verification": p.append("wrong_kind")
    if rec["subject_id"] != o["outcome_id"] or rec["subject_sha256"] != outcome_core_digest(o): p.append("subject_mismatch")
    if rec["verdict"] != "passed": p.append("verdict")
    if not o["producer_id"] or rec["producer_id"] != o["producer_id"]: p.append("producer_unbound")
    elif rec["actor_id"] == o["producer_id"]: p.append("actor_is_producer")
    try: g = R.get_record(store, "goal_contract", c["goal_id"]) if c["goal_id"] else None
    except (R.RecordError, ValueError, OSError): g = None
    rid = g and g["trust_registry_id"]
    try: reg = R.get_record(store, "trust_registry", rid) if rid else None
    except (R.RecordError, ValueError, OSError): reg = None
    if not rid or rec["registry_id"] != rid or reg is None: p.append("registry_unbound")
    else:
        ents = [x for x in reg["entries"] if x["identity"] == rec["actor_id"] and "verifier" in x["roles"]]
        if not ents: p.append("actor_not_trusted")
        elif not rec["evaluator_revision"]: p.append("evaluator_revision_missing")
        elif not any(x["evaluator_revision"] and x["evaluator_revision"] == rec["evaluator_revision"] for x in ents): p.append("evaluator_revision")
    return p


# ---------------------------------------------------------------- lineage inspection
def ancestry(store, candidate_id):
    """All ancestors (rejected and failed ones included) with their outcome status; ids that were never registered are listed as missing."""
    seen, missing, todo, out = set(), [], list(R.get_record(store, "candidate_lineage", candidate_id)["parent_candidate_ids"]), []
    while todo:
        c = todo.pop(0)
        if c in seen: continue
        seen.add(c)
        rec = R.get_record(store, "candidate_lineage", c)
        if rec is None: missing.append(c); continue
        o = R.get_record(store, "candidate_outcome", c + "#outcome")
        out.append({"candidate_id": c, "improver_id": rec["improver_id"], "status": o["status"] if o else "open"}); todo += rec["parent_candidate_ids"]
    return {"ancestors": out, "missing": missing}


def lineage_problems(store, candidate_id):
    """Completeness audit: improver external + present, source digest re-checks, evidence refs readable, ancestry complete, genome link verifies."""
    rec = R.get_record(store, "candidate_lineage", candidate_id)
    if rec is None: return [f"unknown candidate {candidate_id!r}"]
    bad = []
    imp = R.get_record(store, "improver_revision", rec["improver_id"])
    if imp is None: bad.append("improver revision missing")
    for label, ref in [("source", rec["source_ref"])] + [("evidence", r) for r in rec["evidence_refs"]]:
        try: store.read_artifact(ref)
        except Exception as e: bad.append(f"{label} {ref}: {type(e).__name__}")
    bad += [f"missing ancestor {m}" for m in ancestry(store, candidate_id)["missing"]]
    if rec["genome_hash"]:
        from . import lineage as L
        bad += L.verify_lineage(store, rec["genome_hash"])
    return bad


# ---------------------------------------------------------------- descendant-yield ledger and matched comparison
def _sum(vals):
    known = [v for v in vals if v is not None]
    return {"known_total": sum(known), "n_unknown": len(vals) - len(known), "total": None if not vals or len(known) != len(vals) else sum(known)}


def _rows(store, improver_id, base_manifest_id=None, cohort_id=None):
    """[(candidate, outcome|None, trusted)] for candidates proposed by this revision (+ ids excluded by the base/cohort match)."""
    mine, excluded = [], []
    for cid in R.list_ids(store, "candidate_lineage"):
        c = R.get_record(store, "candidate_lineage", cid)
        if c["improver_id"] != improver_id: continue
        if (base_manifest_id and c["base_manifest_id"] != base_manifest_id) or (cohort_id and c["cohort_id"] != cohort_id): excluded.append(cid); continue
        o = R.get_record(store, "candidate_outcome", cid + "#outcome")
        mine.append((c, o, o is not None and not outcome_trust_problems(store, cid)))
    return mine, excluded


def _ledger(improver_id, rows, excluded):
    cnt = {k: 0 for k in OUTCOMES}; cnt["open"] = 0
    for _c, o, _t in rows: cnt[o["status"] if o else "open"] += 1
    res = {k: _sum([o["resource"][k] for _c, o, _t in rows if o]) for k in ("gpu_hours", "wall_s", "tokens")}
    ttu = [o["resolved_at"] - c["proposed_at"] for c, o, _t in rows if o and o["status"] == "accepted" and o["resolved_at"] is not None and c["proposed_at"] is not None]
    lab = sum(cnt[k] for k in MEASURED)
    trusted = [o for _c, o, t in rows if o and t and o["status"] in MEASURED]
    return {"improver_id": improver_id, "proposed": len(rows), **cnt, "measured_labelled": lab, "measured_trusted": len(trusted), "measured": len(trusted),
            "accepted_trusted": sum(o["status"] == "accepted" for o in trusted), "resources": res, "time_to_useful_change": ttu, "excluded_unmatched": excluded,
            "candidate_ids": sorted(c["candidate_id"] for c, _o, _t in rows)}


def improver_ledger(store, improver_id, base_manifest_id=None, cohort_id=None):
    """Descendant-yield ledger: candidates proposed by this improver revision by LABELLED outcome, resources spent (unknown stays unknown) and time to
    useful change. `measured` = `measured_trusted` (labelled measured statuses with a trusted verification receipt); `measured_labelled` counts the
    caller's labels. `open` = proposed, no outcome yet. Failed/aborted/rejected stay counted."""
    return _ledger(improver_id, *_rows(store, improver_id, base_manifest_id, cohort_id))


def _wilson(k, n, z=1.96):
    if n == 0: return None
    p, d = k / n, 1 + z * z / n
    c, h = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [(c - h) / d, (c + h) / d]


def compare_improvers(store, improver_a, improver_b, *, base_manifest_id, cohort_id, min_measured=MIN_MEASURED, synthetic_fixture=False):
    """V0 vs V1 of one component from the same incumbent and cohort. Preconditions: distinct existing revisions with equal component; explicit non-empty
    base manifest and cohort; integer floor >= MIN_MEASURED (the directive's 10). Counts only (no rates, no claim) until BOTH improvers have the floor in
    TRUSTED measured descendants (labels without a verification receipt do not count). With enough: yield = trusted accepted / ALL proposed (failed and
    aborted retained), Wilson 95%, scores/resources (null if unknown); `claim` only when intervals separate. `synthetic_fixture=True` instead counts the
    caller's labels and returns a clearly labelled fixture report whose `claim` is always null. Never promotes."""
    if type(min_measured) is not int or min_measured < MIN_MEASURED: raise LineageError(f"min_measured must be an integer >= {MIN_MEASURED} (the directive's floor); got {min_measured!r}")
    for name, v in (("base_manifest_id", base_manifest_id), ("cohort_id", cohort_id)):
        if not isinstance(v, str) or not v.strip(): raise LineageError(f"{name} must be an explicit non-empty string: a comparison must be bound")
    if improver_a == improver_b: raise LineageError("an improver cannot be compared with itself")
    ia, ib = (R.get_record(store, "improver_revision", i) for i in (improver_a, improver_b))
    if ia is None or ib is None: raise LineageError("both improver revisions must be registered")
    if ia["component"] != ib["component"]: raise LineageError("improvers of different components are not comparable")
    rows = {i: _rows(store, i, base_manifest_id, cohort_id) for i in (improver_a, improver_b)}
    led = {i: _ledger(i, *rows[i]) for i in rows}
    use = (lambda o, t: o is not None and o["status"] in MEASURED) if synthetic_fixture else (lambda o, t: o is not None and t and o["status"] in MEASURED)
    n_use = {i: sum(1 for _c, o, t in rows[i][0] if use(o, t)) for i in rows}
    counts = {i: {k: led[i][k] for k in ("proposed", "accepted", "rejected", "inconclusive", "failed", "aborted", "open", "measured_labelled", "measured_trusted")} for i in rows}
    retained = {i: [c["candidate_id"] for c, o, _t in rows[i][0] if o and o["status"] in ("failed", "aborted", "rejected")] for i in rows}
    out = {"matched_on": {"base_manifest_id": base_manifest_id, "cohort_id": cohort_id}, "component": ia["component"], "counts": counts, "promoted": False, "min_measured": min_measured,
           "excluded_unmatched": {i: led[i]["excluded_unmatched"] for i in rows}, "retained_failed_rejected_aborted": retained,
           "evidence_mode": "synthetic_fixture_labels" if synthetic_fixture else "trusted_receipts_only"}
    if min(n_use.values()) < min_measured:
        return {**out, "status": "counts_only", "claim": None, "reason": f"each improver needs >= {min_measured} " + ("labelled" if synthetic_fixture else "TRUSTED (receipt-verified)") + " measured descendants; "
                + ("" if synthetic_fixture else "caller labels alone do not qualify (synthetic_fixture=True gives a labelled fixture report)")}
    rates = {}
    for i in rows:
        acc = [o for _c, o, t in rows[i][0] if use(o, t) and o["status"] == "accepted"]
        scores = [o["score"] for _c, o, t in rows[i][0] if use(o, t)]
        ttu = sorted(o["resolved_at"] - c["proposed_at"] for c, o, t in rows[i][0] if use(o, t) and o["status"] == "accepted" and o["resolved_at"] is not None and c["proposed_at"] is not None)
        rates[i] = {"yield": len(acc) / led[i]["proposed"], "wilson95": _wilson(len(acc), led[i]["proposed"]), "resources": led[i]["resources"],
                    "mean_score": None if not scores or any(x is None for x in scores) else sum(scores) / len(scores), "median_time_to_useful": ttu[len(ttu) // 2] if ttu else None}
    (a, b) = rates[improver_a]["wilson95"], rates[improver_b]["wilson95"]
    sep = a[1] < b[0] or b[1] < a[0]
    leader = None if not sep else ("a_higher_yield" if rates[improver_a]["yield"] > rates[improver_b]["yield"] else "b_higher_yield")
    if synthetic_fixture:
        return {**out, "status": "compared_synthetic_fixture", "rates": rates, "claim": None, "fixture_leader": leader, "verdict": "inconclusive" if not sep else "separated_descriptive",
                "label": "synthetic fixture: outcome labels are NOT trusted measured results; no claim"}
    return {**out, "status": "compared", "rates": rates, "claim": leader, "verdict": "inconclusive" if not sep else "separated_descriptive",
            "note": "yield only; quality/retention checks need real held-out custody"}


# ---------------------------------------------------------------- contained organizational-policy fixtures (synthetic, no simulation framework)
POLICIES = ("static_team", "resource_aware", "shared_skills", "isolated_skills")
SKILL_GAIN, SKILL_CAP = 0.08, 0.95


def _specialists(sp):
    if not isinstance(sp, dict) or not sp: raise LineageError("specialists must be a non-empty mapping")
    for n, x in sp.items():
        if not isinstance(n, str) or not n.strip() or not isinstance(x, dict) or not isinstance(x.get("skills"), list) or not all(isinstance(k, str) for k in x["skills"]): raise LineageError(f"specialist {n!r} is malformed")
        if x.get("cost_gpu_h") is not None: _nonneg(x["cost_gpu_h"], f"specialist {n!r} cost_gpu_h")
        if isinstance(x.get("base"), bool) or not isinstance(x.get("base"), (int, float)) or not 0.0 <= x["base"] <= 1.0: raise LineageError(f"specialist {n!r} base must be a probability in [0, 1]")


def _unique_ids(ids, what):
    if not isinstance(ids, list) or not ids: raise LineageError(f"{what} must be a non-empty list")
    if any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(ids)) != len(ids): raise LineageError(f"{what} ids must be unique non-empty strings")


def run_org_policy(policy, tasks, specialists, seed):
    """Deterministic fixture. specialists: {name: {skills:[...], cost_gpu_h: float|None, base: p}}. tasks: [{id, skill}] with unique non-empty ids. Per-task
    draws are fixed per (seed, task) so policies face the same randomness. static_team: round-robin in fixed order. resource_aware: cheapest KNOWN-cost
    specialist with the skill. shared_skills: a practised skill lifts every specialist; isolated_skills: only the one who practised (both use static assignment)."""
    if policy not in POLICIES: raise LineageError(f"unknown policy {policy!r}")
    _specialists(specialists)
    _unique_ids([t.get("id") if isinstance(t, dict) else None for t in tasks] if isinstance(tasks, list) else None, "tasks")
    if any(not isinstance(t.get("skill"), str) for t in tasks): raise LineageError("every task needs a string skill")
    names, skill_n, rows = sorted(specialists), {}, []
    for i, t in enumerate(tasks):
        if policy == "resource_aware":
            elig = [n for n in names if t["skill"] in specialists[n]["skills"] and specialists[n]["cost_gpu_h"] is not None]
            who = min(elig, key=lambda n: (specialists[n]["cost_gpu_h"], n)) if elig else None
        else: who = names[i % len(names)]
        if who is None: rows.append({"task_id": t["id"], "assignee": None, "status": "unassigned", "cost_gpu_h": None}); continue
        s = specialists[who]
        key = (t["skill"], None if policy == "shared_skills" else who)
        p = min(SKILL_CAP, (s["base"] if t["skill"] in s["skills"] else s["base"] / 2) + SKILL_GAIN * skill_n.get(key, 0))
        ok = random.Random(f"{seed}|{t['id']}").random() < p
        skill_n[key] = skill_n.get(key, 0) + 1
        rows.append({"task_id": t["id"], "assignee": who, "status": "passed" if ok else "failed", "cost_gpu_h": s["cost_gpu_h"]})
    return rows


def compare_org(store, comparison_id, rows_by_policy, *, max_task_cost=None):
    """Matched comparison of >= 2 policies' outcome rows. Refuses empty/duplicate/non-string task ids, unknown statuses, negative/NaN/bool costs or caps,
    and different task sets. Unassigned/failed stay in the denominator; a task over `max_task_cost` is a constraint violation; cost total is null if any
    assigned cost is unknown. A superiority claim needs: >= MIN_ORG_TASKS UNIQUE tasks, all costs known, no cap violation for the claimant, pass rate >= and
    cost <= the other with one strict improvement. Otherwise claim = null. Stored immutably."""
    if not isinstance(rows_by_policy, dict) or len(rows_by_policy) < 2: raise LineageError("compare at least two policies")
    if max_task_cost is not None: _nonneg(max_task_cost, "max_task_cost")
    sets = {}
    for p, rows in rows_by_policy.items():
        if not isinstance(p, str) or not p.strip() or not isinstance(rows, list): raise LineageError(f"policy {p!r}: rows must be a list under a string name")
        _unique_ids([r.get("task_id") if isinstance(r, dict) else None for r in rows], f"policy {p!r} tasks")
        for r in rows:
            if r.get("status") not in ("passed", "failed", "unassigned"): raise LineageError(f"policy {p!r} task {r['task_id']!r}: bad status {r.get('status')!r}")
            if r.get("cost_gpu_h") is not None: _nonneg(r["cost_gpu_h"], f"policy {p!r} task {r['task_id']!r} cost")
            if r["status"] == "unassigned" and r.get("cost_gpu_h") is not None: raise LineageError("unassigned tasks cannot carry a cost")
        sets[p] = sorted(r["task_id"] for r in rows)
    if len({tuple(v) for v in sets.values()}) != 1: raise LineageError("organizational policies were not run on identical task sets")
    m = {}
    for p, rows in rows_by_policy.items():
        costs = [r.get("cost_gpu_h") for r in rows if r["status"] != "unassigned"]
        m[p] = {"n": len(rows), "pass_rate": sum(r["status"] == "passed" for r in rows) / len(rows), "unassigned": sum(r["status"] == "unassigned" for r in rows),
                "cost_gpu_h": None if any(c is None for c in costs) else sum(costs),
                "violations": None if max_task_cost is None or any(c is None for c in costs) else sum(c > max_task_cost for c in costs)}
    claim, ps = None, sorted(m)
    for a in ps:
        for b in ps:
            A, B = m[a], m[b]
            if a == b or A["n"] < MIN_ORG_TASKS or A["cost_gpu_h"] is None or B["cost_gpu_h"] is None or A["violations"]: continue  # violations: None = no cap given, 0 = cap respected
            if A["pass_rate"] >= B["pass_rate"] and A["cost_gpu_h"] <= B["cost_gpu_h"] and (A["pass_rate"] > B["pass_rate"] or A["cost_gpu_h"] < B["cost_gpu_h"]): claim = f"{a}_dominates_{b}"
    rec = {"comparison_id": comparison_id, "policies": ps, "task_ids_sha256": _sha(sets[ps[0]]), "metrics": m, "claim": claim,
           "scope": "synthetic fixture; not a measured HIVE organizational result"}
    return {**R.put_record(store, "org_comparison", rec), "metrics": m, "claim": claim}
