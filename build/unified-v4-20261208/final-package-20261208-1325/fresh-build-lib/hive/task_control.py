"""Public task facade over canonical HIVE records: projection, typed intents, host provenance, pending side children.

No function here runs a task or calls a model. Mutations go through the existing work-order / source-job controls or
the side_tasks transactions; side execution happens only inside the registered supervisor (side_tasks.drain).

Request: ONE flat JSON object. Fields outside the kind's scope are refused here (not only by the surface).
  envelope : kind, task_id, expected_revision, intent_id, invocation_id, turn, operation_id, attempt
  ask      : text (the question), context, evidence, mode (status|interpret)
  steer    : text, evidence
  enqueue  : contract (work order or source contract), text (note); optional task_id/expected_revision link the follow-up
  new_task : contract
  pause    : reason              resume : pause_intent_id, reason              cancel : reason
  promote  : task_id = the side child, destination_task_id, evidence [exactly one {ref, sha256} = the child's answer],
             mode (attach_evidence|steer; default attach_evidence), reason (note), reconcile {against_revision, note}
evidence items are {ref, sha256}: ref is a Store artifact the parent record names (receipts, observations, binding_ref)
or <task_id>/step<i>/<rel> from the parent's committed output manifests; anything else refuses.
expected_revision is required for steer/pause/resume/cancel/promote (promote: the DESTINATION's revision).
Addressed fields (attempt/turn/operation_id/invocation_id) must name the current turn (side_tasks.current) and are
checked in the same commit as the effect; they are refused for status/enqueue/new_task/promote.
Every non-status intent is once-only per intent_id: an identical repeat returns the original result; a changed payload
refuses. ask/steer/promote write the receipt in the effect's own transaction; pause/resume/cancel/enqueue/new_task use a
durable PREPARED outbox record whose replay reconciles against the exact control/job identity before acting again.
"""
from __future__ import annotations

import json
import uuid

from . import operator_runtime as O
from . import side_tasks as ST
from .storage import Store

KINDS = ("status", "ask", "steer", "enqueue", "new_task", "pause", "resume", "cancel", "promote")
NEEDS_REVISION = {"steer", "pause", "resume", "cancel", "promote"}
ENVELOPE = {"kind", "task_id", "expected_revision", "intent_id"}
ADDRESSABLE = {"ask", "steer", "pause", "resume", "cancel"}
PAYLOAD = {"status": set(), "ask": {"text", "context", "evidence", "mode"}, "steer": {"text", "evidence"}, "enqueue": {"contract", "text"},
           "new_task": {"contract"}, "pause": {"reason"}, "resume": {"pause_intent_id", "reason"}, "cancel": {"reason"},
           "promote": {"destination_task_id", "evidence", "mode", "reason", "reconcile"}}
INTERCEPTION = ("native T3 /side forks and starts generation with the composer model before any HIVE hook; this facade "
                "does not intercept /side (A01 native gap stays open)")
_N, _E, _U = "native", "emulated", "unsupported"
LABELS = {
    "work_order": {"status": (_N, "canonical projection, zero inference"), "ask": (_N, "side child; answered by the registered supervisor at a boundary"),
                   "steer": (_N, "immutable amendment against the expected revision; fences the current execution, an old-revision Body result stays evidence"),
                   "pause": (_N, "held pause acknowledged at a committed step boundary; a running Body finishes its operation first; survives restart"),
                   "resume": (_N, "releases only the named held pause"),
                   "cancel": (_N, "acknowledged at a committed boundary plus a Body cancel request; exit and resource release are observed separately"),
                   "promote": (_N, "attach_evidence (no revision change) or steer, one transaction"), "enqueue": (_N, "canonical queue"), "new_task": (_N, "canonical queue")},
    "source": {"status": (_N, "canonical projection, zero inference"), "ask": (_N, "side child; answered by the registered supervisor at a boundary"),
               "steer": (_N, "immutable amendment; the next packet carries it; re-fenced at the next step boundary"),
               "pause": (_N, "held pause acknowledged before the next step"), "resume": (_N, "releases only the named held pause"),
               "cancel": (_U, "source jobs have no cancel; use pause, or rollback after delivery"),
               "promote": (_N, "attach_evidence or steer, one transaction"), "enqueue": (_N, "canonical queue"), "new_task": (_N, "canonical queue")},
    "side_question": {"status": (_N, "child projection, zero inference"), "ask": (_U, "ask the parent task instead"), "steer": (_U, "side children are read-only"),
                      "pause": (_U, "side children have no pause"), "resume": (_U, "side children have no pause"),
                      "cancel": (_E, ST.CANCEL_LABEL), "promote": (_N, "promote this child's answer into its parent"),
                      "enqueue": (_U, "not applicable"), "new_task": (_U, "not applicable")},
}


def _with(root, fn):
    s = root if isinstance(root, Store) else Store(root)
    try:
        return fn(s)
    finally:
        if s is not root:
            s.close()


def _kind(rec): return rec.get("kind", "work_order")


def _record(s, task_id):
    rec = s.get(ST.JOB + task_id) if ST.is_side(task_id) else s.get(ST.parent_key(task_id))
    if rec is None:
        raise KeyError(task_id)
    return rec


current = ST.current


def _usage(u):
    """Projection usage in the surface's shape. Unknown stays unknown (None), never zero."""
    u = u or {}
    calls = u.get("model_calls", u.get("calls"))
    tin, tout = u.get("input_tokens", u.get("in")), u.get("output_tokens", u.get("out"))
    unknown = u.get("unknown") or []
    known = all(isinstance(x, (int, float)) for x in (calls, tin, tout))
    return {"coverage": "complete" if known and not unknown and not u.get("external_accounting") else "partial" if known else "unknown",
            "calls": calls, "in": tin, "out": tout, "cache_read": u.get("cached_tokens"), "unknown_calls": len(unknown) if unknown else 0,
            "active_s": u.get("active_s"), "raw": u}


def _labels(kind): return {k: {"support": v[0], "note": v[1]} for k, v in LABELS[kind].items()}


def _public_native(value):
    if isinstance(value, list): return [_public_native(x) for x in value]
    if not isinstance(value, dict): return value
    return {( "start_token" if k == "token" and "pid" in value else k): _public_native(v) for k, v in value.items()}


def _children(s, task_id):
    return [{"task_id": i, "state": r["state"], "intent_id": r.get("intent_id")} for i in s.get(ST.INDEX, [])
            if ST.is_side(i) and (r := s.get(ST.JOB + i)) and r["parent"]["task_id"] == task_id]


def _project(s, task_id):
    rec = _record(s, task_id)
    kind = _kind(rec)
    base = {"schema": "hive-task-projection-v1", "task_id": task_id, "kind": kind, "state": rec.get("state"), "desired_state": rec.get("desired_state"),
            "revision": rec.get("requirement_revision", 1), "requirement_revision": rec.get("requirement_revision", 1), "event_cursor": rec.get("event_cursor"),
            "blocker": rec.get("blocker"), "current": current(rec), "controls": _labels(kind), "usage": _usage(rec.get("usage")),
            "control_history": rec.get("controls") or [], "surface_bindings": s.get(ST.SURFACE + task_id, []), "interception": INTERCEPTION, "model_calls": 0}
    if kind == ST.KIND:
        out = ST.view(s, task_id)
        out.update(base)   # labels replace the child's control history key (kept as control_history)
        return out
    base.update(goal=rec.get("goal") or rec.get("objective"), held_pause=rec.get("held_pause"), outcome=rec.get("outcome"),
                amendments=[{k: a.get(k) for k in ("revision", "by", "at", "intent_id", "note_ref", "source")} for a in rec.get("amendments") or []],
                attached_evidence=rec.get("attached_evidence") or [], side_children=_children(s, task_id),
                selectable_evidence=[{"ref": r, "sha256": r[10:74]} for r in ST.owned_refs(rec)][:200] +
                                    [{"ref": n, "sha256": v[2]} for n, v in ST.manifest_items(rec).items()][:300])
    if kind == "source":
        steps = rec.get("steps") or {}
        base.update(steps=[{"name": n, "state": st.get("state"), "operation_id": st.get("operation_id"), "tries": st.get("tries"),
                            "invocations": [i.get("invocation_id") for i in st.get("invocations") or []]} for n, st in steps.items()],
                    outputs=rec.get("artifact_refs") or {},
                    checks=[{"name": n, "passed": (st.get("receipt") or {}).get("passed")} for n, st in steps.items() if n.startswith("check#") and st.get("state") == "DONE"],
                    native=[{"step": n, "native": (st.get("receipt") or {}).get("native"), "provider": (st.get("receipt") or {}).get("provider")}
                            for n, st in steps.items() if (st.get("receipt") or {}).get("native")])
    else:
        steps = rec.get("steps") or []
        base.update(step_cursor=rec.get("cursor"),
                    attempts=[{"step": i + 1, "capability": st.get("capability"), "operation_id": st.get("operation_id"), "attempt": n + 1,
                               **{k: a.get(k) for k in ("action", "state", "invocation_id", "outbox_state", "artifact", "observation_ref", "requirement_revision")}}
                              for i, st in enumerate(steps) for n, a in enumerate(st.get("attempts") or [])],
                    outputs=[{"step": i + 1, "artifact": st.get("accepted"), "output_manifest": st.get("output_manifest")} for i, st in enumerate(steps) if st.get("accepted")],
                    checks=[{"step": i + 1, "attempt": n + 1, "ok": (a.get("observation") or {}).get("ok"), "discrepancy": str((a.get("observation") or {}).get("discrepancy") or "")[:300],
                             "observation_ref": a.get("observation_ref")} for i, st in enumerate(steps) for n, a in enumerate(st.get("attempts") or []) if a.get("observation")],
                    native=[{"step": i + 1, "attempt": n + 1, "body_handle": {k: (a.get("body_handle") or {}).get(k) for k in ("invocation_id", "state", "outcome", "runner", "native", "exit")}}
                            for i, st in enumerate(steps) for n, a in enumerate(st.get("attempts") or []) if a.get("body_handle")])
    if "native" in base:
        base["native"] = _public_native(base["native"])
    return base


def projection(root, task_id):
    """Canonical task state/revision/event cursor, current attempt/operation/native handles, output/check refs, selectable
    evidence and truthful control labels. Reads only; no evaluator or contract inputs are opened."""
    return _with(root, lambda s: _project(s, task_id))


def pending(root):
    """Side children eligible, waiting or held, with canonical ids (read only)."""
    return ST.pending(root)


def bind_surface(root, task_id, proof):
    """Record a host-provided T3 thread/run/project/workspace observation as provenance only. Grants no authority."""
    if not isinstance(proof, dict) or not proof or len(json.dumps(proof)) > 16384:
        raise ValueError("proof must be a non-empty JSON object of at most 16 KiB")

    def go(s):
        with O._txn(s):
            _record(s, task_id)
            ref = s.put_artifact(proof)
            rows = s.get(ST.SURFACE + task_id, [])
            hit = next((r for r in rows if r["proof_ref"] == ref), None)
            if hit:
                return dict(hit, duplicate=True)
            entry = {"task_id": task_id, "proof_ref": ref, "proof_sha256": ref[10:74], "keys": sorted(map(str, proof))[:50], "recorded_at": O._now(),
                     "authority": "provenance only: grants no execution or control authority"}
            s.set(ST.SURFACE + task_id, rows + [entry])
            s.record_evidence(task_id, "task.surface_bound", entry)
            return entry
    return _with(root, go)


# ---------------------------------------------------------------- intents
def validate(req):
    """Typed, scoped request check at the facade itself. Returns (kind, address)."""
    if not isinstance(req, dict) or req.get("kind") not in KINDS:
        raise ValueError("unknown or unscoped intent kind; allowed: " + ", ".join(KINDS))
    kind = req["kind"]
    allowed = ENVELOPE | PAYLOAD[kind] | (set(ST.ADDRESS) if kind in ADDRESSABLE else set())
    extra = sorted(set(req) - allowed)
    if extra:
        raise ValueError(f"fields not in scope for {kind}: {', '.join(map(str, extra))}")
    rev = req.get("expected_revision")
    if kind in NEEDS_REVISION and rev is None:
        raise ValueError(f"{kind} requires an integer expected_revision")
    if rev is not None and (type(rev) is not int or rev < 1):   # 0 would be falsy-coerced to the current revision downstream
        raise ValueError("expected_revision must be a positive integer (>= 1)")
    if kind not in ("enqueue", "new_task") and not isinstance(req.get("task_id"), str):
        raise ValueError(f"{kind} requires task_id")
    if kind != "status" and req.get("intent_id") is not None and not isinstance(req["intent_id"], str):
        raise ValueError("intent_id must be a string")
    for k in ("turn", "attempt"):
        if req.get(k) is not None and type(req[k]) is not int:
            raise ValueError(f"{k} must be an integer attempt number")
    return kind, {k: req[k] for k in ST.ADDRESS if req.get(k) is not None}


def _found_control(s, req, iid):
    """Replay reconciliation: the control this intent already committed (exact identity), else None."""
    rec = _record(s, req["task_id"])
    hit = next((c for c in rec.get("controls") or [] if c.get("intent_id") == iid), None)
    if hit is None:
        return None
    return {"intent_id": iid, "control": hit, "job": {k: rec.get(k) for k in ("job_id", "state", "desired_state", "held_pause", "requirement_revision")}, "replayed": True}


def _control(s, req, iid, address):
    from . import source_workflow as SW, work_orders as WO
    kind, tid = req["kind"], req["task_id"]
    if ST.is_side(tid):   # cancel only (others refused by label); revision + address checked inside the child's commit
        v = ST.cancel(s, tid, intent_id=iid, reason=req.get("reason"), expected_revision=req["expected_revision"], address=address)
        return {"intent_id": iid, "job": {k: v.get(k) for k in ("job_id", "state", "desired_state")}, "cancel": v.get("cancel")}
    rec = _record(s, tid)
    cur = ST.check_address(rec, address)
    # The underlying control re-checks revision and invocation in its own commit; attempt/turn/operation map 1:1 to that invocation.
    inv = cur["invocation_id"] if address else None
    common = dict(reason=req.get("reason"), requirement_revision=req["expected_revision"], invocation_id=inv, control_id=iid)
    if _kind(rec) == "source":
        return SW.control(s, tid, kind, intent_id=req.get("pause_intent_id") if kind == "resume" else None, **common)
    return WO.control(s, tid, kind, intent_id=req.get("pause_intent_id") if kind == "resume" else iid, **common)


def _submit(s, req, iid):
    from . import source_workflow as SW, work_orders as WO
    existing = s.get("task/submission/" + iid)
    if existing:
        return {"task_id": existing, "replayed": True}
    c, tid = req.get("contract"), req.get("task_id")
    if not isinstance(c, dict):
        raise ValueError(f"{req['kind']} needs a contract (work order or source contract); text alone is not a scoped task")
    if tid:
        rec = _record(s, tid)
        if req.get("expected_revision") is not None and req["expected_revision"] != rec.get("requirement_revision", 1):
            raise ST.Stale(f"task is at revision {rec.get('requirement_revision', 1)}, the request expected {req['expected_revision']}")
    if c.get("schema") == SW.SCHEMA or "objective" in c:
        new = SW.submit(s, c, intent_id=iid)["job_id"]
    else:
        binding = {"follows": tid, "follows_revision": req.get("expected_revision"), "intent_id": iid, "note": req.get("text")} if tid else None
        new = WO.submit(s, c, binding=binding, intent_id=iid)["job_id"]
    if tid:
        s.record_evidence(tid, "task.follow_up_enqueued", {"intent_id": iid, "follow_up": new, "note": req.get("text")})
    return {"task_id": new}


def _once(s, iid, payload, effect, reconcile):
    """Durable outbox: claim intent_id atomically (PREPARED), act, then mark DONE with the exact result identity.
    A replay of a PREPARED intent first reconciles against canonical state and only acts if nothing was committed."""
    key, digest = ST.INTENT + iid, ST._sha(payload)
    mine = {"payload_sha256": digest, "kind": payload["kind"], "state": "PREPARED", "at": O._now(), "claim": uuid.uuid4().hex, "replays": 0}
    with O._txn(s):
        cur = s.get(key)
        if cur is not None:
            if cur["payload_sha256"] != digest:
                raise ValueError(f"intent_id {iid} was already used with a different payload; nothing was changed")
            if cur.get("state", "DONE") == "DONE":
                return dict(cur["result"], duplicate=True)
            s.set(key, dict(cur, replays=cur.get("replays", 0) + 1))   # contended: the original claimant must never erase this claim
        else:
            s.set(key, mine)

    def finish(result):
        """DONE only against the exact payload; an already-DONE record (another caller won) is returned, never overwritten."""
        with O._txn(s):
            now = s.get(key)
            if now is not None:
                if now["payload_sha256"] != digest:
                    raise ValueError(f"intent_id {iid} was already used with a different payload; nothing was changed")
                if now.get("state", "DONE") == "DONE":
                    return dict(now["result"], duplicate=True)
            s.set(key, {"payload_sha256": digest, "kind": payload["kind"], "state": "DONE", "result": result, "at": O._now()})
        return result

    try:
        result = (reconcile() if cur is not None else None) or effect()
    except Exception:
        try:   # a concurrent caller may have committed the effect: canonical state decides, not this exception
            found = reconcile()
        except Exception:
            # A failed read cannot prove the effect is absent. Preserve the claim.
            raise
        if found:
            return finish(found)
        if cur is None:
            with O._txn(s):   # claimant only, nothing committed, nobody else replayed it: free the id for a retry
                if s.get(key) == mine:
                    s.set(key, None)
        raise
    return finish(result)


def intent(root, request):
    """Apply one typed intent. Returns {intent, result, projection}. Unknown kinds/fields and stale revisions/turns
    refuse with nothing changed (stale refusals are kept as evidence). Never calls a model."""
    kind, address = validate(request)
    req = request
    iid = req.get("intent_id") or f"{kind}-{uuid.uuid4().hex[:16]}"
    payload = {k: v for k, v in req.items() if k != "intent_id"}

    def go(s):
        tid = req.get("task_id")
        if kind == "status":
            return {"intent": {"kind": kind, "task_id": tid, "model_calls": 0}, "result": None, "projection": _project(s, tid)}
        label = LABELS[_kind(_record(s, tid))].get(kind) if tid else LABELS["work_order"][kind]
        if label[0] == _U:
            raise ST.Unsupported(f"{kind} is unsupported here: {label[1]}")
        if kind in ("pause", "resume", "cancel"):
            result = _once(s, iid, payload, lambda: _control(s, req, iid, address), lambda: _found_control(s, req, iid))
        elif kind in ("enqueue", "new_task"):
            result = _once(s, iid, payload, lambda: _submit(s, req, iid),
                           lambda: {"task_id": t, "replayed": True} if (t := s.get("task/submission/" + iid)) else None)
        elif kind == "ask":
            r = ST.ask(s, tid, req.get("text"), context=req.get("context") or "", evidence=req.get("evidence"), mode=req.get("mode"),
                       intent_id=iid, expected_revision=req.get("expected_revision"), address=address)
            result = {"side_id": r["job_id"], "state": r["state"], "route": r.get("route"), "result": r.get("result")}
        elif kind == "steer":
            result = ST.steer(s, tid, req.get("text"), expected_revision=req["expected_revision"], intent_id=iid, evidence=req.get("evidence"), address=address)
        else:   # promote: task_id names the side child, destination_task_id its parent
            ev = req.get("evidence")
            if not (isinstance(ev, list) and len(ev) == 1 and isinstance(ev[0], dict)):
                raise ValueError("promote needs evidence = [one {ref, sha256}] naming the side child's answer")
            result = ST.promote(s, side_id=tid, task_id=req.get("destination_task_id"), expected_revision=req["expected_revision"], result=ev[0],
                                intent_id=iid, mode=req.get("mode") or "attach_evidence", note=req.get("reason"), reconcile=req.get("reconcile"))
        shown = req.get("destination_task_id") if kind == "promote" else tid or result.get("task_id")
        return {"intent": {"kind": kind, "intent_id": iid, "task_id": tid, "expected_revision": req.get("expected_revision"),
                           "label": {"support": label[0], "note": label[1]}, "model_calls": 0},
                "result": result, "projection": _project(s, shown)}
    try:
        return _with(root, go)
    except ST.Stale as e:
        tid = req.get("task_id")
        if tid and kind in ("pause", "resume", "cancel", "enqueue"):   # ask/steer/promote record their own stale evidence
            try:
                _with(root, lambda s: s.record_evidence(tid, "task.intent_stale", {"kind": kind, "intent_id": iid, "request": payload, "reason": str(e)[:300]}))
            except Exception:
                pass
        raise


# ---------------------------------------------------------------- P05 context, provenance and project references (facade over task_context)
# Metadata and canonical-record operations only: nothing here runs a task, a tool or a model.
from . import task_context as _CTX

context_view = _CTX.show                       # (root, task_id) -> context record, live basis, portable dict + text
context_events = _CTX.events                   # (root, task_id, after=0) -> events after a cursor, each exactly once, with digest-bound refs
context_payload = _CTX.resolve_event_ref       # (root, task_id, seq, ref=None) -> verified content of a ref that event names
configure_context = _CTX.configure             # expected_context_revision + intent_id checked
select_route = _CTX.select_route               # revision-bound authorized route amendment
prepare_compaction = _CTX.prepare_compaction
install_compaction = _CTX.install_compaction
merge_branch = _CTX.merge_branch
provenance = _CTX.provenance                   # (root, task_id, artifact_ref=None)
projects = _CTX.projects                       # project views over canonical task bindings
project_reference = _CTX.set_project_reference  # (root, project_id, detached=, label=, by=): hides/labels, never deletes or cancels
