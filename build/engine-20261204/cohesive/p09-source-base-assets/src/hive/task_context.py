"""P05 canonical portable task context over the EXISTING task record (source job or work order) and its typed events.

No table, queue, daemon or supervisor is added: context metadata lives under `record["context"]`, every change is a typed
event through `Store.commit_in_txn`, intents deduplicate through the existing `task/intent/` receipts, and evidence-only
facts use `Store.record_evidence`. Nothing here runs a model, a tool or a task.

  context revision     distinct from the requirement revision; bumped by configure / route selection (operator authority).
  capture()            live read: instructions via context_sources.resolve_instructions, current evidence via
                       context_sources.retrieve_current. The pinned edit/check baseline stays pinned; current worktree
                       evidence is separately identified and never silently replaces it.
  portable()           the versioned dictionary (task_packet.PORTABLE_SCHEMA) + its deterministic text. No token cap here.
  live_problems()      re-capture NOW and compare with a recorded basis (callback / adoption / rebuild freshness).
  prepare/install      immutable-prefix compaction bound to task/branch/through-seq/prefix digest/source identities/
                       instruction fingerprint/destination revisions; installing re-validates all of them.
  merge_branch()       revision- and digest-checked merge of a branch result; exact replay returns the receipt.
  provenance()         actually dispatched instructions/evidence/route + exact producing inputs of an artifact.
  projects             reference metadata over canonical task bindings; detaching hides, never deletes or cancels.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path

from . import operator_runtime as O
from . import side_tasks as ST
from . import task_packet as TP
from .storage import Store

SCHEMA = "hive-task-context-v1"
CANDIDATE = "hive-compaction-candidate-v1"
MERGE_KINDS = ("working", "episode", "claim", "skill", "evidence", "partial")
PROJECT_REF = "task/project-ref/"
BAD_INSTRUCTION = {"unknown", "refused", "unreadable", "error"}


class Stale(ST.Stale):
    """A stale revision, basis or candidate: nothing changed (the attempt is kept as evidence where it carries a payload)."""


def _canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
def _sha(x): return hashlib.sha256(x if isinstance(x, bytes) else (x if isinstance(x, str) else _canon(x)).encode("utf-8")).hexdigest()
def _now(): return time.time()


def _with(root, fn):
    s = root if hasattr(root, "db") else Store(root)
    try: return fn(s)
    finally:
        if s is not root: s.close()


def _cs():
    from . import context_sources   # separately owned pure-read module (agreed P05 signatures)
    return context_sources


def _norm(p): return os.path.normcase(os.path.abspath(str(p)))
def project_id(root): return "proj-" + _sha(_norm(root))[:16]
def revision(rec): return ((rec or {}).get("context") or {}).get("revision", 0)
def configured(rec): return bool((rec or {}).get("context"))
def _branch(rec): return (rec or {}).get("branch") or "main"


def _record(s, task_id):
    rec = s.get(ST.parent_key(task_id))
    if rec is None: raise KeyError(task_id)
    return rec


def _contract(s, rec):
    ref = rec.get("contract_ref") or rec.get("definition_ref")
    try: return s.read_artifact(ref) if ref else {}
    except (ValueError, OSError): return {}


# ---------------------------------------------------------------- events
def event_head(s, task_id): return s.event_head(task_id)


def prefix_digest(s, task_id, through_seq):
    """Digest of the immutable event prefix (all events, evidence-only included, paginated) through `through_seq`."""
    h = hashlib.sha256()
    n = 0
    for ev in s.iter_events(task_id, 0, through_seq):
        h.update(_canon([ev["seq"], ev["event_type"], ev["envelope"]]).encode("utf-8")); n += 1
    return h.hexdigest(), n


def _event_id(ev): return (ev.get("envelope") or {}).get("event_id") if isinstance(ev.get("envelope"), dict) else None


EVENT_REFS = ("evidence_ref", "before_ref", "after_ref")   # content-addressed (digest-bound) payload/state refs of a canonical envelope


def suffix(s, task_id, after_seq):
    """Events after a summary boundary, each canonical event exactly once (by event id, else seq), with the envelope's
    digest-bound payload/state refs; `resolve_event_ref` returns their content."""
    seen, out = set(), []
    for ev in s.iter_events(task_id, after_seq):
        k = _event_id(ev) or f"seq:{ev['seq']}"
        if k in seen: continue
        seen.add(k)
        env = ev.get("envelope") if isinstance(ev.get("envelope"), dict) else {}
        out.append({"seq": ev["seq"], "event_type": ev["event_type"], "event_id": _event_id(ev), "evidence_only": bool(env.get("evidence_only")),
                    "refs": {r: env[r] for r in EVENT_REFS if isinstance(env.get(r), str)}})
    return out


def resolve_event_ref(root, task_id, seq, ref=None):
    """Read-only: the content of a payload/state ref named by THIS task's canonical event `seq` (default: its evidence_ref,
    else after_ref). The artifact digest is verified on read; a ref the event does not name is refused."""
    def go(s):
        ev = next(iter(s.iter_events(task_id, int(seq) - 1, int(seq))), None)
        if ev is None or ev["seq"] != int(seq): raise KeyError(f"task {task_id} has no event {seq}")
        env = ev.get("envelope") if isinstance(ev.get("envelope"), dict) else {}
        named = {env[r]: r for r in EVENT_REFS if isinstance(env.get(r), str)}
        pick = ref or env.get("evidence_ref") or env.get("after_ref")
        if pick not in named: raise ValueError(f"event {seq} of {task_id} names no ref {pick!r} (it names {sorted(named)})")
        return {"task_id": task_id, "seq": ev["seq"], "event_type": ev["event_type"], "event_id": env.get("event_id"), "role": named[pick], "ref": pick,
                "sha256": pick[10:74], "evidence_only": bool(env.get("evidence_only")), "payload": s.read_artifact(pick)}
    return _with(root, go)


# ---------------------------------------------------------------- intents (existing task/intent receipts)
def _once(s, intent_id, payload, fn):
    """Inside a transaction: identical replay -> stored receipt (duplicate); changed payload -> ValueError; else run fn."""
    if not isinstance(intent_id, str) or not intent_id.strip(): raise ValueError("intent_id required")
    dup = ST._dedup(s, intent_id, payload)
    if dup: return dict(dup["result"], duplicate=True)
    out = fn()
    ST._remember_intent(s, intent_id, payload, out)
    return out


def _refusal(root, task_id, event_type, payload, exc):
    _with(root, lambda s: s.record_evidence(task_id, event_type, dict(payload, reason=str(exc)[:400], at=_now())))


# ---------------------------------------------------------------- configure / route
def _paths(xs, what):
    out = []
    for x in xs or ():
        if not isinstance(x, str) or not x.strip() or os.path.isabs(x) or ".." in Path(x.replace("\\", "/")).parts: raise ValueError(f"{what} must be relative in-tree paths: {x!r}")
        out.append(x.replace("\\", "/"))
    return out


def configure(root, task_id, *, expected_context_revision, intent_id, project_root, worktree_root=None, touched_paths=(), user_refs=(),
              project_refs=(), skill_refs=(), evidence_refs=(), query="", indexed_candidates=(), allowed_paths=(), authorized_routes=None, by="operator"):
    """Bind the task's current project/worktree root, touched paths, explicit references and authorized route options.
    Checked against the expected context revision; bumps it by one. References are passed to context_sources unchanged
    (path strings or structured {path, content, scope} / {path, sha256} hints, JSON-serializable)."""
    if type(expected_context_revision) is not int: raise ValueError("expected_context_revision (int) required")
    pr = Path(project_root)
    wr = Path(worktree_root) if worktree_root else pr
    if not pr.is_dir() or not wr.is_dir(): raise ValueError("project_root and worktree_root must be existing directories")
    routes = normalize_routes(authorized_routes) if authorized_routes is not None else None
    cfg = {"project_root": str(pr.resolve()), "worktree_root": str(wr.resolve()), "touched_paths": _paths(touched_paths, "touched_paths"),
           "user_refs": list(user_refs), "project_refs": list(project_refs), "skill_refs": list(skill_refs), "evidence_refs": list(evidence_refs),
           "query": str(query or ""), "indexed_candidates": list(indexed_candidates), "allowed_paths": _paths(allowed_paths, "allowed_paths")}
    _canon(cfg)   # JSON-serializable or refuse
    payload = {"kind": "context.configure", "task_id": task_id, "expected": expected_context_revision, "config": cfg, "routes": routes, "by": by}

    def go(s):
        with O._txn(s):
            def effect():
                rec = _record(s, task_id)
                if revision(rec) != expected_context_revision: raise Stale(f"task context is at c{revision(rec)}, the configuration expected c{expected_context_revision}")
                if ST._terminal(rec): raise ValueError(f"task is {rec.get('state')}; its context cannot change")
                cref = s.put_artifact({"kind": "task_context_config", "task_id": task_id, "config": cfg})

                def f(r):
                    old = r.get("context") or {}
                    n = old.get("revision", 0) + 1
                    keep = old.get("authorized_routes") if routes is None else routes
                    sel = old.get("selected_route") if old.get("selected_route") in _names(keep) else None
                    r["context"] = {"schema": SCHEMA, "revision": n, "config": cfg, "config_ref": cref,
                                    "project": {"project_id": project_id(cfg["project_root"]), "project_root": cfg["project_root"], "worktree_root": cfg["worktree_root"]},
                                    "authorized_routes": keep, "selected_route": sel,
                                    "amendments": old.get("amendments", []) + [{"context_revision": n, "kind": "configure", "detail": cref, "by": by, "at": _now(),
                                                                                "intent_id": intent_id, "requirement_revision": r.get("requirement_revision", 1)}],
                                    "compaction": old.get("compaction"), "merges": old.get("merges", [])}
                out = s.commit_in_txn(ST.parent_key(task_id), fence=None, event_id="context.configure:" + intent_id, event_type="context.configured", mutate=f, evidence_ref=cref)["record"]
                return {"task_id": task_id, "context_revision": out["context"]["revision"], "requirement_revision": out.get("requirement_revision", 1),
                        "event_cursor": out["event_cursor"], "config_ref": cref, "project_id": out["context"]["project"]["project_id"], "intent_id": intent_id}
            return _once(s, intent_id, payload, effect)
    try: return _with(root, go)
    except (Stale, ValueError) as e:
        if not str(e).startswith("intent_id"): _refusal(root, task_id, "context.configure_refused", {"intent_id": intent_id, "payload_sha256": _sha(payload)}, e)
        raise


def select_route(root, task_id, route, *, expected_context_revision, intent_id, by="operator"):
    """Revision-bound route amendment: choose an ALREADY-AUTHORIZED harness route for later dispatches. The immutable source
    contract is not touched; the bridge validates the effective selection. Bumps the context revision."""
    payload = {"kind": "context.route", "task_id": task_id, "route": route, "expected": expected_context_revision, "by": by}

    def go(s):
        with O._txn(s):
            def effect():
                rec = _record(s, task_id)
                ctx = rec.get("context") or {}
                if revision(rec) != expected_context_revision: raise Stale(f"task context is at c{revision(rec)}, the route amendment expected c{expected_context_revision}")
                if route not in _names(ctx.get("authorized_routes")): raise ValueError(f"route {route!r} is not among the task's authorized routes {ctx.get('authorized_routes')}")
                if ST._terminal(rec): raise ValueError(f"task is {rec.get('state')}; its route cannot change")

                def f(r):
                    c = r["context"]; c["revision"] += 1
                    c["amendments"].append({"context_revision": c["revision"], "kind": "route", "detail": f"{c.get('selected_route')} -> {route}", "route": route,
                                            "by": by, "at": _now(), "intent_id": intent_id, "requirement_revision": r.get("requirement_revision", 1)})
                    c["selected_route"] = route
                out = s.commit_in_txn(ST.parent_key(task_id), fence=None, event_id="context.route:" + intent_id, event_type="context.route_selected", mutate=f)["record"]
                return {"task_id": task_id, "route": route, "context_revision": out["context"]["revision"], "event_cursor": out["event_cursor"], "intent_id": intent_id}
            return _once(s, intent_id, payload, effect)
    try: return _with(root, go)
    except (Stale, ValueError) as e:
        if not str(e).startswith("intent_id"): _refusal(root, task_id, "context.route_refused", {"intent_id": intent_id, "route": route}, e)
        raise


def normalize_routes(routes):
    """Authorized route options: a route name or {route, model?}. The model is bound HERE (operator authority), never defaulted
    later to the local pin: opencode-local is pinned to the local model; a T3 route without an explicit model is recorded as
    '<provider>/host-selected' and the delegate receipt's actual model is recorded separately."""
    from . import harness_adapter as HA
    out = []
    for r in routes or ():
        d = {"route": r} if isinstance(r, str) else dict(r) if isinstance(r, dict) else None
        if not d or d.get("route") not in HA.ROUTES or set(d) - {"route", "model"}: raise ValueError(f"authorized route must be a name or {{route, model}} with route in {sorted(HA.ROUTES)}: {r!r}")
        if d["route"] == "opencode-local":
            if d.get("model", HA.MODEL) != HA.MODEL: raise ValueError(f"the local route is pinned to {HA.MODEL}")
            d["model"] = HA.MODEL
        elif not (isinstance(d.get("model"), str) and d["model"].strip()):
            d["model"] = f"{HA.T3_PROVIDER[d['route']]}/host-selected"
        out.append(d)
    if len({d["route"] for d in out}) != len(out): raise ValueError("authorized routes must be unique")
    return out


def _names(routes): return [r["route"] if isinstance(r, dict) else r for r in routes or []]


def effective_harness(rec, contract):
    """The contract's harness with the context-selected route (if any), its model bound by the authorized option. None = direct local path."""
    h = (contract or {}).get("harness")
    ctx = (rec or {}).get("context") or {}
    sel = ctx.get("selected_route")
    if not sel: return h
    opt = next((r for r in normalize_routes(ctx.get("authorized_routes")) if r["route"] == sel), None)
    if opt is None: raise ValueError(f"selected route {sel!r} is not authorized")
    if h and h.get("route") == sel:
        if h.get("model") not in (None, opt["model"]): raise ValueError(f"contract model {h['model']!r} conflicts with the authorized {sel} model {opt['model']!r}")
        return h if h.get("model") else dict(h, model=opt["model"])
    keep = {k: v for k, v in (h or {}).items() if k in ("context_length", "max_out", "call_timeout_s", "timeout_s", "read_files")}
    return dict(keep, route=sel, model=opt["model"], selected_by_context_revision=revision(rec))


# ---------------------------------------------------------------- capture (live, read-only) and basis
def capture(s, rec):
    """Live instructions + current evidence for a configured task. Never mutates. -> dict with basis and problems."""
    ctx = (rec or {}).get("context")
    if not ctx: return None
    cfg, CS, problems = ctx["config"], _cs(), []
    try:
        ins = CS.resolve_instructions(cfg["project_root"], cfg["worktree_root"], tuple(cfg["touched_paths"]), user_refs=tuple(cfg["user_refs"]),
                                      project_refs=tuple(cfg["project_refs"]), skill_refs=tuple(cfg["skill_refs"]))
    except Exception as e:   # an unreadable required instruction is unknown/refused, never silently absent
        ins, _ = {"entries": [], "effective_fingerprint": None}, problems.append(f"instructions unresolved: {type(e).__name__}: {str(e)[:200]}")
    for e in ins.get("entries") or []:
        if str(e.get("status") or "").lower() in BAD_INSTRUCTION: problems.append(f"instruction {e.get('origin') or e.get('ref')} is {e.get('status')}")
    for k in ("refused", "errors", "unknown"):
        for x in (ins.get(k) or []) if isinstance(ins.get(k), list) else ([ins[k]] if ins.get(k) else []): problems.append(f"instruction {k}: {x}")
    if not ins.get("effective_fingerprint"): problems.append("no effective instruction fingerprint")
    try:
        ev = CS.retrieve_current(cfg["worktree_root"], exact_refs=tuple(cfg["evidence_refs"]), query=cfg["query"],
                                 indexed_candidates=tuple(cfg["indexed_candidates"]), allowed_paths=tuple(cfg["allowed_paths"]))
    except Exception as e:
        ev, _ = {"evidence": []}, problems.append(f"evidence retrieval failed: {type(e).__name__}: {str(e)[:200]}")
    entries = list(ev.get("evidence") or ev.get("entries") or [])
    if ev.get("status") == "refused": problems.append("evidence retrieval refused: " + "; ".join(f"{x.get('kind')} {x.get('path')}: {x.get('detail')}" for x in ev.get("errors") or [])[:400])
    # Exact references are REQUIRED source: missing/unreadable/refused fails closed. An optional index hint may stay
    # missing (stale) when current lexical retrieval supplies valid evidence; it is then reported, never dispatched as current.
    for e in entries:
        if e.get("method") == "exact" and e.get("status") in ("missing", "error", "refused"):
            problems.append(f"required evidence {e.get('requested_ref')} is {e.get('status')}" + (f" ({e.get('detail')})" if e.get("detail") else ""))
    ev_fp = _sha([[e.get("requested_ref"), e.get("resolved_path"), e.get("sha256"), e.get("status")] for e in entries])
    basis = {"requirement_revision": rec.get("requirement_revision", 1), "context_revision": ctx["revision"], "project_id": ctx["project"]["project_id"],
             "worktree_root": cfg["worktree_root"], "instruction_fingerprint": ins.get("effective_fingerprint"), "evidence_fingerprint": ev_fp}
    return {"instructions": ins, "evidence": entries, "retrieval_stats": {k: v for k, v in ev.items() if k not in ("evidence", "entries")}, "basis": basis, "problems": problems}


def live_problems(s, rec, basis):
    """Why a recorded dispatch basis is no longer current, re-captured NOW (empty = current). Echoed hashes alone never pass."""
    if not basis: return []
    cap = capture(s, rec)
    if cap is None: return ["task context was removed"]
    out = list(cap["problems"])
    out += [f"{k} moved {basis.get(k)!r} -> {cap['basis'].get(k)!r}" for k in sorted(cap["basis"]) if basis.get(k) != cap["basis"].get(k)]
    return out


# ---------------------------------------------------------------- portable packet
def _note_text(s, a):
    try: return str(s.read_artifact(a["note_ref"]).get("note", ""))
    except (KeyError, ValueError, OSError) as e: return f"(amendment text unreadable: {e})"


def _partial(steps):
    out = []
    for n, st in steps.items():
        r = st.get("receipt") or {}
        if st.get("state") != "DONE": continue
        if n.startswith("check#"):
            d = r.get("diagnostic") or {}
            out.append({"step": n, "summary": "PASSED" if r.get("passed") else f"FAILED: {d.get('summary') or '-'}", "refs": [d.get("log")] if d.get("log") else []})
        elif n.startswith("apply#"):
            out.append({"step": n, "summary": "rejected: " + str((r.get("diagnostic") or {}).get("summary") or "-") if r.get("rejected") else "applied " + ", ".join(sorted((r.get("files") or {}) if isinstance(r.get("files"), dict) else r.get("files") or []))
                        + (f" (STALE before {st['stale']['before']}: not checked or delivered; the next attempt starts current)" if st.get("stale") else ""), "refs": []})
        elif n.startswith("propose#"):
            out.append({"step": n, "summary": f"{len(r.get('edits') or [])} edit(s) proposed via {r.get('provider') or r.get('response_model') or '-'}", "refs": [x for x in (r.get("reply_ref"),) if x]})
    return out


def _effects(s, rec):
    steps = rec.get("steps") if isinstance(rec.get("steps"), dict) else {}
    rows = [{"step": n, "state": st.get("state"), "operation_id": st.get("operation_id"), "invocations": [i.get("invocation_id") for i in st.get("invocations") or []]} for n, st in steps.items()]
    rows += [{"step": x["name"] + " (superseded)", "state": x["step"].get("state"), "operation_id": x["step"].get("operation_id"),
              "invocations": [i.get("invocation_id") for i in x["step"].get("invocations") or []]} for x in rec.get("superseded_steps") or []]
    unresolved = [f"{r['step']} {r['state']} {r['operation_id']}" for r in rows if r["state"] in ("STARTED", "FAILED_RETRYABLE", "NEEDS_RECONCILIATION")]
    try:
        from . import harness_bridge as HB
        for r in rows:
            for iid in (s.get(HB.OPS + r["operation_id"], []) if r["operation_id"] else []):
                st = (s.get(HB.INV + iid) or {}).get("state")
                if st in HB.UNRESOLVED and st != "RESULT_RECORDED": unresolved.append(f"harness invocation {iid} {st}")
    except ImportError: pass
    # Native harness sessions are provider-owned lineage, not a HIVE Body; their health is unobserved here.
    sessions = [{"step": n, "session_id": ((st.get("receipt") or {}).get("native") or {}).get("session_id"), "turn": ((st.get("receipt") or {}).get("native") or {}).get("turn"),
                 "provider": (st.get("receipt") or {}).get("provider"), "health": "unobserved"} for n, st in steps.items() if (st.get("receipt") or {}).get("native")]
    # Body handles only from canonical Body records (work-order attempts); observed state is copied, health is never inferred.
    wo = rec.get("steps") if isinstance(rec.get("steps"), list) else []
    body = [{"step": i + 1, "attempt": k + 1, **{x: (a.get("body_handle") or {}).get(x) for x in ("invocation_id", "state", "outcome", "runner")}, "health": "unobserved"}
            for i, st in enumerate(wo) for k, a in enumerate(st.get("attempts") or []) if a.get("body_handle")]
    return {"steps": rows, "unresolved": unresolved, "body_handles": body, "native_sessions": sessions}


def portable(s, rec, *, cap=None, next_action=None):
    """-> (portable dict, text). Requires a configured context."""
    if not configured(rec): raise ValueError("task context is not configured")
    cap = cap or capture(s, rec)
    ctx, c, jid = rec["context"], _contract(s, rec), rec.get("job_id")
    steps = rec.get("steps") if isinstance(rec.get("steps"), dict) else {}
    observed = [f"{n}: {(st.get('receipt') or {}).get('provider') or '-'}/{(st.get('receipt') or {}).get('response_model') or '-'}"
                for n, st in steps.items() if n.startswith("propose#") and st.get("state") == "DONE"]
    lineage = [f"{n}: session {((st.get('receipt') or {}).get('native') or {}).get('session_id')} turn {((st.get('receipt') or {}).get('native') or {}).get('turn')} "
               f"provider {(st.get('receipt') or {}).get('provider')}" for n, st in steps.items() if (st.get("receipt") or {}).get("native")]
    cp = ctx.get("compaction")
    comp = None
    if cp:
        comp = {"through_seq": cp["through_seq"], "summary_text": cp["summary_text"], "candidate_ref": cp["candidate_ref"], "suffix": suffix(s, jid, cp["through_seq"])}
    d = {"schema": TP.PORTABLE_SCHEMA, "task_id": jid, "branch": _branch(rec), "project": ctx["project"],
         "requirement_revision": rec.get("requirement_revision", 1), "context_revision": ctx["revision"], "objective": rec.get("objective") or c.get("objective") or rec.get("goal") or "",
         "scope": {"allowed_files": list(c.get("allowed_files") or []), "constraints": list(c.get("constraints") or []), "pinned_base": (c.get("repository") or {}).get("revision")},
         "acceptance": {"checks": [{"name": k.get("name"), "argv": k.get("argv")} for k in c.get("checks") or []], "behavior": [str(b) for b in (c.get("behavior") or [])]},
         "committed_cursor": rec.get("event_cursor"), "event_head": s.event_head(jid),
         "amendments": {"requirement": [{"revision": a["revision"], "by": a.get("by"), "note": _note_text(s, a), "note_ref": a["note_ref"]} for a in rec.get("amendments") or [] if a.get("note_ref")],
                        "context": [{k: a.get(k) for k in ("context_revision", "kind", "detail", "by", "intent_id")} for a in ctx.get("amendments") or []]},
         "instructions": {"effective_fingerprint": cap["instructions"].get("effective_fingerprint"), "problems": cap["problems"],
                          "applicability": cap["instructions"].get("applicability") or {},
                          "entries": [{k: e.get(k) for k in ("precedence", "kind", "origin", "scope", "applies_to", "sha256", "content", "ref", "aliases")} for e in cap["instructions"].get("entries") or []]},
         "evidence": [{k: e.get(k) for k in ("requested_ref", "resolved_path", "sha256", "bytes", "origin_id", "method", "revalidated", "status", "content", "ref")} for e in cap["evidence"]],
         "attached_evidence": [{k: e.get(k) for k in ("ref", "sha256", "path", "side_id")} for e in rec.get("attached_evidence") or []],
         "partial_results": _partial(steps), "effects": _effects(s, rec),
         "next_action": next_action or rec.get("next_action") or "continue the objective under the current requirement and instructions",
         "retrieval": [f"hive task context show {jid}", f"hive task context events {jid} --after <seq>", f"hive task context payload {jid} --seq <seq> [<ref>]",
                       f"hive task provenance {jid}", f"hive work inspect {jid}"],
         "route": {"requested": ((c.get("harness") or {}).get("route")), "selected": effective_route(rec, c), "observed": observed or None},
         "native_lineage": lineage, "cache": "native KV/prompt caches are provider-owned and unknown; continuation does not depend on them",
         "compaction": comp, "merges": [{k: m.get(k) for k in ("branch_id", "kind", "result_ref", "supersedes")} for m in ctx.get("merges") or []], "basis": cap["basis"]}
    return d, TP.render_portable_text(d)


def effective_route(rec, c):
    try: return (effective_harness(rec, c) or {}).get("route")
    except ValueError: return None


def show(root, task_id):
    """Read-only: the task's context record, live basis and portable text (no model, no mutation)."""
    def go(s):
        rec = _record(s, task_id)
        if not configured(rec): return {"task_id": task_id, "configured": False, "context_revision": 0}
        d, text = portable(s, rec)
        return {"task_id": task_id, "configured": True, "context": rec["context"], "portable": d, "text": text, "text_sha256": _sha(text)}
    return _with(root, go)


def events(root, task_id, after=0):
    return _with(root, lambda s: suffix(s, task_id, after))


# ---------------------------------------------------------------- compaction
def _deterministic_summary(s, jid, through):
    counts, last = {}, {}
    for ev in s.iter_events(jid, 0, through):
        counts[ev["event_type"]] = counts.get(ev["event_type"], 0) + 1; last[ev["event_type"]] = ev["seq"]
    return "".join(f"- {k}: {v} event(s), last seq {last[k]}\n" for k, v in sorted(counts.items()))


def prepare_compaction(root, task_id, *, summary_text=None, through_seq=None, by="coordinator"):
    """Immutable candidate (artifact; no record change). through_seq defaults to the ACTUAL event head (evidence-only included).
    summary_text is the lossy summary (default: deterministic event digest). Amendments/instructions are never inside it."""
    def go(s):
        rec = _record(s, task_id)
        if not configured(rec): raise ValueError("task context is not configured")
        jid, head = rec.get("job_id") or task_id, s.event_head(task_id)
        thr = head if through_seq is None else int(through_seq)
        if not 0 < thr <= head: raise ValueError(f"through_seq must be within 1..{head}")
        cap = capture(s, rec)
        if cap["problems"]: raise Stale("current instructions/evidence cannot be resolved: " + "; ".join(cap["problems"]))
        dig, n = prefix_digest(s, task_id, thr)
        cand = {"schema": CANDIDATE, "task_id": task_id, "branch": _branch(rec), "through_seq": thr, "prefix_digest": dig, "prefix_events": n,
                "summary_text": summary_text if isinstance(summary_text, str) and summary_text.strip() else _deterministic_summary(s, jid, thr),
                "source_identities": cap["basis"]["evidence_fingerprint"], "instruction_fingerprint": cap["basis"]["instruction_fingerprint"],
                "requirement_revision": rec.get("requirement_revision", 1), "context_revision": revision(rec), "by": by, "prepared_at": _now()}
        ref = s.put_artifact(cand)
        s.record_evidence(task_id, "context.compaction_prepared", {"candidate_ref": ref, "through_seq": thr, "prefix_digest": dig})
        return {"candidate_ref": ref, **{k: cand[k] for k in ("through_seq", "prefix_digest", "requirement_revision", "context_revision", "instruction_fingerprint", "source_identities")}}
    return _with(root, go)


def install_compaction(root, task_id, candidate_ref, *, intent_id, by="coordinator"):
    """Install at a request boundary after FRESH validation of task/branch, prefix digest, source identities, instruction
    fingerprint and destination requirement/context revisions. A stale candidate is refused (kept as evidence).
    Compatible suffix growth (later events) is retained, exactly once, after the summary. History is never pruned."""
    payload = {"kind": "context.compaction_install", "task_id": task_id, "candidate_ref": candidate_ref}

    def go(s):
        with O._txn(s):
            def effect():
                rec = _record(s, task_id)
                cand = s.read_artifact(candidate_ref)
                if cand.get("schema") != CANDIDATE: raise ValueError("not a compaction candidate")
                bad = []
                if cand["task_id"] != task_id or cand["branch"] != _branch(rec): bad.append("task/branch differ")
                if cand["requirement_revision"] != rec.get("requirement_revision", 1): bad.append(f"requirement revision moved r{cand['requirement_revision']} -> r{rec.get('requirement_revision', 1)}")
                if cand["context_revision"] != revision(rec): bad.append(f"context revision moved c{cand['context_revision']} -> c{revision(rec)}")
                if cand["through_seq"] > s.event_head(task_id) or prefix_digest(s, task_id, cand["through_seq"])[0] != cand["prefix_digest"]: bad.append("immutable prefix digest differs")
                cap = capture(s, rec)
                bad += cap["problems"]
                if cap["basis"]["instruction_fingerprint"] != cand["instruction_fingerprint"]: bad.append("effective instructions changed since the candidate")
                if cap["basis"]["evidence_fingerprint"] != cand["source_identities"]: bad.append("current source evidence changed since the candidate")
                cur = (rec.get("context") or {}).get("compaction")
                if cur and cur["through_seq"] > cand["through_seq"]: bad.append("a newer summary is already installed")
                bad += [f"a request is in flight ({x}): install at the next request boundary" for x in in_flight(s, rec)]
                if bad: raise Stale("stale compaction candidate: " + "; ".join(bad))

                def f(r):
                    r["context"]["compaction"] = {"candidate_ref": candidate_ref, "through_seq": cand["through_seq"], "prefix_digest": cand["prefix_digest"],
                                                  "summary_text": cand["summary_text"], "installed_at": _now(), "by": by,
                                                  "requirement_revision": cand["requirement_revision"], "context_revision": cand["context_revision"]}
                out = s.commit_in_txn(ST.parent_key(task_id), fence=None, event_id="context.compaction:" + intent_id, event_type="context.compaction_installed", mutate=f, evidence_ref=candidate_ref)["record"]
                return {"task_id": task_id, "installed": candidate_ref, "through_seq": cand["through_seq"], "event_cursor": out["event_cursor"], "intent_id": intent_id}
            return _once(s, intent_id, payload, effect)
    try: return _with(root, go)
    except (Stale, ValueError) as e:
        if not str(e).startswith("intent_id"): _refusal(root, task_id, "context.compaction_refused", {"candidate_ref": candidate_ref, "intent_id": intent_id}, e)
        raise


def compaction_identity(rec):
    """Identity of the installed summary an unproposed packet must have been rendered with (None = no summary)."""
    cp = ((rec or {}).get("context") or {}).get("compaction")
    return {"candidate_ref": cp["candidate_ref"], "through_seq": cp["through_seq"]} if cp else None


def in_flight(s, rec):
    """Requests between dispatch and result: a STARTED source step, a harness invocation still DISPATCHED/HOST_PENDING/UNKNOWN,
    or a RUNNING work-order attempt. A recorded result (or a failed/blocked step) is a request boundary."""
    out = []
    steps = rec.get("steps")
    if isinstance(steps, dict):
        from . import harness_bridge as HB
        for n, st in steps.items():
            if st.get("state") == "STARTED": out.append(f"{n} STARTED")
            for iid in (s.get(HB.OPS + st["operation_id"], []) if st.get("operation_id") else []):
                state = (s.get(HB.INV + iid) or {}).get("state")
                if state in ("DISPATCHED", "HOST_PENDING", "UNKNOWN"): out.append(f"harness invocation {iid} {state}")
    elif isinstance(steps, list):
        out += [f"step-{i + 1} attempt {k + 1} RUNNING" for i, st in enumerate(steps) for k, a in enumerate(st.get("attempts") or []) if a.get("state") == "RUNNING"]
    return out


# ---------------------------------------------------------------- branch merge
def producing_basis(s, task_id, branch_id, art):
    """The basis a branch result was ACTUALLY produced against: a harness result/reply/receipt resolves through its canonical
    invocation record (task, requirement revision) and the dispatched packet's context basis; a generic branch envelope must
    carry {basis: {task_id, branch_id, requirement_revision, context_revision}} inside its immutable content. Otherwise refused."""
    iid = art.get("invocation_id") if isinstance(art, dict) else None
    if iid and art.get("kind") in ("harness_native_result", "source_reply", "harness_host_receipts_stale", "harness_host_receipts_late"):
        from . import harness_bridge as HB
        inv = s.get(HB.INV + iid)
        if inv:
            pref = s.read_artifact(inv["request_ref"]).get("source_packet_ref")
            cb = packet_basis(s, pref) or {}
            out = {"task_id": inv["task_id"], "requirement_revision": inv["requirement_revision"], "context_revision": cb.get("context_revision"), "source": f"harness invocation {iid}"}
        else:   # direct local proposal: the job's own invocation record
            rec = _record(s, task_id)
            hit = next((i for st in (rec.get("steps") or {}).values() for i in st.get("invocations") or [] if i.get("invocation_id") == iid), None)
            if hit is None: raise ValueError(f"result names invocation {iid}, which this task never dispatched")
            out = {"task_id": task_id, "requirement_revision": hit.get("requirement_revision"), "context_revision": (hit.get("dispatch_basis") or {}).get("context_revision"), "source": f"source invocation {iid}"}
    elif isinstance(art, dict) and isinstance(art.get("basis"), dict):
        bb = art["basis"]
        if bb.get("branch_id") != branch_id: raise ValueError(f"result envelope is bound to branch {bb.get('branch_id')!r}, not {branch_id!r}")
        out = {"task_id": bb.get("task_id"), "requirement_revision": bb.get("requirement_revision"), "context_revision": bb.get("context_revision"), "source": "envelope basis"}
    else:
        raise ValueError("branch result binds no producing identity: use a canonical harness result or an envelope with basis {task_id, branch_id, requirement_revision, context_revision}")
    if out["task_id"] != task_id: raise ValueError(f"result was produced for task {out['task_id']!r}, not {task_id!r}")
    return out


def merge_branch(root, task_id, *, branch_id, result, expected_requirement_revision, expected_context_revision, intent_id, kind="evidence", supersedes=None, by="coordinator"):
    """Merge a selected branch result: result = {ref, sha256, basis?}. The bound digest must name the artifact; its producing
    basis comes from the artifact/canonical records (producing_basis) and a supplied basis must equal it (a relabel is stale
    evidence); destination revisions must be the expected ones; a result produced against an older basis is stale evidence only. Exact replay (same intent or same branch+digest) returns the existing
    receipt and changes nothing. No tool runs and no completed effect is reapplied."""
    if kind not in MERGE_KINDS: raise ValueError(f"kind must be one of {MERGE_KINDS}")
    payload = {"kind": "context.merge", "task_id": task_id, "branch_id": branch_id, "result": result, "expected": [expected_requirement_revision, expected_context_revision],
               "merge_kind": kind, "supersedes": supersedes}

    def go(s):
        with O._txn(s):
            def effect():
                rec = _record(s, task_id)
                ref = (result or {}).get("ref")
                if not isinstance(ref, str) or (result or {}).get("sha256") != ref[10:74]: raise ValueError("result must be {ref, sha256} where sha256 is the artifact's digest")
                b = producing_basis(s, task_id, branch_id, s.read_artifact(ref))   # from the immutable artifact / canonical records, never the caller's label
                claimed = (result or {}).get("basis")
                if claimed is not None and {k: claimed.get(k) for k in ("requirement_revision", "context_revision")} != {k: b[k] for k in ("requirement_revision", "context_revision")}:
                    raise Stale(f"supplied basis r{claimed.get('requirement_revision')}/c{claimed.get('context_revision')} relabels a result produced at r{b['requirement_revision']}/c{b['context_revision']} ({b['source']}): kept as evidence only")
                prior = next((m for m in ((rec.get("context") or {}).get("merges") or []) if m["branch_id"] == branch_id), None)
                if prior:   # a branch result identity is immutable: only an exact replay (same digest AND metadata) is a no-effect duplicate
                    same = (prior["result_ref"], prior["kind"], prior.get("supersedes"), prior.get("basis")) == (ref, kind, supersedes, b)
                    if not same: raise ValueError(f"branch {branch_id} already merged {prior['result_ref']} ({prior['kind']}); a changed result under the same branch id is refused (merge a new branch result that supersedes it)")
                    return dict(prior["receipt"], duplicate=True)
                if not configured(rec): raise ValueError("task context is not configured")
                if ST._terminal(rec): raise ValueError(f"task is {rec.get('state')}; nothing to merge into")
                cur = (rec.get("requirement_revision", 1), revision(rec))
                if cur != (expected_requirement_revision, expected_context_revision): raise Stale(f"destination is at r{cur[0]}/c{cur[1]}, the merge expected r{expected_requirement_revision}/c{expected_context_revision}")
                if (b.get("requirement_revision"), b.get("context_revision")) != cur:
                    raise Stale(f"branch result was produced against r{b.get('requirement_revision')}/c{b.get('context_revision')}, destination is r{cur[0]}/c{cur[1]}: stale result kept as evidence only")
                if supersedes and not any(m["result_ref"] == supersedes for m in rec["context"].get("merges") or []): raise ValueError("supersedes must name an earlier merged result")
                receipt = {"task_id": task_id, "branch_id": branch_id, "result_ref": ref, "kind": kind, "requirement_revision": cur[0], "context_revision": cur[1], "intent_id": intent_id}
                rref = s.put_artifact(dict(receipt, schema="hive-branch-merge-v1", supersedes=supersedes, by=by))
                receipt["receipt_ref"] = rref

                def f(r):
                    r["context"].setdefault("merges", []).append({"branch_id": branch_id, "result_ref": ref, "kind": kind, "supersedes": supersedes, "basis": b, "receipt": receipt, "at": _now()})
                out = s.commit_in_txn(ST.parent_key(task_id), fence=None, event_id="context.merge:" + intent_id, event_type="context.branch_merged", mutate=f, evidence_ref=rref)["record"]
                return dict(receipt, event_cursor=out["event_cursor"])
            return _once(s, intent_id, payload, effect)
    try: return _with(root, go)
    except (Stale, ValueError) as e:
        if not str(e).startswith("intent_id"):
            _refusal(root, task_id, "context.branch_result_stale" if isinstance(e, Stale) else "context.merge_refused", {"intent_id": intent_id, "branch_id": branch_id, "result": result}, e)
        raise


# ---------------------------------------------------------------- dispatch helpers (source / composition / bridge)
def dispatch_context(s, rec, *, next_action=None):
    """At a dispatch boundary: capture live, refuse unresolved instructions, render and persist the portable packet.
    -> None (no context) or {portable_ref, text, text_sha256, basis}."""
    if not configured(rec): return None
    cap = capture(s, rec)
    if cap["problems"]: raise Stale("current context cannot be resolved; nothing was dispatched: " + "; ".join(cap["problems"]))
    d, text = portable(s, rec, cap=cap, next_action=next_action)
    ref = s.put_artifact({"kind": "portable_context", "portable": d, "text": text, "text_sha256": _sha(text)})
    measure = {"portable_bytes": len(text.encode("utf-8")), "instruction_bytes": sum(e.get("bytes") or 0 for e in cap["instructions"].get("entries") or []),
               "evidence_sha256": [e.get("sha256") for e in cap["evidence"] if e.get("sha256")], "retrieval": cap["retrieval_stats"].get("stats") or {}}
    return {"portable_ref": ref, "text": text, "text_sha256": _sha(text), "basis": cap["basis"], "measure": measure, "compaction": compaction_identity(rec)}


def packet_basis(s, packet_ref):
    """The recorded context basis of a source packet artifact (None for packets without a context)."""
    try: return (s.read_artifact(packet_ref).get("context") or {}).get("basis")
    except (ValueError, OSError, TypeError): return None


# ---------------------------------------------------------------- provenance
def _find(obj, needle):
    if isinstance(obj, str): return obj == needle
    if isinstance(obj, dict): return any(_find(v, needle) for v in obj.values())
    if isinstance(obj, list): return any(_find(v, needle) for v in obj)
    return False


def provenance(root, task_id, artifact_ref=None):
    """Read-only: what each dispatch actually carried (packet, portable text, instructions, evidence, requested/selected/observed
    route) and, for `artifact_ref`, the exact producing step with its input packet and check refs. Works after restart."""
    def go(s):
        rec = _record(s, task_id)
        c = _contract(s, rec)
        steps = rec.get("steps") if isinstance(rec.get("steps"), dict) else {}
        dispatches = []
        for n, st in steps.items():
            if not n.startswith("propose#"): continue
            k = n.split("#", 1)[1]
            pk = (steps.get(f"packet#{k}") or {}).get("receipt") or {}
            body = {}
            try: body = s.read_artifact(pk["packet_ref"]) if pk.get("packet_ref") else {}
            except (ValueError, OSError): body = {"error": "packet artifact unreadable"}
            ctxp = body.get("context") or {}
            port = {}
            if ctxp.get("portable_ref"):
                try: port = s.read_artifact(ctxp["portable_ref"]).get("portable") or {}
                except (ValueError, OSError): port = {"error": "portable artifact unreadable"}
            r = st.get("receipt") or {}
            dispatches.append({"step": n, "operation_id": st.get("operation_id"), "invocations": [i.get("invocation_id") for i in st.get("invocations") or []],
                               "packet_ref": pk.get("packet_ref"), "packet_sha256": pk.get("packet_sha256"), "portable_ref": ctxp.get("portable_ref"),
                               "portable_text_sha256": ctxp.get("text_sha256"), "basis": ctxp.get("basis") or pk.get("basis"),
                               "instructions": [{k2: e.get(k2) for k2 in ("precedence", "kind", "origin", "scope", "applies_to", "sha256")} for e in (port.get("instructions") or {}).get("entries") or []],
                               "evidence": [{k2: e.get(k2) for k2 in ("requested_ref", "resolved_path", "sha256", "status")} for e in port.get("evidence") or []],
                               "route": {"requested": (c.get("harness") or {}).get("route"), "selected": body.get("route") or (port.get("route") or {}).get("selected"),
                                         "observed": {"provider": r.get("provider"), "model": r.get("response_model"), "native": r.get("native")}},
                               "state": st.get("state")})
        if isinstance(rec.get("steps"), list): dispatches = _wo_dispatches(s, rec)
        out = {"task_id": task_id, "requirement_revision": rec.get("requirement_revision", 1), "context_revision": revision(rec), "dispatches": dispatches, "project": (rec.get("context") or {}).get("project")}
        if artifact_ref:
            prod = _wo_producers(s, rec, artifact_ref) if isinstance(rec.get("steps"), list) else _source_producers(s, rec, c, artifact_ref, {d["step"]: d for d in dispatches})
            out["artifact"] = {"ref": artifact_ref, "producers": prod, "found": bool(prod)}
        if isinstance(rec.get("steps"), dict): out["context_work"] = context_work(s, task_id)
        return out
    return _with(root, go)


def _same_path(a, b):
    try: return isinstance(a, str) and isinstance(b, str) and _norm(a) == _norm(b)
    except (TypeError, ValueError): return False


def _source_producers(s, rec, c, artifact_ref, by_step):
    """Exact producing attempt of a source artifact: an attempt step names it, or the delivery (receipt refs/paths and every
    file in its manifest, by path or sha256) packages the recorded (else highest passing) attempt."""
    from . import source_workflow as SW
    steps = rec["steps"]
    hits = [n for n, st in steps.items() if _find(st.get("receipt"), artifact_ref)]
    hits = hits or [n for n, v in (rec.get("artifact_refs") or {}).items() if v == artifact_ref]   # artifact_refs copy the delivery receipt's refs (aliases, not producers)
    dl = (steps.get("deliver") or {}).get("receipt") or {}
    if "deliver" not in hits and dl:
        if any(_same_path(v, artifact_ref) for v in dl.values()): hits.append("deliver")
        elif dl.get("manifest_ref"):
            try: files = s.read_artifact(dl["manifest_ref"]).get("files") or {}
            except (ValueError, OSError): files = {}
            if any(artifact_ref == sha or _same_path(str(Path(dl.get("deliver_dir") or "") / rel), artifact_ref) for rel, sha in files.items()): hits.append("deliver")
    out = []
    for n in dict.fromkeys(hits):
        k = n.split("#", 1)[1] if "#" in n else (str(SW.producing_attempt(rec) or "") or None)
        d = by_step.get(f"propose#{k}") or {}
        out.append({"step": n, "attempt": int(k) if k and k.isdigit() else None, "operation_id": (steps.get(n) or {}).get("operation_id"),
                    "input_packet_ref": ((steps.get(f"packet#{k}") or {}).get("receipt") or {}).get("packet_ref") if k else None,
                    "proposal_reply_ref": ((steps.get(f"propose#{k}") or {}).get("receipt") or {}).get("reply_ref") if k else None,
                    "proposal_operation_id": d.get("operation_id"), "proposal_invocations": d.get("invocations"), "portable_ref": d.get("portable_ref"),
                    "portable_text_sha256": d.get("portable_text_sha256"), "dispatch_basis": d.get("basis"), "route": d.get("route"),
                    "dispatched_evidence": d.get("evidence"), "dispatched_instructions": d.get("instructions"),
                    "apply_receipt": (steps.get(f"apply#{k}") or {}).get("receipt") if k else None,
                    "check_receipt": (steps.get(f"check#{k}") or {}).get("receipt") if k else None,
                    "contract_ref": rec.get("contract_ref") or rec.get("definition_ref")})
    return out


def _wo_request(s, a):
    try: return s.read_artifact(a.get("request_ref") or a.get("packet_ref"))
    except (ValueError, OSError, TypeError): return {"error": "request artifact unreadable"}


def _wo_dispatches(s, rec):
    """Each work-order attempt as dispatched: identities, immutable request (input digest re-derived), route (action/Body) and its gate."""
    from . import work_orders as W
    out = []
    for i, st in enumerate(rec["steps"]):
        for k, a in enumerate(st.get("attempts") or []):
            req = _wo_request(s, a)
            out.append({"step": f"step-{i + 1}", "capability": st.get("capability"), "attempt": k + 1, "state": a.get("state"), "operation_id": a.get("operation_id") or st.get("operation_id"),
                        "invocation_id": a.get("invocation_id"), "requirement_revision": a.get("requirement_revision"), "request_ref": a.get("request_ref") or a.get("packet_ref"),
                        "input_digest": a.get("input_digest"), "input_digest_verified": isinstance(req.get("packet"), dict) and W._sha(req["packet"]) == a.get("input_digest"),
                        "route": {"action": a.get("action"), "body": a.get("body"), "runner": (a.get("body_handle") or {}).get("runner")},
                        "gate_passed": ((req.get("gate") or {}).get("checks") or {}).get("gate_passed")})
    return out


def _wo_producers(s, rec, artifact_ref):
    """Exact producing attempt of a work-order artifact (attempt artifact path, a file of an accepted output manifest by path or
    sha256, or an attempt ref): its immutable request (packet, compiled dispatch, gate, supplied amendments/evidence), definition/
    binding inputs, route/Body handle, verifier check and the composition calls of that step attempt."""
    from . import work_orders as W
    defn = {}
    try: defn = s.read_artifact(rec["definition_ref"]) if rec.get("definition_ref") else {}
    except (ValueError, OSError): pass
    calls = (rec.get("composition") or {}).get("calls") or {}
    out = []
    for i, st in enumerate(rec["steps"]):
        atts = st.get("attempts") or []
        acc = next((k for k in range(len(atts) - 1, -1, -1) if atts[k].get("state") == "ACCEPTED"), None)
        for k, a in enumerate(atts):
            named = _same_path(a.get("artifact"), artifact_ref) or artifact_ref in [a.get(x) for x in ("request_ref", "packet_ref", "body_ref", "observation_ref")]
            if not named and k == acc:
                outdir = Path(a.get("artifact") or "").parent
                named = any(artifact_ref == sha or _same_path(str(outdir / rel), artifact_ref) for rel, sha in (st.get("output_manifest") or {}).items())
            if not named: continue
            req = _wo_request(s, a)
            pkt = req.get("packet") if isinstance(req.get("packet"), dict) else {}
            mine = {key: {**{x: v for x, v in call.items() if isinstance(v, str) and x.endswith("_ref")}, "state": call.get("state"), "usage": call.get("usage"), "lease": call.get("lease")}
                    for key, call in calls.items() if key.split(":")[1:3] == [str(i), str(k + 1)]}
            out.append({"step": f"step-{i + 1}", "capability": st.get("capability"), "attempt": k + 1, "state": a.get("state"), "accepted": k == acc,
                        "operation_id": a.get("operation_id") or st.get("operation_id"), "invocation_id": a.get("invocation_id"),
                        "producing_requirement_revision": a.get("requirement_revision"), "current_task_revision": rec.get("requirement_revision", 1),
                        "definition_ref": rec.get("definition_ref"), "binding_ref": rec.get("binding_ref"), "request_ref": a.get("request_ref") or a.get("packet_ref"),
                        "input_digest": a.get("input_digest"), "input_digest_verified": bool(pkt) and W._sha(pkt) == a.get("input_digest"),
                        "input_root": pkt.get("input"), "input_manifest": defn.get("input_manifest"), "artifact_path": a.get("artifact"),
                        "output_manifest": st.get("output_manifest") if k == acc else None,
                        "supplied_amendments": pkt.get("amendments") or [], "supplied_evidence": pkt.get("attached_evidence") or [],
                        "compiled_dispatch": req.get("compiled"), "gate": req.get("gate"),
                        "route": {"action": a.get("action"), "body": a.get("body")}, "body_handle": a.get("body_handle"), "body_ref": a.get("body_ref"),
                        "check": {"observation_ref": a.get("observation_ref"), "ok": (a.get("observation") or {}).get("ok"), "discrepancy": (a.get("observation") or {}).get("discrepancy")},
                        "composition_calls": mine})
    return out


# ---------------------------------------------------------------- project references (metadata only)
def _task_rows(s):
    rows = []
    for key in ("source/jobs", "workorder/jobs"):
        for i in s.get(key, []) or []:
            if ST.is_side(i): continue
            try: rec = s.get(ST.parent_key(i))
            except ValueError: continue
            p = ((rec or {}).get("context") or {}).get("project")
            if p: rows.append((p, i, rec.get("state")))
    return rows


def projects(root):
    """Project views derived from canonical task bindings, with the UI reference metadata (label / detached)."""
    def go(s):
        out = {}
        for p, tid, state in _task_rows(s):
            v = out.setdefault(p["project_id"], {"project_id": p["project_id"], "project_root": p["project_root"], "tasks": [], "reference": s.get(PROJECT_REF + p["project_id"])})
            v["tasks"].append({"task_id": tid, "state": state, "worktree_root": p["worktree_root"]})
        return sorted(out.values(), key=lambda v: v["project_root"])
    return _with(root, go)


def set_project_reference(root, project, *, detached, label=None, by="operator"):
    """Attach/label or detach (hide) a UI project reference. Never deletes source, artifacts or tasks, never cancels work."""
    def go(s):
        with O._txn(s):
            cur = s.get(PROJECT_REF + project) or {"project_id": project, "history": []}
            cur.update(detached=bool(detached), label=label if label is not None else cur.get("label"))
            cur["history"].append({"detached": bool(detached), "label": cur.get("label"), "by": by, "at": _now()})
            s.set(PROJECT_REF + project, cur)
            return cur
    return _with(root, go)


# ---------------------------------------------------------------- usage observations and context-work measurement (portable path)
USAGE_LEDGER = "usage-ledger.jsonl"   # the store's existing UsageLedger file (dispatch_gate); observation rows never change totals/reservations
_PROXY = {"name": "harness_proxy_summary", "paths": {"input_total": "in", "output": "out", "cache_read": "cache_read", "fresh_input": None, "cache_write": None, "reasoning": None},
          "cache": "subset_of_input", "reasoning": None, "authority": "gateway", "added_to_gateway": True}
_NATIVE = {"name": "opencode_native_summary", "paths": {"fresh_input": "in", "output": "out", "cache_read": "cache_read", "cache_write": "cache_write", "reasoning": "reasoning", "input_total": None},
           "cache": "disjoint", "reasoning": "disjoint", "authority": "native_harness", "added_to_gateway": False}
_T3 = {"name": "t3_thread", "paths": {"input_total": "input", "output": "output", "fresh_input": None, "cache_read": None, "cache_write": None, "reasoning": None},
       "cache": None, "reasoning": None, "authority": "t3_thread", "added_to_gateway": False}


def usage_observations(result):
    """normalize_usage observations for ONE bridge result (gateway proxy summary, native OpenCode tokens beside it, or T3-reported
    thread usage). Absent counters stay None; nothing is coerced. Request id = invocation id (one invocation, one request scope)."""
    from . import usage_ledger as UL
    iid = result["invocation_id"]
    ha = result.get("ha_result") or {}
    u = ha.get("usage") if isinstance(ha.get("usage"), dict) else {}
    out = []
    if result.get("route") in ("t3-codex", "t3-claude"):
        out.append(UL.normalize_usage(u.get("raw"), endpoint_profile=_T3, invocation_id=iid, request_id=iid, observation_id=iid + ":t3"))
    else:
        out.append(UL.normalize_usage({k: u.get(k) for k in ("in", "out", "cache_read")} if u else None, endpoint_profile=_PROXY, invocation_id=iid, request_id=iid, observation_id=iid + ":gateway"))
        if isinstance(u.get("harness_native"), dict):
            out.append(UL.normalize_usage(u["harness_native"], endpoint_profile=_NATIVE, invocation_id=iid, request_id=iid + ":native", observation_id=iid + ":native"))
    return out


def append_usage(store_root, result):
    """Append the result's observations to the store's existing UsageLedger (exact redelivery appends nothing). -> observation ids."""
    from . import usage_ledger as UL
    led, ids = UL.UsageLedger(Path(store_root) / USAGE_LEDGER, {}), []
    for o in usage_observations(result):
        led.append_observation(o); ids.append(o["observation_id"])
    return ids


def context_work(root, task_id):
    """Measured context work for a task: packets built, portable bytes, evidence re-dispatch (repeated retrieval), retrieval reads,
    and the usage aggregate over its harness invocations (unknown stays unknown). Read-only."""
    def go(s):
        rec = _record(s, task_id)
        steps = rec.get("steps") if isinstance(rec.get("steps"), dict) else {}
        packets = [st["receipt"] for n, st in steps.items() if n.startswith("packet#") and st.get("state") == "DONE"]
        packets += [x["step"]["receipt"] for x in rec.get("superseded_steps") or [] if x["name"].startswith("packet#") and x["step"].get("receipt")]
        seen, repeated, nbytes, reads = {}, 0, 0, {"files_read": 0, "bytes_read": 0}
        for pk in packets:
            try: body = s.read_artifact(pk["packet_ref"])
            except (KeyError, ValueError, OSError): continue
            m = (body.get("context") or {}).get("measure") or {}
            nbytes += m.get("portable_bytes") or 0
            for k in reads: reads[k] += (m.get("retrieval") or {}).get(k) or 0
            for sha in m.get("evidence_sha256") or []:
                repeated += 1 if sha in seen else 0; seen[sha] = True
        # A superseded proposal still consumed work. Select immutable observations
        # by invocation identity, including retries, rather than a mutable booking
        # marker on only the current step. Unreported invocations stay explicit.
        proposal_steps = [st for n, st in steps.items() if n.startswith("propose#")]
        proposal_steps += [x["step"] for x in rec.get("superseded_steps") or [] if x["name"].startswith("propose#")]
        iids = {i["invocation_id"] for st in proposal_steps for i in st.get("invocations") or [] if i.get("invocation_id")}
        agg = None
        observed = set()
        if iids:
            from . import usage_ledger as UL
            obs = [o for o in UL.UsageLedger(Path(s.root) / USAGE_LEDGER, {}).observations() if o["invocation_id"] in iids]
            observed = {o["invocation_id"] for o in obs}
            if obs: agg = UL.aggregate_usage(obs)
        return {"task_id": task_id, "packets": len(packets), "portable_bytes": nbytes, "repeated_evidence_dispatches": repeated, "retrieval": reads,
                "harness_invocations_with_observations": len(observed), "invocations_without_observations": sorted(iids - observed),
                "usage": agg, "accepted": rec.get("state") == "DELIVERED"}
    return _with(root, go)
