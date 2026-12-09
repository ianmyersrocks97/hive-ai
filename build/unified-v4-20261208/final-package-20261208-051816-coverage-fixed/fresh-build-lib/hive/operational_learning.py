"""Runtime-owned operational source-improvement loop (P09 lane F). No daemon, queue, store, model call or ceiling of its own: it is a set of deterministic maintenance units
(hive.maintenance._skill_units/learning_unit call `units` and `run_unit`) over the ONE canonical Store, the resource lease gate and the ordinary source-job API.

  observe (failed source jobs, deduplicated by a generic signature, diagnosed ONCE to the cheapest layer) -> operator-registered public hypothesis (immutable
  source contract + acceptance + expected effect, evidence VALIDATED here against the actual retained job) -> runtime claims and submits ONE ordinary background
  source job idempotently -> waits for the job to finish -> records the delivery or the retained failure -> an INDEPENDENT selection_pipeline comparison is attached
  (exact delivered artifacts, evaluator frozen at registration, evaluator != author/producer) -> `SP.evaluate` (pure read) -> records nonpromotion / selected-awaiting-
  activation / awaiting-evaluation. It never decides, activates or promotes: `promoted` is always False here; activation stays with selection_pipeline.decide/activate
  and the production review gate. The candidate job's own checks and episode receipts are recorded as informational and never certify acceptance.

A repeated defect is coalesced (no new record, no queue, no analysis); a new hypothesis for an already-handled family must supersede the head and cite evidence the family
has not used; the old record, job and result stay (history is never rewritten). Direct API for the parent: register, attach_comparison, tick, status (see main())."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from . import resource_leases as RL
from .operator_runtime import Refused, _json, _now, _sha, _txn
from .storage import Store

SCHEMA = "hive-operational-learning-v1"
HYP, STATE, OBS, IDX, BAD = "oplearn/hyp/", "oplearn/state/", "oplearn/obs/", "oplearn/hyps", "oplearn/bad/"
FINAL = {"CANDIDATE_FAILED", "NONPROMOTED", "NONPROMOTED_INCONCLUSIVE", "EVIDENCE_REFUSED", "REGISTRATION_TAMPERED", "OWNERSHIP_CONFLICT", "RUNTIME_REFUSED"}  # a successor may supersede these
LIVE = ("REGISTERED", "SUBMITTING", "SUBMITTED", "AWAITING_COMPARISON", "AWAITING_EVALUATION")  # states a failing unit may be quarantined out of
HELD_MARKERS = ("holdout", "evaluation-reservation", "reserved", "evaluator-private")  # held evaluator material is never a candidate input
EXPECT_KEYS = ("state", "outcome", "attempts", "blocker_kind", "failed_step", "reason_class")
NEXT = {"REGISTERED": "runtime submits the candidate source job at the next idle maintenance cycle", "SUBMITTING": "runtime resumes the idempotent submit",
        "SUBMITTED": "the source job runs through the ordinary supervisor; maintenance watches it", "AWAITING_COMPARISON": "an independent evaluator freezes a selection_pipeline comparison of the exact delivered artifacts; attach_comparison",
        "AWAITING_EVALUATION": "ingest independent outcomes into the frozen comparison; evaluation re-runs only when they change", "SELECTED_AWAITING_ACTIVATION": "parent: selection_pipeline.decide then activate with the production review gate (not promoted)",
        "NONPROMOTED": "register a successor (supersedes) only with evidence this family has not used", "NONPROMOTED_INCONCLUSIVE": "register a successor (supersedes) only with evidence this family has not used",
        "CANDIDATE_FAILED": "register a successor (supersedes) citing the retained candidate failure as new evidence", "SUPERSEDED": "none: a successor owns the family",
        "EVIDENCE_REFUSED": "re-register with the actual retained evidence", "REGISTRATION_TAMPERED": "re-register; the stored record no longer matches its id", "OWNERSHIP_CONFLICT": "a job with this exact contract already existed; supersede with a changed contract",
        "RUNTIME_REFUSED": "inspect the history detail; register a successor (supersedes) once the cause is fixed"}


# ---------------------------------------------------------------- evidence (read from the retained job, never from the operator)
def _sw():
    from . import source_workflow as SW
    return SW


def _observed(s, job_id):
    j = s.get(_sw().JOB + str(job_id))
    if not j:
        raise Refused(f"no retained source job {job_id!r}")
    steps = j.get("steps") or {}
    name, st = next(((k, v) for k, v in sorted(steps.items()) if v.get("state") in ("FAILED", "FAILED_RETRYABLE")), (None, {}))
    reason = (j.get("blocker") or {}).get("reason") or st.get("error")
    m = re.match(r"\s*([A-Za-z_][\w.]*(?:Error|Exception|Refused))", st.get("error") or reason or "")
    return {"job_id": job_id, "state": j["state"], "outcome": j.get("outcome"), "attempts": int(j.get("attempts") or 0), "blocker_kind": (j.get("blocker") or {}).get("kind"),
            "failed_step": name.split("#")[0] if name else None, "reason_class": m.group(1) if m else None, "reason": reason, "contract_ref": j.get("contract_ref"),
            "steps": {k: v.get("state") for k, v in sorted(steps.items())}}


def _facts(j, o):
    """Corrected facts for observe/diagnose/signature ONLY (`_observed` is hashed into registered evidence and must not change). source_workflow never writes job["attempts"], so the real
    attempt count is the larger of it, the propose#N steps and usage.calls. -> (attempts, reason_head): the normalised reason text after `Class:`, so unrelated RuntimeErrors stay apart."""
    j = j if isinstance(j, dict) else {}
    props = sum(1 for k in (j.get("steps") or {}) if str(k).startswith("propose#"))
    n = max(o["attempts"], props, int((j.get("usage") or {}).get("calls") or 0))
    text = str(o["reason"] or "")
    m = re.match(r"\s*[\w.]+:\s*([^:;\n]*)", text)
    head = re.sub(r"\d+", "#", re.sub(r"\b[0-9a-f]{8,}\b", "#", m.group(1) if m else text.split("\n")[0])).strip()[:60]
    return n, head or None


def _signature(o, n, head):
    f = {k: o[k] for k in ("state", "blocker_kind", "failed_step", "reason_class")} | {"reason_head": head, "zero_attempts": n == 0}
    return _sha(_json(f))[:16], f


def _job_sig(s, jid):
    """The current-rule signature of a retained job, or None when it cannot be observed."""
    try:
        o = _observed(s, jid)
        return _signature(o, *_facts(s.get(_sw().JOB + str(jid)), o))[0]
    except Exception:
        return None


def _diagnose(o, n):
    """Cheapest effective layer first (procedure/context/tool/code before policy/weights): deterministic, no model."""
    if o["state"] == "DELIVERED":
        return {"layer": "unknown", "why": "the source job delivered; its bound activation review, not a source-job failure, supplies the defect for the successor"}
    if n == 0 or o["blocker_kind"] in ("preparation", "disk", "resource", "host", "upstream", "reconciliation"):
        return {"layer": "code", "why": "the job failed before any model proposal or in the harness/tool path: model-side learning cannot change it; a source/tool repair can"}
    return {"layer": "procedure", "why": "the job failed after proposals: repair the procedure/context/check before any policy or weight change"}


def _validate_evidence(s, ev):
    if not isinstance(ev, dict) or not ev.get("job_id"):
        raise Refused("evidence needs job_id and an expect object")
    exp = ev.get("expect") or {}
    if not isinstance(exp, dict) or not (set(exp) & (set(EXPECT_KEYS) | {"reason_contains"})):
        raise Refused(f"evidence.expect must state what the retained job shows (any of {EXPECT_KEYS} / reason_contains)")
    o = _observed(s, ev["job_id"])
    SW = _sw()
    if o["state"] not in SW.TERMINAL:
        raise Refused(f"evidence must be a retained terminal, non-delivered job; {ev['job_id']} is {o['state']}")
    if o["state"] == "DELIVERED":
        # A delivery remains DELIVERED. Only a separately retained, bound review
        # can make it evidence for a successor; never rewrite the job as failed.
        ref = ev.get("retention_ref")
        try:
            review = s.read_artifact(ref)
            st = s.get(STATE + review["hid"]) or {}
            good = (review.get("kind") == "oplearn_retention" and review.get("job_id") == ev["job_id"]
                    and st.get("state") in ("NONPROMOTED", "SUPERSEDED") and st.get("retention_ref") == ref
                    and st.get("job_id") == ev["job_id"] and review.get("delivery", {}).get("job_id") == ev["job_id"]
                    and review.get("candidate") == st.get("candidate") and review.get("comparison") == st.get("comparison")
                    and review.get("delivery") == st.get("delivery") and review.get("promoted") is False
                    and bool(review.get("evidence_refs")) and _delivered_ok(s, review["delivery"])[0])
            if not good: raise ValueError("retention binding differs")
            for r in [*review["evidence_refs"], review["delivery"]["evidence_ref"], review["delivery"]["manifest_ref"]]: s.read_artifact(r)
        except (KeyError, TypeError, ValueError, OSError, AttributeError):
            raise Refused("evidence must be a retained terminal, non-delivered job or a DELIVERED candidate with its canonical bound retention review") from None
        o = {**o, "retention_ref": ref}
    bad = [k for k in EXPECT_KEYS if k in exp and exp[k] != o[k]]
    if "reason_contains" in exp and str(exp["reason_contains"]) not in (o["reason"] or ""):
        bad.append("reason_contains")
    if bad:
        raise Refused("retained job does not show the claimed evidence: " + ", ".join(f"{k} (actual {o.get(k)!r})" for k in bad if k != "reason_contains") + (" reason_contains" if "reason_contains" in bad else ""))
    return o


# ---------------------------------------------------------------- registration (operator, explicit)
def _core(r):
    return {k: r[k] for k in ("family", "supersedes", "defect", "evidence_sha256", "contract_sha256", "acceptance", "expected_effect", "author")}


def _hid(r):
    return "ol-" + _sha(_json(_core(r)))[:16]


def _held(p):
    return any(m in str(p).replace("\\", "/").lower() for m in HELD_MARKERS)


def _producers(author, contract, episode=None):
    """Every identity that produced or can influence the candidate: the hypothesis author, the local backend, the native harness model + route, and the episode's recorded models."""
    h = contract.get("harness") if isinstance(contract.get("harness"), dict) else {}
    pv = (episode or {}).get("provenance") or {}
    vals = [author, contract.get("backend"), h.get("model"), h.get("route"), *(pv.get("requested_models") or []), *(pv.get("provider_reported_models") or [])]
    return {str(v).strip().casefold() for v in vals if v and str(v).strip()}


def _same_path(a, b):
    return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))


def register(store_root, *, family, defect, evidence, contract, acceptance, expected_effect, author, supersedes=None):
    """Record one public repair hypothesis. contract = a complete hive-source-contract-v1 (what to change, allowed files, the project's checks); acceptance = {evaluator_identity,
    evaluator_sha256, requirement{id,revision}, [evaluator_path]} frozen NOW, before any candidate outcome; evidence = {job_id, expect{...}} validated against the actual retained
    job. Idempotent for identical input. -> {hid, created, revision, signature}. Refuses held-evaluator paths, an evaluator that is the author/producer or editable by the job,
    a repeated family without `supersedes`=head, and (for a successor) evidence the family already used."""
    SW = _sw()
    for k, v in (("family", family), ("defect", defect), ("author", author)):
        if not isinstance(v, str) or not v.strip():
            raise Refused(f"{k} must be a non-empty string")
    if not expected_effect:
        raise Refused("expected_effect is required (what should change, how it will be measured)")
    bad = SW.contract_problems(contract)
    if bad:
        raise Refused("invalid source contract: " + "; ".join(bad))
    a = acceptance if isinstance(acceptance, dict) else {}
    req = a.get("requirement") or {}
    if not (a.get("evaluator_identity") and re.fullmatch(r"[0-9a-f]{64}", str(a.get("evaluator_sha256"))) and req.get("id") and req.get("revision")):
        raise Refused("acceptance needs evaluator_identity, evaluator_sha256 (64 hex), requirement{id,revision}")
    if contract.get("resident_context"):
        raise Refused("resident_context contracts need a real foreground local call; operational candidates always run in the background")
    if a["evaluator_identity"].strip().casefold() in _producers(author, contract):
        raise Refused("the acceptance evaluator must be independent of the hypothesis author and the candidate's model/route")
    if not a.get("evaluator_path"):
        raise Refused("acceptance.evaluator_path is required: the evaluator file is content-verified and path-bound")
    try:
        digest = hashlib.sha256(Path(a["evaluator_path"]).read_bytes()).hexdigest()
    except OSError as e:
        raise Refused(f"acceptance.evaluator_path unreadable: {type(e).__name__}")
    if digest != a["evaluator_sha256"]:
        raise Refused("evaluator_path content does not match evaluator_sha256")
    repo = Path(contract["repository"]["path"])
    held = [p for p in [str(repo), *contract["allowed_files"], *[r.get("file") for r in contract["regions"] if r.get("file")], *contract.get("context_files", []), *[x.get("from") for x in contract.get("assets") or []]] if p and _held(p)]
    if held:
        raise Refused(f"held evaluator material cannot be a candidate input: {held[:3]}")
    if a.get("evaluator_path"):
        try:
            rel = Path(a["evaluator_path"]).resolve().relative_to(repo.resolve()).as_posix()
        except ValueError:
            rel = None
        if rel is not None and rel in {Path(x).as_posix() for x in contract["allowed_files"]}:
            raise Refused("the acceptance checker is a file the candidate job may edit: an author cannot certify its own change")
    s = Store(store_root)
    try:
        obs = _validate_evidence(s, evidence)
        n, head = _facts(s.get(SW.JOB + str(evidence["job_id"])), obs)
        sig, _ = _signature(obs, n, head)
        ref = s.put_artifact(contract)
        rec = {"schema": SCHEMA, "family": family.strip(), "supersedes": supersedes, "defect": defect.strip(), "evidence": {"job_id": evidence["job_id"], "expect": evidence["expect"], "observed": obs, **({"retention_ref": evidence["retention_ref"]} if evidence.get("retention_ref") else {})},
               "evidence_sha256": _sha(_json(obs)), "obs_signature": sig, "diagnosis": _diagnose(obs, n), "contract_ref": ref, "contract_sha256": _sha(_json(contract)), "acceptance": a,
               "expected_effect": expected_effect, "author": author.strip(), "registered_at": _now()}
        rec["hid"] = hid = _hid(rec)
        with _txn(s):
            if s.get(HYP + hid):
                return {"hid": hid, "created": False, "revision": s.get(HYP + hid)["revision"], "signature": sig}
            idx = s.get(IDX, [])
            fam = sorted((s.get(HYP + h) for h in idx if s.get(HYP + h)["family"] == rec["family"]), key=lambda h: h["revision"])
            if fam:
                head = fam[-1]
                if supersedes != head["hid"]:
                    raise Refused(f"family {family!r} exists: a new hypothesis must supersede its head {head['hid']}")
                if rec["evidence_sha256"] in {h["evidence_sha256"] for h in fam}:
                    raise Refused("NO_NEW_EVIDENCE: this family already handled that exact retained evidence")
                hs = s.get(STATE + head["hid"])
                if hs["state"] not in FINAL | {"REGISTERED"}:
                    raise Refused(f"head {head['hid']} is {hs['state']}: let it finish (or fail) before a successor")
                jid = str(evidence["job_id"])
                famsigs = {_job_sig(s, h["evidence"]["job_id"]) or h["obs_signature"] for h in fam}
                if not (jid == hs.get("job_id") or sig not in famsigs or str((s.get(SW.JOB + jid) or {}).get("created_at") or "") > head["registered_at"]):
                    raise Refused("NO_NEW_EVIDENCE: that job is an older repeat of a defect this family already handled (cite the head's own candidate job, a different defect, or a job created after the head)")
                rec["revision"] = head["revision"] + 1
            elif supersedes:
                raise Refused("supersedes names no hypothesis of this family")
            else:
                rec["revision"] = 1
            s.set(HYP + hid, rec)
            s.set(STATE + hid, {"hid": hid, "family": rec["family"], "revision": rec["revision"], "state": "REGISTERED", "history": [{"state": "REGISTERED", "at": _now(), "detail": None}], "next": NEXT["REGISTERED"]})
            s.set(IDX, idx + [hid])
            if fam:
                _move(s, fam[-1]["hid"], "SUPERSEDED", superseded_by=hid)
        return {"hid": hid, "created": True, "revision": rec["revision"], "signature": sig}
    finally:
        s.close()


def _move(s, hid, to, expect=None, **fields):
    """Inside the caller's transaction. False when the record is not in one of the `expect` states (another process moved it first)."""
    st = s.get(STATE + hid)
    if expect and st["state"] not in expect:
        return False
    st["history"].append({"state": to, "at": _now(), "detail": fields.get("detail")})
    st.update({k: v for k, v in fields.items() if k != "detail"}, state=to, next=NEXT.get(to, ""))
    s.set(STATE + hid, st)
    return True


def _load(s, hid):
    """The stored registration, verified: id recomputed from its fields, contract artifact intact. Raises Refused on any mismatch (tamper)."""
    r = s.get(HYP + hid)
    if not r:
        raise Refused(f"unknown hypothesis {hid}")
    try:
        contract = s.read_artifact(r["contract_ref"])
    except (ValueError, OSError) as e:
        raise Refused(f"registered contract unreadable: {e}")
    if _sha(_json(contract)) != r["contract_sha256"] or _hid(r) != hid or r["evidence_sha256"] != _sha(_json(r["evidence"]["observed"])):
        raise Refused("registration does not match its id (record or contract was altered)")
    return r, contract


# ---------------------------------------------------------------- units (read-only; the scheduler runs them one per cycle)
def _eval_key(s, cid):
    from .run_state import RunStates
    try:
        state = RunStates(s).resume(cid)["state"]
    except Exception:
        state = None
    return _sha(_json({"outcomes": s.get("selection/outcomes/" + cid, []), "run": state}))


def _wanted(s, SW, hid):
    """The unit kind a hypothesis needs now, or None. Unguarded on purpose: a malformed record raises here and `units` turns that into an `oplearn_inspect` unit that quarantines it."""
    st = s.get(STATE + hid)
    state = st["state"]
    if state in ("REGISTERED", "SUBMITTING"):
        return "oplearn_submit"
    if state == "SUBMITTED" and ((s.get(SW.JOB + st["job_id"]) or {}).get("state") in SW.TERMINAL):
        return "oplearn_watch"
    if state == "AWAITING_EVALUATION" and st.get("eval_key") != _eval_key(s, st["comparison"]):
        return "oplearn_evaluate"
    return None


def actionable(s):
    """Supervisor cadence seam: hids whose submit or watch step is ready now. Caller owns `s` (never opened/closed/transacted here); plain key reads only, no RunStates, no observation scan."""
    SW, out = _sw(), []
    for hid in s.get(IDX, []) or []:
        st = s.get(STATE + str(hid))
        if not isinstance(st, dict):
            continue
        if st.get("state") in ("REGISTERED", "SUBMITTING"):
            out.append(hid)
        elif st.get("state") == "SUBMITTED":
            j = s.get(SW.JOB + str(st.get("job_id")))
            if isinstance(j, dict) and j.get("state") in SW.TERMINAL:
                out.append(hid)
    return out


def units(store_root, observe=True, kinds=None):
    SW, out, s = _sw(), [], Store(store_root)
    try:
        for hid in s.get(IDX, []):
            try:
                kind = _wanted(s, SW, hid)
            except Exception:
                kind = "oplearn_inspect"
            if kind and (kinds is None or kind in kinds):
                out.append({"tier": 1, "kind": kind, "id": hid, "need": (0, 0, 0), "category": "maintenance"})  # submit only queues the job (no inference): the job's own work is gated at dispatch
        if observe and (kinds is None or "oplearn_observe" in kinds) and _unobserved(s):
            out.append({"tier": 2, "kind": "oplearn_observe", "id": "observe", "need": (0, 0, 0), "category": "maintenance"})
    finally:
        s.close()
    return out


def _owned_jobs(s):
    return {(s.get(STATE + h) or {}).get("job_id") for h in s.get(IDX, [])} - {None}


def _unobserved(s):
    SW = _sw()
    seen = _owned_jobs(s)
    for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (OBS + "%",)).fetchall():
        rec = s.get(k)
        seen |= set(rec["jobs"]) if isinstance(rec, dict) and isinstance(rec.get("jobs"), list) else set()
    jobs = s.get(SW.IDX, [])
    return [i for i in (jobs if isinstance(jobs, list) else []) if i not in seen and not s.get(BAD + str(i)) and isinstance(s.get(SW.JOB + str(i)), dict) and s.get(SW.JOB + str(i)).get("state") == "FAILED"]


def _quarantine(store_root, unit, e):
    """Retain a unit's error and stop scheduling it so other hypotheses can progress. An unavailable Store cannot be quarantined until it can record the failure."""
    detail = f"{type(e).__name__}: {str(e)[:300]}"
    try:
        s = Store(store_root)
        try:
            with _txn(s):
                st = s.get(STATE + unit["id"])
                if not isinstance(st, dict) or not isinstance(st.get("history"), list):
                    s.set(STATE + unit["id"], {"hid": unit["id"], "state": "RUNTIME_REFUSED", "corrupt_state": repr(st)[:300], "next": NEXT["RUNTIME_REFUSED"],
                                              "history": [{"state": "RUNTIME_REFUSED", "at": _now(), "detail": detail}]})
                    return {"did_work": True, "outcome": "refused: record unreadable (" + detail[:120] + ")", "status": "NEEDS_INPUT"}
                submitted = s.get("task/submission/" + str(st.get("intent_id"))) if st.get("intent_id") else None
                _move(s, unit["id"], "RUNTIME_REFUSED", LIVE, detail=detail, **({"job_id": submitted} if submitted else {}))
        finally:
            s.close()
    except Exception as e2:  # the store itself is unusable: nothing can be recorded, nothing was done
        return {"did_work": False, "outcome": f"unit failed and could not be recorded: {type(e2).__name__}", "status": "NEEDS_INPUT"}
    return {"did_work": True, "outcome": "refused: " + detail[:160], "status": "NEEDS_INPUT"}


def run_unit(store_root, unit, ctx):
    """One unit -> {did_work, outcome, status?, detail?, next_action?}. Yields (did_work False, yielded True) while foreground work waits. Never raises: a failing unit is quarantined
    (hypothesis -> RUNTIME_REFUSED, retained) or reported (observe), so one bad record cannot starve the others or end the caller's loop."""
    try:
        if ctx["queue_waiting"]():
            return {"did_work": False, "yielded": True, "outcome": "foreground work is waiting"}
        fn = {"oplearn_submit": _do_submit, "oplearn_watch": _do_watch, "oplearn_evaluate": _do_evaluate, "oplearn_observe": _do_observe, "oplearn_inspect": _do_inspect}[unit["kind"]]
        return fn(store_root, unit["id"], ctx)
    except Exception as e:
        if unit["kind"] == "oplearn_observe":
            return {"did_work": False, "outcome": f"observe failed: {type(e).__name__}: {str(e)[:200]}", "status": "NEEDS_INPUT"}
        return _quarantine(store_root, unit, e)


def tick(store_root, ctx=None, observe=True, kinds=None):
    """Standalone cycle for the parent/CLI/supervisor: the first unit that does work, gated exactly like maintenance (foreground queue, pause/stop, resource lease). A unit that does
    no work never starves the ones behind it. None when idle; `observe=False` leaves the observation scan (and its writes) to the explicit/maintenance path."""
    ctx = ctx or default_ctx(store_root)
    if ctx["queue_waiting"]():
        return {"yielded": True}
    blocked = None
    with RL.background_work():
        pending = units(store_root, observe) if kinds is None else units(store_root, observe, kinds=kinds)
        for u in sorted(pending, key=lambda u: (u["tier"], u["id"])):
            if any(u["need"]):
                ok, why = RL.eligible(store_root, *u["need"], category=u["category"])
                if not ok:
                    blocked = blocked or {"kind": u["kind"], "id": u["id"], "did_work": False, "status": "LOCAL_RESOURCE_LIMIT", "outcome": why}
                    continue
            r = {"kind": u["kind"], "id": u["id"], **run_unit(store_root, u, ctx)}
            if r.get("did_work") or r.get("yielded"):
                return r
            blocked = blocked or r
    return blocked


def default_ctx(store_root):
    """queue_waiting = maintenance.default_ctx's live queue look + the supervisor pause/stop controls + any runnable source job (our own candidate runs first)."""
    from . import maintenance as M
    from . import supervisor as SV
    base, SW = M.default_ctx(store_root), _sw()

    def waiting():
        s = Store(store_root)
        try:
            ctl = s.get(SV.CTL, {})
            return bool(ctl.get("pause") or ctl.get("stop") or (Path(store_root) / "STOP").exists() or SW.next_runnable(s))
        finally:
            s.close()
    return {**base, "queue_waiting": lambda: base["queue_waiting"]() or waiting()}


# ---------------------------------------------------------------- the steps
def _result(did, outcome, **kw):
    return {"did_work": did, "outcome": outcome, **kw}


def _load_or_tamper(s, hid, expect):
    """(registration, contract), or None after moving the hypothesis to REGISTRATION_TAMPERED (a record that no longer matches its id is never acted on)."""
    try:
        return _load(s, hid)
    except Refused as e:
        with _txn(s):
            _move(s, hid, "REGISTRATION_TAMPERED", expect, detail=str(e)[:300])
        return None


def _do_inspect(store_root, hid, ctx):
    """Re-run the unit predicate unguarded: a malformed record raises (run_unit quarantines it); a record that has since become well-formed is simply not pending."""
    s = Store(store_root)
    try:
        _wanted(s, _sw(), hid)
        return _result(False, "nothing pending")
    finally:
        s.close()


def _delivered_ok(s, d):
    """(ok, why): the job is still DELIVERED and its delivery receipt still names the refs recorded when it was watched (a rollback or rewrite invalidates the comparison)."""
    j = s.get(_sw().JOB + str(d["job_id"])) or {}
    dl = ((j.get("steps") or {}).get("deliver") or {}).get("receipt") or {}
    if j.get("state") != "DELIVERED":
        return False, f"candidate job {d['job_id']} is {j.get('state')}, no longer DELIVERED"
    if (dl.get("evidence_ref"), dl.get("manifest_ref")) != (d["evidence_ref"], d["manifest_ref"]):
        return False, f"candidate job {d['job_id']} delivery receipt changed since it was recorded"
    return True, None


def _do_submit(store_root, hid, ctx):
    SW = _sw()
    s = Store(store_root)
    try:
        loaded = _load_or_tamper(s, hid, ("REGISTERED", "SUBMITTING"))
        if loaded is None:
            return _result(True, "refused: registration does not match its id", status="NEEDS_INPUT")
        r, contract = loaded
        try:
            current_evidence = _validate_evidence(s, r["evidence"])
        except Refused:
            current_evidence = None
        if current_evidence is None or _sha(_json(current_evidence)) != r["evidence_sha256"]:  # recheck both the outcome and an optional bound retention review
            with _txn(s):
                _move(s, hid, "EVIDENCE_REFUSED", ("REGISTERED", "SUBMITTING"), detail="retained evidence changed since registration")
            return _result(True, "refused: retained evidence changed since registration", status="NEEDS_INPUT")
        intent = "oplearn:" + hid
        expected = "sj-" + SW._sha(SW._canon(SW._hydrate(store_root, contract)))[:12]
        with _txn(s):
            st = s.get(STATE + hid)
            if st["state"] not in ("REGISTERED", "SUBMITTING"):
                return _result(False, "moved by another process")
            if st["state"] == "REGISTERED":
                if s.get(SW.JOB + expected) and not s.get("task/submission/" + intent):  # a job with this exact contract is not ours: never adopt it
                    _move(s, hid, "OWNERSHIP_CONFLICT", ("REGISTERED",), job_id=expected, detail="job existed before the runtime claim")
                    return _result(True, "ownership conflict: " + expected, status="NEEDS_INPUT")
                _move(s, hid, "SUBMITTING", ("REGISTERED",), intent_id=intent, expected_job_id=expected, claimed_at=_now())
        if ctx["queue_waiting"]():  # foreground work arrived after the claim: the claim stays and the idempotent submit resumes later
            return _result(False, "yielded to foreground after claim", yielded=True)
        if s.get(SW.JOB + expected) and not s.get("task/submission/" + intent):  # someone else queued the exact contract after our claim: SW.submit would adopt it
            with _txn(s):
                _move(s, hid, "OWNERSHIP_CONFLICT", ("SUBMITTING",), job_id=expected, detail="job appeared after the runtime claim, before submit")
            return _result(True, "ownership conflict: " + expected, status="NEEDS_INPUT")
    finally:
        s.close()
    try:
        with RL.background_work():  # marks the request as background; native harness dispatch has its own priority policy
            job = SW.submit(store_root, contract, intent_id=intent, exclusive_intent=True)
    except SW.SubmissionConflict as e:
        s = Store(store_root)
        try:
            with _txn(s):
                _move(s, hid, "OWNERSHIP_CONFLICT", ("SUBMITTING",), job_id=expected, detail=str(e))
        finally:
            s.close()
        return _result(True, "ownership conflict: " + expected, status="NEEDS_INPUT")
    s = Store(store_root)
    try:
        if job["job_id"] != expected:
            raise RuntimeError(f"submitted {job['job_id']} but claimed {expected}")
        if str(job.get("created_at") or "") < str(s.get(STATE + hid).get("claimed_at") or ""):  # the job predates our claim: it is not ours
            with _txn(s):
                _move(s, hid, "OWNERSHIP_CONFLICT", ("SUBMITTING",), job_id=job["job_id"], detail="submitted job predates the runtime claim")
            return _result(True, "ownership conflict: " + job["job_id"], status="NEEDS_INPUT")
        with _txn(s):
            _move(s, hid, "SUBMITTED", ("SUBMITTING",), job_id=job["job_id"], submitted_at=_now(), background=bool(job.get("background")))
        return _result(True, f"submitted {job['job_id']}", detail={"job_id": job["job_id"], "background": bool(job.get("background"))}, next_action=NEXT["SUBMITTED"])
    finally:
        s.close()


def _do_watch(store_root, hid, ctx):
    SW = _sw()
    s = Store(store_root)
    try:
        loaded = _load_or_tamper(s, hid, ("SUBMITTED",))
        if loaded is None:
            return _result(True, "refused: registration does not match its id", status="NEEDS_INPUT")
        r, contract = loaded
        st = s.get(STATE + hid)
        job = s.get(SW.JOB + st["job_id"])
        if job["state"] not in SW.TERMINAL:
            return _result(False, f"job {job['job_id']} is {job['state']}")
        o = _observed(s, job["job_id"])
        if job["state"] != "DELIVERED":
            with _txn(s):
                _move(s, hid, "CANDIDATE_FAILED", ("SUBMITTED",), job_evidence=o, job_evidence_sha256=_sha(_json(o)), retained=True)
            return _result(True, f"candidate job {o['state']}: failure retained", detail=o, next_action=NEXT["CANDIDATE_FAILED"])
        dl = ((job.get("steps") or {}).get("deliver") or {}).get("receipt") or {}
        why = changed = checks = None
        try:
            ev = s.read_artifact(dl["evidence_ref"]); s.read_artifact(dl["manifest_ref"])
            changed = [str(c) for c in ev["changed_files"]]
            checks = [{k: c.get(k) for k in ("name", "status")} for c in ev["checks"]]
        except (KeyError, TypeError, AttributeError, ValueError, OSError) as e:
            why = f"delivery evidence unreadable or malformed: {type(e).__name__}"
        else:
            p = r["acceptance"].get("evaluator_path")
            if p:
                try:
                    rel = Path(p).resolve().relative_to(Path(contract["repository"]["path"]).resolve()).as_posix()
                except ValueError:
                    rel = None
                if rel in {Path(c).as_posix() for c in changed}:
                    why = f"the candidate edited the acceptance checker {rel}"
        if why:
            with _txn(s):
                _move(s, hid, "CANDIDATE_FAILED", ("SUBMITTED",), job_evidence=o, job_evidence_sha256=_sha(_json(o)), retained=True, detail=why)
            return _result(True, why, next_action=NEXT["CANDIDATE_FAILED"])
        delivery = {"job_id": job["job_id"], "evidence_ref": dl["evidence_ref"], "manifest_ref": dl["manifest_ref"], "patch_sha256": dl.get("patch_sha256"), "changed_files": changed,
                    "author_receipts": {"certify_acceptance": False, "note": "the job's own checks/episode are informational; acceptance is only an independent selection_pipeline comparison",
                                        "checks": checks}}
        with _txn(s):
            _move(s, hid, "AWAITING_COMPARISON", ("SUBMITTED",), delivery=delivery)
        return _result(True, "delivered: awaiting independent comparison", detail={"job_id": job["job_id"]}, status="AWAITING_CHECK", next_action=NEXT["AWAITING_COMPARISON"])
    finally:
        s.close()


def _cand_refs(s, h):
    from . import lineage as L
    m = L.metadata_of(s, h)
    return {m["candidate_ref"], *m["output_refs"]}  # NOT source_refs: citing the delivery as a source is a derived variant, not the delivered artifact


def attach_comparison(store_root, hid, comparison_id):
    """Bind a frozen selection_pipeline comparison to a delivered hypothesis. Refuses unless: the delivered job is still DELIVERED with the recorded receipt; the evaluator is the one
    frozen at registration (identity+sha, exact registered path, file content unchanged) and is not the author or any producer (author, backend, native harness model/route, episode
    models) of the candidate; the requirement matches; exactly one candidate has BOTH exact delivered artifacts (evidence + manifest) as its candidate/output refs; an incumbent exists.
    Writes only the binding."""
    from . import selection_pipeline as SP
    SW, s = _sw(), Store(store_root)
    try:
        r, contract = _load(s, hid)
        st = s.get(STATE + hid)
        if st["state"] != "AWAITING_COMPARISON":
            raise Refused(f"{hid} is {st['state']}: only a delivered, uncompared hypothesis takes a comparison")
        ok, why = _delivered_ok(s, st["delivery"])
        if not ok:
            with _txn(s):
                _move(s, hid, "CANDIDATE_FAILED", ("AWAITING_COMPARISON",), retained=True, detail=why)
            raise Refused(why)
        try:
            spec, _ = SP.frozen(s, comparison_id)
        except SP.SelectionError as e:
            raise Refused(str(e))
        a, ev, d = r["acceptance"], spec["evaluator"], st["delivery"]
        producers = _producers(r["author"], contract, s.get(SW.EPI + d["job_id"]))
        exact = {d["evidence_ref"], d["manifest_ref"]}
        mine = [c for c in spec["candidates"] if exact <= _cand_refs(s, c)]
        bad = []
        if (ev["identity"], ev["sha256"]) != (a["evaluator_identity"], a["evaluator_sha256"]):
            bad.append("evaluator is not the one frozen at registration")
        if not ev.get("path") or not a.get("evaluator_path") or not _same_path(ev["path"], a["evaluator_path"]):
            bad.append("comparison evaluator must be the registered file at its exact registered path")
        else:
            try:
                changed = hashlib.sha256(Path(a["evaluator_path"]).read_bytes()).hexdigest() != a["evaluator_sha256"]
            except OSError:
                changed = True
            if changed:
                bad.append("evaluator file content changed since registration (or is unreadable)")
        if ev["identity"].casefold() in producers or any(spec["authors"][c].casefold() == ev["identity"].casefold() for c in mine):
            bad.append("evaluator is the author or a producer of the candidate")
        if {k: spec["requirement"].get(k) for k in ("id", "revision")} != a["requirement"]:
            bad.append("comparison requirement differs from the registered acceptance")
        if len(mine) != 1:
            bad.append(f"exactly one candidate must carry the delivered artifacts (found {len(mine)})")
        if spec["incumbent"] is None or spec["incumbent"] in mine:
            bad.append("the comparison needs an incumbent other than the candidate")
        if bad:
            raise Refused("; ".join(bad))
        with _txn(s):
            _move(s, hid, "AWAITING_EVALUATION", ("AWAITING_COMPARISON",), comparison=comparison_id, candidate=mine[0], incumbent=spec["incumbent"], evidence_class=spec["evidence_class"],
                  independent_dataset_holdout=spec.get("independent_dataset_holdout", True), eval_key=None)
        return {"hid": hid, "state": "AWAITING_EVALUATION", "candidate": mine[0], "incumbent": spec["incumbent"]}
    finally:
        s.close()


def retain_candidate(store_root, hid, *, reason, evidence_refs, authority):
    """Explicit activation-authority refusal; append evidence and retain a delivered candidate.

    This never changes the source job, comparison outcomes or checkpoint. A bound
    retention record can support a successor, without relabelling delivery as failure.
    The authority string is audit identity, not an authentication mechanism.
    """
    if not isinstance(reason, str) or not reason.strip() or not isinstance(authority, str) or not authority.strip():
        raise Refused("retention requires a reason and activation authority")
    if not isinstance(evidence_refs, (list, tuple)) or not evidence_refs or not all(isinstance(r, str) for r in evidence_refs):
        raise Refused("retention requires immutable structured review evidence")
    s = Store(store_root)
    try:
        registered, contract = _load(s, hid)
        if authority.strip().casefold() in _producers(registered["author"], contract):
            raise Refused("candidate author cannot be its activation authority")
        with _txn(s):
            st = s.get(STATE + hid)
            if st["state"] not in ("AWAITING_EVALUATION", "SELECTED_AWAITING_ACTIVATION", "NONPROMOTED", "NONPROMOTED_INCONCLUSIVE"):
                raise Refused("retention requires a delivered candidate with an attached comparison")
            if not st.get("comparison") or not st.get("candidate") or not st.get("delivery") or not _delivered_ok(s, st["delivery"])[0]:
                raise Refused("retention delivery is missing or changed")
            for ref in evidence_refs:
                try:
                    doc = s.read_artifact(ref)
                except (ValueError, OSError) as e:
                    raise Refused(f"retention evidence unreadable: {e}") from None
                if (not isinstance(doc, dict) or doc.get("comparison") != st["comparison"] or doc.get("candidate") != st["candidate"]
                        or doc.get("job_id", doc.get("job")) != st["job_id"]):
                    raise Refused("retention evidence must bind this job, candidate and comparison")
            rec = {"kind": "oplearn_retention", "hid": hid, "job_id": st["job_id"], "candidate": st["candidate"], "comparison": st["comparison"],
                   "delivery": st["delivery"], "evidence_refs": sorted(set(evidence_refs)), "reason": reason.strip(), "authority": authority.strip(), "promoted": False}
            prior = s.read_artifact(st["retention_ref"]) if st.get("retention_ref") else None
            if isinstance(prior, dict) and all(prior.get(k) == v for k, v in rec.items()):
                return {"retention_ref": st["retention_ref"], "state": st["state"], "created": False}
            ref = s.put_artifact({**rec, "at": _now()})
            _move(s, hid, "NONPROMOTED", retention_ref=ref, retained=True, activation_decision="REFUSED", promoted=False,
                  detail={"reason": rec["reason"], "evidence_ref": ref, "authority": rec["authority"]})
            return {"retention_ref": ref, "state": "NONPROMOTED", "created": True}
    finally:
        s.close()


def _do_evaluate(store_root, hid, ctx):
    from . import selection_pipeline as SP
    s = Store(store_root)
    try:
        if _load_or_tamper(s, hid, ("AWAITING_EVALUATION",)) is None:
            return _result(True, "refused: registration does not match its id", status="NEEDS_INPUT")
        st = s.get(STATE + hid)
        ok, why = _delivered_ok(s, st["delivery"])
        if not ok:  # a rollback after attach: the evaluated artifacts are no longer the delivery
            with _txn(s):
                _move(s, hid, "CANDIDATE_FAILED", ("AWAITING_EVALUATION",), retained=True, detail=why)
            return _result(True, why, next_action=NEXT["CANDIDATE_FAILED"])
        key = _eval_key(s, st["comparison"])
        try:
            d = SP.evaluate(s, st["comparison"])
        except SP.SelectionError as e:
            with _txn(s):
                _move(s, hid, "AWAITING_EVALUATION", ("AWAITING_EVALUATION",), eval_key=key, evaluation_error=str(e)[:300])
            return _result(True, "evaluation unavailable: " + str(e)[:160], status="AWAITING_CHECK")
        n_unknown = len(d.get("unknown") or [])
        ref = s.put_artifact({"kind": "oplearn_result", "hid": hid, "comparison": st["comparison"], "candidate": st["candidate"], "incumbent": st["incumbent"], "decision": d["decision"], "winner": d["winner"],
                              "reasons": d["reasons"], "unknown": n_unknown, "evidence_class": d["evidence_class"], "independent_dataset_holdout": d["independent_dataset_holdout"], "promoted": False})
        if d["decision"] == "INCONCLUSIVE" and n_unknown:
            to = "AWAITING_EVALUATION"
        elif d["decision"] == "SELECTED" and d["winner"] == st["candidate"]:
            to = "SELECTED_AWAITING_ACTIVATION"
        elif d["decision"] in ("SELECTED", "KEEP_INCUMBENT"):
            to = "NONPROMOTED"
        else:
            to = "NONPROMOTED_INCONCLUSIVE"
        with _txn(s):
            _move(s, hid, to, ("AWAITING_EVALUATION",), eval_key=key, result_ref=ref, decision=d["decision"], promoted=False, unknown=n_unknown, evaluation_error=None)
        return _result(True, f"{d['decision']} -> {to} (promoted: False)", detail={"result_ref": ref, "unknown": n_unknown, "reasons": d["reasons"][:3]},
                       status="AWAITING_CHECK" if to == "AWAITING_EVALUATION" else None, next_action=NEXT[to])
    finally:
        s.close()


def _do_observe(store_root, _id, ctx):
    SW, s = _sw(), Store(store_root)
    try:
        new, covered, bad = [], 0, []
        with _txn(s):
            for jid in _unobserved(s):
                try:  # one malformed job is quarantined (never re-scanned) so it cannot block the rest
                    o = _observed(s, jid)
                    n, head = _facts(s.get(SW.JOB + str(jid)), o)
                    sig, fields = _signature(o, n, head)
                    rec = s.get(OBS + sig)
                    if rec:  # the same defect again: count it, never re-diagnose or queue
                        rec["jobs"].append(jid); rec["count"] += 1; rec["last_seen"] = _now(); is_new = False
                    else:
                        rec = {"signature": sig, "fields": fields, "first_job": jid, "jobs": [jid], "count": 1, "diagnosis": _diagnose(o, n), "first_seen": _now(), "last_seen": _now(),
                               "next": "register a public repair hypothesis (immutable source contract + acceptance) for this signature"}
                        is_new = True
                except Exception as e:
                    s.set(BAD + str(jid), {"job_id": jid, "error": f"{type(e).__name__}: {str(e)[:200]}", "at": _now()})
                    bad.append(jid)
                    continue
                s.set(OBS + sig, rec)
                if is_new:
                    new.append(sig)
                else:
                    covered += 1
        return _result(True, f"{len(new)} new signature(s), {covered} repeat(s) coalesced" + (f", {len(bad)} malformed job(s) quarantined" if bad else ""), detail={"new": new, "coalesced": covered, "quarantined": bad})
    finally:
        s.close()


# ---------------------------------------------------------------- surfaced state / CLI
def status(store_root):
    SW, s = _sw(), Store(store_root)
    try:
        hyps = []
        for hid in s.get(IDX, []):
            st = s.get(STATE + hid)
            st = st if isinstance(st, dict) else {}
            row = {k: st.get(k) for k in ("hid", "family", "revision", "state", "job_id", "comparison", "decision", "promoted", "next", "superseded_by")} | {"hid": hid}
            if st.get("state") == "RUNTIME_REFUSED":
                row["runtime_error"] = (st.get("history") or [{}])[-1].get("detail") if isinstance(st.get("history"), list) else st.get("corrupt_state")
            j = s.get(SW.JOB + str(st["job_id"])) if st.get("job_id") else None
            if isinstance(j, dict):  # a candidate that parks (BLOCKED / NEEDS_RECONCILIATION / AWAITING_CHECK / PAUSED) never reaches a terminal state: surface it
                b = j.get("blocker") or {}
                row["job"] = {"state": j.get("state"), "desired_state": j.get("desired_state"), "blocker_kind": b.get("kind"), "blocker_reason": str(b.get("reason") or "")[:240],
                              "next_action": j.get("next_action") or b.get("next_action"), "parked": j.get("state") in ("BLOCKED", "NEEDS_RECONCILIATION", "AWAITING_CHECK", "PAUSED", "PREPARATION_REPAIRABLE") or j.get("desired_state") == "PAUSED"}
            hyps.append(row)
        sigs = {i: _job_sig(s, (s.get(HYP + i) or {}).get("evidence", {}).get("job_id")) or (s.get(HYP + i) or {}).get("obs_signature") for i in s.get(IDX, [])}
        obs = [{"signature": o["signature"], "count": o["count"], "layer": o["diagnosis"]["layer"], "first_job": o["first_job"], "hypotheses": [i for i, g in sigs.items() if g == o["signature"]]}
               for o in (s.get(k) for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (OBS + "%",)).fetchall()) if isinstance(o, dict)]
        bad = [s.get(k) for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (BAD + "%",)).fetchall()]
        return {"hypotheses": hyps, "observations": obs, "quarantined_jobs": bad}
    finally:
        s.close()


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="python -m hive.operational_learning", description="register / attach / tick / status over the canonical store")
    p.add_argument("--store", required=True)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("register").add_argument("file", help="JSON: family, defect, evidence, contract, acceptance, expected_effect, author, [supersedes]")
    a = sub.add_parser("attach"); a.add_argument("hid"); a.add_argument("comparison")
    sub.add_parser("tick"); sub.add_parser("status")
    args = p.parse_args(argv)
    out = (register(args.store, **json.loads(Path(args.file).read_text(encoding="utf-8-sig"))) if args.cmd == "register" else attach_comparison(args.store, args.hid, args.comparison) if args.cmd == "attach"
           else tick(args.store) if args.cmd == "tick" else status(args.store))
    print(json.dumps(out, indent=1, sort_keys=True, default=str))


if __name__ == "__main__":
    sys.exit(main())
