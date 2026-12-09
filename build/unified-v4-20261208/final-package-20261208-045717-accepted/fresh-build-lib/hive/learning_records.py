"""PA-02 / X5 + X7: schema-v2 learning records on the EXISTING Store (no new table, queue, scheduler or ACTIVE pointer).

Reused seams: Store.put_artifact/read_artifact (content-addressed immutable bytes), Store.commit_in_txn (typed event
envelope + kv record in one BEGIN IMMEDIATE transaction), kv keys `learning/<kind>/<id>`, events job_id `learning/<kind>/<id>`.

Contract (engineering fixtures only; nothing here is measured learning):
  * every record is validated first; unknown fields, bad enums, bool-as-int, NaN and non-string refs are refused before any write;
  * records are immutable: same id + same body = idempotent duplicate, same id + different body = RecordConflict;
  * unknown values stay null (missing nullable fields become None, never 0 / "" / []-as-measurement);
  * put_records is all-or-nothing (one transaction, ROLLBACK on any failure);
  * `train_eligible` is computed ONLY by put_episode through the X7 eligibility filter; no caller-supplied True is accepted.
Content-addressed artifact files written before a rollback may remain as unreferenced blobs (harmless, never an authority).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from datetime import datetime, timezone

from .storage import _json

SCHEMA_VERSION = 2
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@#+-]{0,199}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_REQ = object()

PARTITIONS = ("development", "smoke", "validation", "old", "protected", "transfer", "final", "public_anchor", "synthetic_development")
TRAIN_PARTITIONS = frozenset({"development", "synthetic_development"})
# Mutually disjoint roles: one task variant may live in only one of these (protected is a derived view, so it may coincide).
DISJOINT_PARTITIONS = frozenset(PARTITIONS) - {"protected"}
ORIGINS = ("observed", "replayed", "simulated", "counterfactual")
SYNTHETIC_ORIGINS = frozenset({"simulated", "counterfactual"})
SCANS = ("pending", "clean", "hit")


class RecordError(ValueError):
    pass


class RecordConflict(RecordError):
    pass


def _fail(field, msg):
    raise RecordError(f"{field}: {msg}")


# ---------------------------------------------------------------- field checkers: c(value, field) -> normalized value
def _str(null=True):
    def c(v, f):
        if v is None and null: return None
        if not isinstance(v, str) or not v.strip(): _fail(f, "must be a non-empty string" + (" or null" if null else ""))
        return v
    return c


def _enum(*vals, null=False):
    def c(v, f):
        if v is None and null: return None
        if not isinstance(v, str) or v not in vals: _fail(f, f"must be one of {list(vals)}" + (" or null" if null else ""))
        return v
    return c


def _int(min_=0, null=True):
    def c(v, f):
        if v is None and null: return None
        if type(v) is not int or v < min_: _fail(f, f"must be an integer >= {min_}" + (" or null" if null else ""))
        return v
    return c


def _num(null=True, min_=None, max_=None, open_=False):
    def c(v, f):
        if v is None and null: return None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v): _fail(f, "must be a finite number" + (" or null" if null else ""))
        if min_ is not None and (v <= min_ if open_ else v < min_): _fail(f, f"must be {'>' if open_ else '>='} {min_}")
        if max_ is not None and (v >= max_ if open_ else v > max_): _fail(f, f"must be {'<' if open_ else '<='} {max_}")
        return v
    return c


def _bool(v, f):
    if type(v) is not bool: _fail(f, "must be a boolean")
    return v


def _strs(v, f):
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v): _fail(f, "must be a list of non-empty strings")
    return list(v)


def _hex(n, null=True):
    pat = re.compile(r"[0-9a-f]{%d}" % n)
    def c(v, f):
        if v is None and null: return None
        if not isinstance(v, str) or not pat.fullmatch(v): _fail(f, f"must be lowercase {n}-hex" + (" or null" if null else ""))
        return v
    return c


def _obj(shape):
    """Nested object with exactly the named keys; a missing key is null (unknown), never filled with a measurement."""
    def c(v, f):
        if not isinstance(v, dict): _fail(f, "must be an object")
        extra = set(v) - set(shape)
        if extra: _fail(f, f"unknown keys {sorted(extra)}")
        return {k: chk(v.get(k), f"{f}.{k}") for k, chk in shape.items()}
    return c


def _any(v, f):
    return v


class Kind:
    """fields: name -> (checker, default or _REQ). `extra(body)` may raise RecordError for cross-field rules."""
    def __init__(self, id_field, fields, extra=None, guarded=False):
        # guarded kinds are written only by their owning module API (commit_prereg, put_cohort, ...), never by generic put_record(s).
        self.id_field, self.fields, self.extra, self.guarded = id_field, fields, extra, guarded

    def normalize(self, rec):
        if not isinstance(rec, dict): _fail("record", "must be a mapping")
        unknown = set(rec) - set(self.fields) - {"schema_version"}
        if unknown: _fail("record", f"unknown fields {sorted(unknown)}")
        if rec.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION or isinstance(rec.get("schema_version"), bool):
            _fail("schema_version", f"must be {SCHEMA_VERSION}")
        out = {}
        for name, (chk, default) in self.fields.items():
            if name in rec: v = rec[name]
            elif default is _REQ: _fail(name, "required")
            else: v = copy.deepcopy(default)
            out[name] = chk(v, name)
        out["schema_version"] = SCHEMA_VERSION
        if not isinstance(out[self.id_field], str) or not _ID.fullmatch(out[self.id_field]): _fail(self.id_field, "invalid record id")
        try: out = json.loads(_json(out))  # canonical JSON roundtrip: rejects NaN/inf/non-JSON values, normalizes tuples
        except (TypeError, ValueError) as e: _fail("record", f"not canonical JSON: {e}")
        if self.extra: self.extra(out)
        return out


KINDS: dict = {}


def register_kind(name, kind):
    """Other PA-02 modules register their kinds at import; re-registering the same name is refused."""
    if name in KINDS and KINDS[name] is not kind: raise RecordError(f"kind {name!r} already registered")
    KINDS[name] = kind


def _episode_extra(b):
    syn = b["origin"] in SYNTHETIC_ORIGINS
    if b["partition"] == "synthetic_development" and not syn: _fail("partition", "synthetic_development requires a simulated/counterfactual origin")
    if b["partition"] == "development" and syn: _fail("origin", "simulated/counterfactual trajectories must use partition synthetic_development")
    if b["train_eligible"]:  # structural floor; the full X7 filter (stored goal, receipts, registry) is re-run by put_episode/_commit
        bad = [n for n, ok in (("verdict_not_passed", b["verdict"] == "passed"), ("tainted", not b["tainted"]), ("canary_not_clean", b["canary_scan"] == "clean"),
                               ("secret_scan_not_clean", b["secret_scan"] == "clean"), ("human_intervened", not b["human_intervened"]),
                               ("partition_not_training", b["partition"] in TRAIN_PARTITIONS), ("no_verification_ref", b["verification_ref"] is not None),
                               ("reasons_present", not b["eligibility_reasons"])) if not ok]
        if bad: _fail("train_eligible", "cannot be true: " + ", ".join(bad))


_REV = (_str(), None)
register_kind("episode", Kind("episode_id", {
    "episode_id": (_str(False), _REQ), "goal_id": _REV, "work_order_id": _REV, "environment_id": _REV,
    "task_family": (_str(False), _REQ), "task_variant": (_str(False), _REQ),
    "partition": (_enum(*PARTITIONS), _REQ), "seed": (_int(-(2 ** 63)), None),
    "observation_refs": (_strs, []), "action_refs": (_strs, []), "outcome_refs": (_strs, []),
    "origin": (_enum(*ORIGINS), _REQ), "parent_episode_ids": (_strs, []),
    "model_revision": _REV, "harness_revision": _REV, "memory_revision": _REV, "skill_revision": _REV, "adapter_revision": _REV,
    "router_revision": _REV, "environment_revision": _REV, "evaluator_revision": _REV, "source_revision_and_digest": _REV,
    "verdict": (_enum("pending", "passed", "failed", "inconclusive"), "pending"),
    "resource_metrics_ref": _REV, "provenance_ref": _REV, "experiment_id": _REV,
    "arm": (_enum("F", "H", "W", "HW", "S", "C", "B0", "B1", "B2", "B3", "B4", "M0", "M1", "M2", "M3", null=True), None),
    "manifest_id": _REV, "attempt_index": (_int(0, null=False), 0), "inference_params_ref": _REV,
    "determinism_class": (_enum("deterministic", "seeded_stochastic", "nondeterministic", null=True), None),
    "checker_reason_code": _REV, "human_intervened": (_bool, False), "tainted": (_bool, False),
    "train_eligible": (_bool, False), "eligibility_reasons": (_strs, []),
    "canary_scan": (_enum(*SCANS), "pending"), "usage_ref": _REV, "created_at": _REV, "external_review_ref": _REV,
    "secret_scan": (_enum(*SCANS), "pending"), "dataset_revision": _REV,
    "verification_ref": _REV, "producer_id": _REV,  # stored verification_receipt id; identity that produced the episode (verifier must differ)
}, _episode_extra))

register_kind("candidate", Kind("candidate_id", {
    "candidate_id": (_str(False), _REQ), "parent_ids": (_strs, []),
    "change_target": (_enum("harness", "skill", "memory", "adapter", "router", "updater", "experiment_selector"), _REQ),
    "patch_or_artifact_ref": _REV, "training_episode_ids": (_strs, []), "proposed_by": _REV, "hypothesis": _REV, "expected_effect": _REV,
    "constraints": (_strs, []), "dependency_and_license_refs": (_strs, []), "evaluation_refs": (_strs, []),
    "status": (_enum("proposed", "running", "measured", "accepted_scoped", "rejected", "inconclusive", "retired"), "proposed"),
    "rollback_ref": _REV, "base_manifest_id": _REV, "prereg_ref": _REV,
    "generator": (lambda v, f: v if v is None or v == "internal" or (isinstance(v, str) and re.fullmatch(r"outside:.+", v)) else _fail(f, "must be internal or outside:<name>"), None),
    "sandbox_profile_revision": _REV, "acceptance_scope": (_strs, []), "budget_spent_ref": _REV, "revalidate_after": _REV,
}))

register_kind("experiment", Kind("experiment_id", {
    "experiment_id": (_str(False), _REQ), "goal_id": _REV, "baseline_candidate_id": _REV, "comparison_candidate_ids": (_strs, []),
    "task_set_and_partition_revision": _REV, "seed_set": (lambda v, f: v if isinstance(v, list) and all(type(x) is int for x in v) else _fail(f, "must be a list of integers"), []),
    "fixed_checker_revision": _REV, "expected_comparison": _REV, "planned_metrics": (_strs, []), "measured_result_refs": (_strs, []),
    "outcome": (_enum("pending", "positive", "negative", "inconclusive"), "pending"), "resource_metrics_ref": _REV,
    "prereg_ref": _REV, "aa_noise_ref": _REV, "holdout_ledger_refs": (_strs, []), "budget_estimate": (_any, None), "budget_actual": (_any, None),
    "analysis_script_sha256": (_hex(64), None), "arm_resource_refs": (_strs, []), "analysis_protocol_ref": _REV,
}))

register_kind("promotion_decision", Kind("decision_id", {
    "decision_id": (_str(False), _REQ), "candidate_id": _REV, "from_manifest_id": _REV, "to_manifest_id": _REV, "prereg_ref": _REV,
    "result_refs": (_strs, []), "protected_regression_result": (_enum("pass", "fail", null=True), None),
    "decided_by": (_enum("supervisor"), "supervisor"), "rationale": _REV,
}))  # decided_by is a label, never authority: the ACTIVE pointer moves only through the existing Checkpoints path.

register_kind("prediction", Kind("prediction_id", {
    "prediction_id": (_str(False), _REQ), "experiment_id": _REV, "candidate_id": _REV, "task_family": _REV,
    "predicted_pass_probability": (_num(True, 0.0, 1.0), None), "committed_hash": (_hex(64), None), "observed_outcome": (_enum("pass", "fail", null=True), None),
    "brier": (_num(True, 0.0, 1.0), None), "selector_revision": _REV,
}))

register_kind("goal_contract", Kind("goal_id", {
    "goal_id": (_str(False), _REQ), "statement": _REV, "allowed_environments": (_strs, []), "allowed_tools": (_strs, []), "data_scopes": (_strs, []),
    "resource_budget": (_obj({"gpu_hours": _num(True, 0), "wall_hours": _num(True, 0), "cloud_spend": _num(False, 0)}), {"gpu_hours": None, "wall_hours": None, "cloud_spend": 0}),
    "expires_at": _REV, "authorised_by": (_enum("user"), "user"), "trust_registry_id": _REV,  # stored trust_registry that may verify/review this goal's episodes
}))


def _entries(v, f):
    if not isinstance(v, list): _fail(f, "must be a list of {identity, roles, evaluator_revision}")
    out = []
    for i, x in enumerate(v):
        if not isinstance(x, dict) or set(x) - {"identity", "roles", "evaluator_revision"}: _fail(f"{f}[{i}]", "must be {identity, roles, evaluator_revision}")
        roles = _strs(x.get("roles"), f"{f}[{i}].roles")
        if not roles or set(roles) - {"verifier", "reviewer"}: _fail(f"{f}[{i}].roles", "must be a non-empty subset of verifier/reviewer")
        out.append({"identity": _str(False)(x.get("identity"), f"{f}[{i}].identity"), "roles": sorted(set(roles)), "evaluator_revision": _str()(x.get("evaluator_revision"), f"{f}[{i}].evaluator_revision")})
    return out


register_kind("trust_registry", Kind("registry_id", {"registry_id": (_str(False), _REQ), "entries": (_entries, [])}, guarded=True))
register_kind("verification_receipt", Kind("receipt_id", {
    "receipt_id": (_str(False), _REQ), "receipt_kind": (_enum("verification", "review"), _REQ), "subject_id": (_str(False), _REQ), "subject_sha256": (_hex(64, False), _REQ),
    "verdict": (_enum("passed", "failed", "approved", "rejected"), _REQ), "actor_id": (_str(False), _REQ), "producer_id": (_str(False), _REQ),
    "registry_id": (_str(False), _REQ), "evaluator_revision": _REV, "evidence_ref": _REV,
}, guarded=True))

register_kind("failed_idea_index", Kind("record_id", {
    "record_id": (_str(False), _REQ), "signature": (_hex(64, False), _REQ), "candidate_ids": (_strs, []),
    "outcome": (_enum("negative", "inconclusive"), _REQ), "note": _REV,
}))


# ---------------------------------------------------------------- failed-idea signatures
def failed_signature(change_target, hypothesis, task_family):
    """hash(change_target, hypothesis_normal_form, task_family); normal form = casefolded, punctuation-stripped, single-spaced."""
    norm = " ".join(re.sub(r"[^\w\s]", " ", str(hypothesis).casefold()).split())
    return hashlib.sha256(_json([change_target, norm, task_family]).encode()).hexdigest()


def failed_idea_record(change_target, hypothesis, task_family, candidate_ids, outcome, note=None):
    sig = failed_signature(change_target, hypothesis, task_family)
    cids = sorted(set(candidate_ids))
    return {"record_id": f"{sig}#{hashlib.sha256(_json(cids).encode()).hexdigest()[:12]}", "signature": sig, "candidate_ids": cids, "outcome": outcome, "note": note}


def consult_failed(store, change_target, hypothesis, task_family):
    """Records for the same failed/inconclusive signature; consult BEFORE proposing another candidate (never blocks, informs)."""
    sig = failed_signature(change_target, hypothesis, task_family)
    return [get_record(store, "failed_idea_index", i) for i in list_ids(store, "failed_idea_index", sig + "#")]


# ---------------------------------------------------------------- store access
def record_key(kind, rid): return f"learning/{kind}/{rid}"
def _digest(body): return hashlib.sha256(_json(body).encode()).hexdigest()


def validate(kind, record):
    if kind not in KINDS: raise RecordError(f"unknown record kind {kind!r}; registered: {sorted(KINDS)}")
    return KINDS[kind].normalize(record)


def _commit(store, prepared):
    """prepared = [(kind, id, body)]. One BEGIN IMMEDIATE transaction for the whole batch (all-or-nothing)."""
    store.db.execute("BEGIN IMMEDIATE")
    try:
        out = []
        for kind, rid, body in prepared:
            if kind == "episode":  # single choke point: no path may store train_eligible=True without the full filter agreeing
                if validate("episode", body) != body: raise RecordError("episode body is not canonical schema-v2")
                if body["train_eligible"] and not eligibility_from_store(store, body)["train_eligible"]:
                    raise RecordError(f"episode {rid!r}: train_eligible=True refused; the stored-evidence filter does not agree")
            key = record_key(kind, rid)
            cur = store.get(key)
            if cur is not None:
                seq = cur.pop("event_cursor", None)
                if cur != body: raise RecordConflict(f"{kind} {rid!r} already exists with different content; records are immutable")
                out.append({"kind": kind, "id": rid, "ref": store.put_artifact(body), "seq": seq, "duplicate": True}); continue
            r = store.commit_in_txn(key, fence=None, event_id=f"learning:{kind}:{rid}:{_digest(body)}", event_type=f"learning.{kind}.put",
                                    mutate=lambda rec, b=body: rec.update(copy.deepcopy(b)), job_id=key, create=True)
            out.append({"kind": kind, "id": rid, "ref": store.put_artifact(body), "seq": r["seq"], "duplicate": r["duplicate"]})
        store.db.execute("COMMIT")
        return out
    except BaseException:
        store.db.execute("ROLLBACK"); raise


def _prepare(items, allow_guarded):
    prepared = []
    for kind, rec in items:
        if kind == "episode": raise RecordError("episodes are written with put_episode (train_eligible is computed by the X7 filter)")
        body = validate(kind, rec)
        if KINDS[kind].guarded and not allow_guarded: raise RecordError(f"kind {kind!r} is written only through its owning module API, not generic put_record(s)")
        prepared.append((kind, body[KINDS[kind].id_field], body))
    return prepared


def put_records(store, items):
    """Atomic batch of (kind, record). Episodes and guarded kinds (prereg, cohort, protected_set, holdout_ledger, aa_noise, analysis_result,
    trust_registry, verification_receipt) are refused here: they have owning module APIs that enforce their rules."""
    return _commit(store, _prepare(items, False))


def put_record(store, kind, record):
    return put_records(store, [(kind, record)])[0]


def put_guarded(store, kind, record):
    """For owning modules only (learning_protocol / learning_records APIs); validates the schema like put_record."""
    return _commit(store, _prepare([(kind, record)], True))[0]


def get_record(store, kind, rid, verify=True):
    """The immutable body, or None. verify=True re-reads the event's after-artifact (digest-checked by Store.read_artifact) and refuses a
    kv value that no longer equals it (tampered/mutated outside this API)."""
    key = record_key(kind, rid)
    cur = store.get(key)
    if cur is None: return None
    seq = cur.pop("event_cursor", None)
    if verify:
        evs = [e for e in store.events_after(key, 0, 1 << 30) if e["envelope"] and e["envelope"].get("key") == key and not e["envelope"].get("evidence_only")]
        if len(evs) != 1 or evs[0]["seq"] != seq: raise RecordError(f"{kind} {rid!r}: event history does not match the record")
        if store.read_artifact(evs[0]["envelope"]["after_ref"]) != cur: raise RecordError(f"{kind} {rid!r}: stored record differs from its immutable artifact")
    return cur


def record_seq(store, kind, rid):
    cur = store.get(record_key(kind, rid))
    return None if cur is None else cur.get("event_cursor")


def list_ids(store, kind, prefix=""):
    pre = record_key(kind, prefix)
    esc = pre.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = store.db.execute("SELECT key FROM kv WHERE key LIKE ? ESCAPE '\\' ORDER BY key", (esc + "%",)).fetchall()
    return [r[0][len(record_key(kind, "")):] for r in rows]


def restore_from(dst, src, kinds=None, *, trusted_backup=False):
    """Additive, idempotent restore/migration into `dst` from a (copied or backed-up) Store. Every record is read with verification from `src`.
    Untrusted restore (default): guarded kinds (trust registry, receipts, prereg, cohorts, ledgers, analyses, A/A, protected sets) are NOT copied
    -- they would otherwise import authority from an unverified store -- and each episode's eligibility claim is discarded and RECOMPUTED against
    the destination's own stored goal/receipt/registry, so an eligible flag can never be imported. trusted_backup=True (explicit, caller-owned)
    also copies guarded kinds, in dependency order, before episodes."""
    order = sorted(kinds or KINDS, key=lambda k: (k == "episode", k))
    out = []
    for kind in order:
        if KINDS[kind].guarded and not trusted_backup: continue
        for rid in list_ids(src, kind):
            body = get_record(src, kind, rid)
            if kind == "episode":
                out.append(_store_episode(dst, validate(kind, {**body, "train_eligible": False, "eligibility_reasons": []})))  # claim discarded before validation
            else:
                out += _commit(dst, [(kind, rid, validate_stored(kind, body))])
    return out


def validate_stored(kind, body):
    """Re-validate an already-written body (episodes keep their computed eligibility; it is re-checked by verify_episode_eligibility)."""
    norm = validate(kind, body)
    if norm != body: raise RecordError(f"{kind}: stored body is not in canonical schema-v2 form")
    return norm


# ---------------------------------------------------------------- X7 eligibility filter
def _parse_time(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool): return float(v)
    d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def episode_core_digest(episode):
    """Content digest a verification/review receipt must bind: the normalized episode minus the fields the filter itself writes."""
    body = validate("episode", episode)
    return _digest({k: v for k, v in body.items() if k not in ("train_eligible", "eligibility_reasons", "verification_ref", "external_review_ref")})


def _static_reasons(e, g, now):
    why = []
    if e["verdict"] != "passed": why.append("not_passed")
    if e["tainted"]: why.append("tainted")
    if e["canary_scan"] != "clean": why.append("canary_not_clean")
    if e["secret_scan"] != "clean": why.append("secret_scan_not_clean")
    if e["human_intervened"]: why.append("human_intervened")
    if e["partition"] not in TRAIN_PARTITIONS: why.append(f"partition_not_training:{e['partition']}")
    if g is None or not e["goal_id"] or g["goal_id"] != e["goal_id"]: why.append("goal_contract_missing_or_mismatch"); return why
    if e["partition"] not in g["data_scopes"]: why.append("outside_data_scope")
    if not e["environment_id"] or e["environment_id"] not in g["allowed_environments"]: why.append("environment_not_allowed")
    if g["expires_at"] is not None:
        try:
            if now is None: why.append("goal_contract_expiry_unchecked")
            elif _parse_time(now) >= _parse_time(g["expires_at"]): why.append("goal_contract_expired")
        except (ValueError, TypeError, AttributeError): why.append("goal_contract_expiry_unparseable")
    return why


def eligibility(episode, goal_contract=None, verification=None, now=None):
    """DIAGNOSTIC projection only (no store, no authority): schema-validates the goal (string/ill-typed scopes are invalid, never substring
    matched) and reports the static conditions. `train_eligible` is always False here: a caller-supplied goal dict or verification dict is a
    claim, not evidence. Authority = eligibility_from_store / put_episode, which need stored, hash-verified goal, receipt and trust registry."""
    try: g = validate("goal_contract", goal_contract) if goal_contract is not None else None
    except RecordError: return {"train_eligible": False, "diagnostic": True, "static_checks_pass": False, "reasons": ["goal_contract_invalid", "unstored_inputs_not_authoritative"]}
    why = _static_reasons(episode, g, now)
    return {"train_eligible": False, "diagnostic": True, "static_checks_pass": not why, "reasons": why + ["unstored_inputs_not_authoritative"]}


def _receipt_problems(store, e, g, kind, ref):
    if not ref: return ["missing"]
    try: rec = get_record(store, "verification_receipt", ref)
    except (RecordError, ValueError, OSError): return ["unverifiable"]
    if rec is None: return ["not_stored"]
    p = []
    if rec["receipt_kind"] != kind: p.append("wrong_kind")
    if rec["subject_id"] != e["episode_id"] or rec["subject_sha256"] != episode_core_digest(e): p.append("subject_mismatch")
    if rec["verdict"] != ("passed" if kind == "verification" else "approved"): p.append("verdict")
    if not e["producer_id"] or rec["producer_id"] != e["producer_id"]: p.append("producer_unbound")
    elif rec["actor_id"] == e["producer_id"]: p.append("actor_is_producer")
    if kind == "verification" and (not e["evaluator_revision"] or rec["evaluator_revision"] != e["evaluator_revision"]): p.append("evaluator_revision")
    rid = g and g["trust_registry_id"]
    try: reg = get_record(store, "trust_registry", rid) if rid else None
    except (RecordError, ValueError, OSError): reg = None
    if not rid or rec["registry_id"] != rid or reg is None: p.append("registry_unbound")
    else:
        role = "verifier" if kind == "verification" else "reviewer"
        ent = [x for x in reg["entries"] if x["identity"] == rec["actor_id"] and role in x["roles"]]
        if not ent or (kind == "verification" and not any(x["evaluator_revision"] == e["evaluator_revision"] for x in ent)): p.append("actor_not_trusted")
    return p


def _stored_goal(store, e):
    try: return get_record(store, "goal_contract", e["goal_id"]) if e["goal_id"] else None
    except (RecordError, ValueError, OSError): return None


def eligibility_from_store(store, episode, now=None):
    """AUTHORITATIVE X7 filter. Eligible only if ALL hold: stored+matching goal contract (scope, environment, expiry); stored, hash-verified
    verification receipt bound to THIS episode content, to the episode's evaluator revision, to the goal's trusted registry (verifier listed
    for that revision), with verifier != producer; passed, untainted, clean canary and secret scans, no human intervention, training
    partition. A reviewed tainted episode stays ineligible. Anything missing or unverifiable fails closed."""
    e = episode
    g = _stored_goal(store, e)
    why = _static_reasons(e, g, now)
    bad = _receipt_problems(store, e, g, "verification", e["verification_ref"])
    if bad: why += ["not_independently_verified"] + [f"verification:{b}" for b in bad]
    return {"train_eligible": not why, "reasons": why}


def _store_episode(store, body):
    verdict = eligibility_from_store(store, body)
    body = validate("episode", {**body, "train_eligible": verdict["train_eligible"], "eligibility_reasons": verdict["reasons"]})
    return {**_commit(store, [("episode", body["episode_id"], body)])[0], **verdict}


def put_episode(store, episode, *, goal_contract=None, verification=None, now=None):
    """Write an immutable episode with train_eligible/eligibility_reasons COMPUTED here from STORED evidence. goal_contract/verification
    kwargs are accepted for old callers but carry no authority (ignored). A supplied train_eligible=True or reasons list is refused."""
    if isinstance(episode, dict) and (episode.get("train_eligible") or episode.get("eligibility_reasons")):
        raise RecordError("train_eligible/eligibility_reasons are computed by the eligibility filter, not supplied")
    body = validate("episode", episode)
    verdict = eligibility_from_store(store, body, now)
    body["train_eligible"], body["eligibility_reasons"] = verdict["train_eligible"], verdict["reasons"]
    body = validate("episode", body)
    return {**_commit(store, [("episode", body["episode_id"], body)])[0], **verdict}


def verify_episode_eligibility(store, episode_id, goal_contract=None, verification=None, now=None):
    """Recompute the stored-evidence filter; raises if the stored flag differs (tamper, revoked registry, expired goal)."""
    e = get_record(store, "episode", episode_id)
    if e is None: raise KeyError(episode_id)
    v = eligibility_from_store(store, e, now)
    if (e["train_eligible"], e["eligibility_reasons"]) != (v["train_eligible"], v["reasons"]):
        raise RecordError(f"episode {episode_id!r}: stored eligibility {e['train_eligible']} {e['eligibility_reasons']} != recomputed {v}")
    return v


def put_trust_registry(store, registry):
    return put_guarded(store, "trust_registry", registry)


def put_verification_receipt(store, receipt):
    return put_guarded(store, "verification_receipt", receipt)


def make_receipt(episode, *, receipt_id, actor_id, registry_id, receipt_kind="verification", verdict=None, evaluator_revision=None, evidence_ref=None):
    """Receipt body bound to the episode's content digest and producer (the caller still stores it with put_verification_receipt)."""
    e = validate("episode", episode)
    return {"receipt_id": receipt_id, "receipt_kind": receipt_kind, "subject_id": e["episode_id"], "subject_sha256": episode_core_digest(e),
            "verdict": verdict or ("passed" if receipt_kind == "verification" else "approved"), "actor_id": actor_id, "producer_id": e["producer_id"],
            "registry_id": registry_id, "evaluator_revision": evaluator_revision if evaluator_revision is not None else e["evaluator_revision"], "evidence_ref": evidence_ref}


def derived_candidacy(store, episodes):
    """May a skill/memory derived from these episodes become a CANDIDATE? Episodes are always resolved from the STORE: an id is looked up, and a
    supplied body is accepted only if it equals the stored record exactly (a stored tainted episode passed in as untainted, or a body that does not
    exist, is refused). A tainted source needs a STORED, hash-verified review receipt (kind review, approved, bound to the episode content, reviewer
    trusted by the goal's registry, reviewer != producer). Canary/secret scans must be 'clean': pending/unknown/hit all fail closed. Says nothing
    about train eligibility: a reviewed tainted episode stays train_eligible=False."""
    why = []
    for x in episodes:
        eid = x if isinstance(x, str) else x.get("episode_id") if isinstance(x, dict) else None
        try: e = get_record(store, "episode", eid) if isinstance(eid, str) else None
        except (RecordError, ValueError, OSError): why.append(f"unverifiable_episode:{eid}"); continue
        if e is None: why.append(f"unknown_episode:{eid}"); continue
        if isinstance(x, dict):
            try: same = validate("episode", x) == e
            except RecordError: same = False
            if not same: why.append(f"supplied_body_differs_from_stored:{eid}"); continue
        if e["tainted"]:
            bad = _receipt_problems(store, e, _stored_goal(store, e), "review", e["external_review_ref"])
            if bad: why.append(f"tainted_source_unreviewed:{eid}:" + ",".join(bad))
        if e["secret_scan"] != "clean": why.append(f"secret_scan_not_clean:{eid}")
        if e["canary_scan"] != "clean": why.append(f"canary_not_clean:{eid}")
    return {"candidate_allowed": not why, "reasons": why, "train_eligibility_changed": False}


def partition_violations(episodes):
    """Task variants that appear in more than one disjoint role (development/synthetic/smoke/validation/old/transfer/final/public_anchor)."""
    seen = {}
    for e in episodes:
        if e["partition"] in DISJOINT_PARTITIONS: seen.setdefault(e["task_variant"], set()).add(e["partition"])
    return [{"task_variant": k, "partitions": sorted(v)} for k, v in sorted(seen.items()) if len(v) > 1]


def upgrade_v1_episode(v1, *, role=None):
    """v1 -> v2 mapping. A legacy held-out record with no establishable role is REFUSED, never silently treated as development."""
    v1 = dict(v1)
    v1.pop("schema_version", None)
    part = v1.pop("partition", None) or role
    if part is None or part in ("heldout", "held_out", "holdout"):
        raise RecordError("legacy held-out record: original evaluation role cannot be established; refusing to classify it as development")
    v1["partition"] = part
    return v1
