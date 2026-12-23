"""Side questions on the existing work-order record/index (additive kind=side_question, id prefix sq-).

A side child freezes its parent's committed revision/event cursor and selected evidence in the same transaction
that creates it, keeps the operator's question and context separate, and is routed deterministically before any
generation. Known status/receipt facts are answered from the snapshot with zero inference. An interpretive question
runs at most one read-only call through the existing m2_model.source_call (canonical resource admission), and only
inside the registered supervisor at a cooperative boundary: a Body.wait poll, a committed work/source step boundary,
or idle selection. There is no queue, daemon, thread or scheduler of its own and no nested drain.

Ordinary side text never enters a parent dispatch packet. Only accepted amendments (steer) and deliberately promoted
evidence do (dispatch_inputs). Promotion is one Store transaction over parent + child typed events; it never replays
the call that produced the answer. Cancelling an in-flight side call is boundary-emulated: the HTTP request is not
aborted remotely, its late result is retained as evidence and never becomes the answer.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from . import operator_runtime as O
from .storage import Store, Fenced, _lease_alive, _start_token

KIND = "side_question"
JOB, INDEX, PREFIX = "workorder/job/", "workorder/jobs", "sq-"   # the existing work-order record/index
INTENT, SURFACE = "task/intent/", "task/surface/"
IN_LIMIT, OUT_LIMIT, TIMEOUT_S, MARGIN_S, RECHECK_S = 4096, 1024, 120, 5, 5
OPEN = ("ROUTING", "QUEUED", "WAITING_RESOURCE", "RUNNING", "CANCEL_REQUESTED")
HELD = ("UNKNOWN",)        # dispatched without positive completion: never re-dispatched, never treated as released
DONE = ("ANSWERED", "CANCELLED", "FAILED", "REFUSED")
SYSTEM = ("You answer an operator's side question about a running HIVE task. You are read-only: you cannot change, "
          "steer, pause or run the task. Answer briefly from the snapshot and evidence; say plainly what is unknown.")
CANCEL_LABEL = ("boundary_emulated: an in-flight HTTP inference is not aborted remotely; HIVE discards its result at the "
                "completion boundary and keeps it as late evidence")
HOLD_LABEL = ("until_completion: the side call's accounting lease keeps its GPU slot (across expiry and owner death) until a positive "
              "response from its original owner. Idle inventory is insufficient; invocation-bound recovery remains unqualified")
SIDE_HISTORY_EXCLUDED = ("definition_ref", "contract_ref")   # task definitions never become side evidence by reference

_SUPERVISOR = ContextVar("hive_side_supervisor", default=None)
_DRAINING = ContextVar("hive_side_draining", default=False)
_RETRY_AT = {}   # per-process recheck pacing for WAITING_RESOURCE children (no persisted queue)
ADVISOR = None   # optional Laya seam: callable(eligible_routes, meta) -> [route_id, ...]; advice only, never eligibility


class Stale(ValueError):
    """The request names a revision/attempt/invocation/result that is no longer current; nothing was changed."""


class Unsupported(ValueError):
    """The control is not supported for this task kind (truthful label, nothing was changed)."""


class _Skip(Exception):
    pass


def _json(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
def _sha(x): return hashlib.sha256(x if isinstance(x, bytes) else _json(x).encode("utf-8")).hexdigest()
def _now(): return O._now()


def _with(root, fn):
    s = root if isinstance(root, Store) else Store(root)
    try:
        return fn(s)
    finally:
        if s is not root:
            s.close()


def is_side(task_id): return isinstance(task_id, str) and task_id.startswith(PREFIX)


def parent_key(task_id):
    if isinstance(task_id, str) and re.fullmatch(r"wo-[0-9a-f]{16}", task_id):
        return "workorder/job/" + task_id
    if isinstance(task_id, str) and re.fullmatch(r"sj-[0-9a-f]{12}", task_id):
        return "source/job/" + task_id
    raise ValueError("task_id must name a work order (wo-...) or source job (sj-...)")


def _terminal(rec):
    return rec.get("state") in ({"VERIFIED"} if rec.get("kind", "work_order") == "work_order" else {"DELIVERED", "FAILED", "ROLLED_BACK", "STOPPED", "AWAITING_CHECK"})


def _note(rec, msg):
    rec.setdefault("history", []).append({"state": rec.get("state"), "at": _now(), **({"detail": msg} if rec.get("kind") == "source" else {"reason": msg})})


def _commit(s, key, event_type, mutate, *, fence=None, event_id=None, create=False, evidence_ref=None):
    """One typed commit in its own transaction (never called inside another transaction)."""
    with O._txn(s):
        return s.commit_in_txn(key, fence=fence, event_id=event_id or uuid.uuid4().hex, event_type=event_type, mutate=mutate,
                               create=create, evidence_ref=evidence_ref)["record"]


def _dedup(s, intent_id, payload):
    """Inside a transaction: the stored result for a repeated identical intent, None for a new one; a reused id with a changed payload refuses."""
    cur = s.get(INTENT + intent_id)
    if cur is None:
        return None
    if cur["payload_sha256"] != _sha(payload):
        raise ValueError(f"intent_id {intent_id} was already used with a different payload; nothing was changed")
    return cur


def _remember_intent(s, intent_id, payload, result):
    s.set(INTENT + intent_id, {"payload_sha256": _sha(payload), "kind": payload.get("kind"), "result": result, "at": _now()})


# ---------------------------------------------------------------- snapshot, evidence, classification
def _brief(d):
    return {k: (v[:200] if isinstance(v, str) else v) for k, v in (d or {}).items() if v is None or isinstance(v, (str, int, float, bool))}


def snapshot(rec):
    """Parent facts a side question may see: task state and receipts; never contract/definition/evaluator inputs."""
    steps = rec.get("steps")
    if isinstance(steps, dict):   # source job
        st = {n: {"state": v.get("state"), "operation_id": v.get("operation_id"), "tries": v.get("tries"), "receipt": _brief(v.get("receipt"))}
              for n, v in steps.items()}
    else:
        st = [{"capability": x.get("capability"), "operation_id": x.get("operation_id"), "accepted": x.get("accepted"),
               "attempts": [{"action": a.get("action"), "state": a.get("state"), "invocation_id": a.get("invocation_id"),
                             "outbox_state": a.get("outbox_state"), "observation_ref": a.get("observation_ref"),
                             "discrepancy": str((a.get("observation") or {}).get("discrepancy") or "")[:300]} for a in x.get("attempts", [])]}
              for x in steps or []]
    return {"task_id": rec.get("job_id"), "kind": rec.get("kind", "work_order"), "state": rec.get("state"), "goal": rec.get("goal") or rec.get("objective"),
            "requirement_revision": rec.get("requirement_revision", 1), "event_cursor": rec.get("event_cursor"), "step_cursor": rec.get("cursor"),
            "desired_state": rec.get("desired_state"), "held_pause": rec.get("held_pause"), "blocker": rec.get("blocker"), "outcome": rec.get("outcome"),
            "usage": rec.get("usage"), "steps": st, "artifact_refs": rec.get("artifact_refs"), "amendments": len(rec.get("amendments") or []),
            "controls": [{k: c.get(k) for k in ("intent_id", "kind", "status")} for c in rec.get("controls") or []]}


_REF = re.compile(r"artifacts/[0-9a-f]{64}\.json")


def owned_refs(rec):
    """Artifact refs the parent record itself names (its receipts, observations and binding_ref), minus task definitions.
    A side request can select evidence only from this set: it cannot inject arbitrary Store or evaluator refs."""
    # Explicit evidence fields only. A hash pasted into a control reason or a
    # contract/packet reference cannot grant access to an unrelated artifact.
    refs = [rec.get("binding_ref")]
    refs.extend((rec.get("artifact_refs") or {}).values())
    refs.extend(e.get("ref") for e in rec.get("attached_evidence") or [])
    steps = rec.get("steps") or []
    if isinstance(steps, list):
        refs.extend(a.get("observation_ref") for st in steps for a in st.get("attempts") or [])
    else:
        for st in steps.values():
            receipt = st.get("receipt") or {}
            refs.extend(receipt.get(k) for k in ("manifest_ref", "evidence_ref", "observation_ref", "receipt_ref"))
    return list(dict.fromkeys(r for r in refs if isinstance(r, str) and _REF.fullmatch(r)))


MAX_EVIDENCE_FILE = 8 << 20


def manifest_items(rec):
    """Work-order outputs the parent's own committed output manifests list, named <task_id>/step<i>/<rel> (i is 0-based,
    the same names the task surface shows). -> {name: (base_dir, rel, sha256)}"""
    out, steps = {}, rec.get("steps")
    for i, st in enumerate(steps if isinstance(steps, list) else []):
        if st.get("accepted") and isinstance(st.get("output_manifest"), dict):
            for rel, sha in st["output_manifest"].items():
                out[f"{rec.get('job_id')}/step{i}/{rel}"] = (os.path.dirname(st["accepted"]), rel, sha)
    return out


def _manifest_file(base, rel, sha):
    """Read one manifest-listed file with containment/no-link checks and its exact digest; refuse anything else."""
    from pathlib import Path
    parts = rel.split("/") if isinstance(rel, str) else []
    if not parts or any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
        raise ValueError(f"manifest path {rel!r} is unsafe")
    b = Path(base)
    p = b.joinpath(*parts)
    absolute = p.absolute()
    for q in [*reversed(absolute.parents), absolute]:
        st = q.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"linked evidence path {q} is refused")
    if not p.resolve(strict=True).is_relative_to(b.resolve(strict=True)) or not p.is_file() or p.stat().st_size > MAX_EVIDENCE_FILE:
        raise ValueError(f"evidence file {rel!r} is missing, outside its output folder or over 8 MiB")
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"evidence file {rel!r} changed after its manifest (digest mismatch)")
    return p, data


def _default_evidence(rec):
    steps = rec.get("steps")
    if isinstance(steps, dict):
        done = sorted((v for v in steps.values() if v.get("state") == "DONE"), key=lambda v: str(v.get("finished_at")))
        refs = [r for v in done[-2:] for r in _REF.findall(_json(v.get("receipt") or {}))]
    else:
        refs = [a["observation_ref"] for x in steps or [] for a in x.get("attempts", []) if a.get("observation_ref")]
    return list(dict.fromkeys(refs))[-2:]


def select_evidence(s, rec, wanted):
    """wanted: None (latest observations/receipts) or [{ref, sha256}] where ref is EITHER a Store artifact the parent
    record itself names (receipts, observations, binding_ref) OR <task_id>/step<i>/<rel> from the parent's committed
    output manifests. The sha256 must be exact and the bytes readable now; anything else is refused, never skipped."""
    owned = set(owned_refs(rec))
    if wanted is None:
        return [{"ref": r, "sha256": r[10:74], "kind": "store"} for r in _default_evidence(rec) if r in owned]
    if not isinstance(wanted, list) or len(wanted) > 6:
        raise ValueError("evidence must be a list of at most 6 {ref, sha256} items")
    files, out = manifest_items(rec), []
    for e in wanted:
        if not isinstance(e, dict) or set(e) - {"ref", "sha256"}:
            raise ValueError("each evidence item is exactly {ref, sha256}")
        ref, sha = e.get("ref"), e.get("sha256")
        if ref in owned:
            if sha != ref[10:74]:
                raise ValueError(f"evidence {ref} sha256 does not match its content address")
            s.read_artifact(ref)   # digest-verified now; an unreadable ref refuses
            out.append({"ref": ref, "sha256": sha, "kind": "store"})
        elif ref in files:
            base, rel, msha = files[ref]
            if sha != msha:
                raise ValueError(f"evidence {ref} sha256 is not the parent's manifest digest")
            p, _ = _manifest_file(base, rel, msha)
            out.append({"ref": ref, "sha256": sha, "kind": "output", "path": str(p)})
        else:
            raise ValueError(f"evidence {str(ref)[:90]} is neither named by the parent record nor in its output manifests; side requests cannot inject other refs")
    return out


FACTS = {"state": r"\b(status|state|progress|doing|running|stuck|blocked|paused|done|finished)\b",
         "steps": r"\b(steps?|cursor|stages?|attempts?|operations?|invocations?)\b",
         "outputs": r"\b(outputs?|artifacts?|receipts?|results?|deliver\w*|checks?)\b",
         "usage": r"\b(usage|tokens?|cost|calls?|seconds)\b",
         "controls": r"\b(pause\w*|resume\w*|cancel\w*|controls?|held|hold)\b"}
INTERPRET = r"\b(why|should|explain\w*|interpret\w*|think|recommend\w*|compare\w*|better|worse|mean\w*|assess\w*|judge\w*|suggest\w*|opinion|risk\w*|likely|supports?|evidence|unqualified|remains?)\b"


def classify(question, mode=None):
    """Deterministic: the snapshot facts that answer a status/receipt question, or None for an interpretive one."""
    if mode == "status":
        return list(FACTS)
    if mode == "interpret" or re.search(INTERPRET, question, re.I):
        return None
    return [k for k, p in FACTS.items() if re.search(p, question, re.I)] or None


def _facts(snap, keys):
    pick = {"state": lambda: {k: snap[k] for k in ("state", "desired_state", "held_pause", "blocker", "outcome", "requirement_revision", "event_cursor")},
            "steps": lambda: {"step_cursor": snap["step_cursor"], "steps": snap["steps"]},
            "outputs": lambda: {"artifact_refs": snap["artifact_refs"]} if snap["kind"] == "source" else
                       {"accepted": [x["accepted"] for x in snap["steps"]], "observations": [a["observation_ref"] for x in snap["steps"] for a in x["attempts"] if a["observation_ref"]]},
            "usage": lambda: {"usage": snap["usage"]},
            "controls": lambda: {"controls": snap["controls"], "held_pause": snap["held_pause"]}}
    return {k: pick[k]() for k in keys}


def _excerpt(s, e, n):
    """Bounded text of one selected evidence item (re-verified against its digest at read time)."""
    try:
        if e.get("kind") == "output":
            from pathlib import Path
            p = Path(e["path"])
            base, rel = str(p.parent), p.name
            _, data = _manifest_file(base, rel, e["sha256"])
            try:
                return data.decode("utf-8")[:n]
            except UnicodeDecodeError:
                return f"(binary file, {len(data)} bytes, sha256 {e['sha256']})"
        return _json(s.read_artifact(e["ref"]))[:n]
    except (OSError, ValueError) as x:
        return f"(unreadable now: {type(x).__name__}: {str(x)[:120]})"


def _packet(s, sid, snap, evidence, question, context):
    from . import m2_model as M
    for snap_n, ev_n in ((6000, 1200), (3000, 600), (1500, 300)):
        user = ("SIDE CONTEXT (operator-supplied; not part of the task requirement):\n" + (context or "-") +
                f"\n\nTASK SNAPSHOT at requirement revision {snap['requirement_revision']}, event cursor {snap['event_cursor']}:\n" + _json(snap)[:snap_n] +
                "\n\nSELECTED EVIDENCE:\n" + ("".join(f"=== {e['ref']} (sha256 {e['sha256']})\n{_excerpt(s, e, ev_n)}\n" for e in evidence) or "-\n") +
                "\nSIDE QUESTION:\n" + question)
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
        est = M.prompt_bound(msgs)
        if est <= IN_LIMIT:
            return {"kind": "side_packet", "side_id": sid, "messages": msgs, "est_in": est, "limits": {"in": IN_LIMIT, "out": OUT_LIMIT},
                    "timeout_s": TIMEOUT_S, "seed": int(_sha(sid)[:8], 16) % (2 ** 31), "sha256": _sha(msgs)}
    raise ValueError(f"side packet is ~{est} tokens, over the {IN_LIMIT}-token limit even after trimming; select less evidence")


# ---------------------------------------------------------------- create / route
def _usage0(): return {"model_calls": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "active_s": 0.0}


def ask(root, task_id, question, *, context="", evidence=None, mode=None, intent_id=None, expected_revision=None, address=None, by="operator"):
    """Create a side child at the parent's committed revision/cursor (one transaction), then route it before any generation."""
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 2000:
        raise ValueError("a side question needs 1..2000 characters")
    if not isinstance(context, str) or len(context) > 4000:
        raise ValueError("side context must be text of at most 4000 characters")
    if mode not in (None, "status", "interpret"):
        raise ValueError("mode must be status or interpret")
    key = parent_key(task_id)
    intent_id = intent_id or "ask-" + uuid.uuid4().hex[:16]
    payload = {"kind": "ask", "task_id": task_id, "question": question, "context": context, "evidence": evidence, "mode": mode, "expected_revision": expected_revision, "address": address}
    sid = PREFIX + _sha(intent_id)[:16]

    def go(s):
        with O._txn(s):
            dup = _dedup(s, intent_id, payload)
            if dup is None:
                par = s.get(key)
                if par is None:
                    raise KeyError(task_id)
                rev = par.get("requirement_revision", 1)
                if expected_revision is not None and expected_revision != rev:
                    raise Stale(f"parent is at revision {rev}, the request expected {expected_revision}")
                check_address(par, address)
                snap = snapshot(par)
                ev = select_evidence(s, par, evidence)
                facts = classify(question, mode)
                now = time.time()
                rec = {"job_id": sid, "kind": KIND, "goal": f"side question on {task_id}", "state": "ROUTING", "cursor": 0, "steps": [], "blocker": None,
                       "lease": None, "generation": 0, "requirement_revision": 1, "desired_state": "RUNNING", "controls": [], "promotions": [],
                       "history": [], "usage": _usage0(), "created_at": _now(), "intent_id": intent_id, "by": by,
                       "parent": {"task_id": task_id, "key": key, "kind": par.get("kind", "work_order"), "requirement_revision": rev,
                                  "event_cursor": par.get("event_cursor"), "state": par.get("state"), "snapshot_ref": s.put_artifact(snap), "snapshot_sha256": _sha(snap)},
                       "question_ref": s.put_artifact({"question": question}), "context_ref": s.put_artifact({"context": context}),
                       "evidence": ev, "scope": {"read_only": True, "tools": [], "writes": []},
                       "operation_id": f"{sid}/r1/answer", "invocations": [], "route": None, "packet_ref": None, "result": None,
                       "timing": {"created_unix": now}, "timeout_s": TIMEOUT_S}
                if facts:   # known status/receipt facts: zero inference, answered in the creating transaction
                    ans = {"kind": "side_answer", "side_id": sid, "mode": "deterministic", "facts": _facts(snap, facts), "snapshot_sha256": rec["parent"]["snapshot_sha256"]}
                    ref = s.put_artifact(ans)
                    rec.update(state="ANSWERED", route={"route_id": "deterministic", "kind": "deterministic", "inference": False, "selected_by": "deterministic", "facts": facts, "decided_at": _now()},
                               result={"answer_ref": ref, "answer_sha256": ref[10:74], "mode": "deterministic", "invocation_id": None, "completed_at": _now()})
                    rec["timing"].update(first_response_unix=now, completed_unix=now)
                else:
                    rec["packet_ref"] = s.put_artifact(_packet(s, sid, snap, ev, question, context))
                rec["history"].append({"state": rec["state"], "at": _now(), "reason": "side child created at a committed parent cursor"})
                s.commit_in_txn(JOB + sid, fence=None, event_id="side.created:" + sid, event_type="side.created", mutate=lambda r: r.update(rec), create=True)
                s.set(INDEX, s.get(INDEX, []) + [sid])
                _remember_intent(s, intent_id, payload, {"side_id": sid})
                s.record_evidence(task_id, "task.side_child", {"side_id": sid, "intent_id": intent_id, "parent_revision": rev, "parent_event_cursor": par.get("event_cursor")})
        route(s, sid)
        return s.get(JOB + sid)
    try:
        return _with(root, go)
    except Stale as e:
        _with(root, lambda s: s.record_evidence(task_id, "task.intent_stale", {"kind": "ask", "intent_id": intent_id, "reason": str(e)}))
        raise


def routes():
    """Candidate routes with their declared capabilities (configuration reads only, no network, no model load)."""
    from . import discovery as D, m2_model as M
    base = D.pol()["model"]["id"]
    rows = [{"route_id": "resident:" + base, "kind": "resident_local", "model_id": base, "capabilities": ["interpret", "read_only"],
             "category": "local_inference", "hosted": M.is_hosted(base), "qualified": True, "loads_model": False}]
    try:
        for b in M.list_backends():
            if b != base:
                rows.append({"route_id": "backend:" + b, "kind": "hosted" if M.is_hosted(b) else "backend", "model_id": b, "capabilities": ["interpret", "read_only"],
                             "category": "local_inference", "hosted": M.is_hosted(b), "qualified": False, "loads_model": True})
    except Exception:
        pass
    rows.append({"route_id": "harness:coding", "kind": "coding_harness", "model_id": None, "capabilities": ["edit", "check"], "category": "coding_harness",
                 "hosted": False, "qualified": False, "loads_model": False})
    return rows


def filter_routes(rows, need="interpret"):
    """Deterministic capability/scope filter. Advice can only rank what this returns."""
    ok, refused = [], []
    for r in rows:
        why = ("hosted routes are disabled ($0 extra spend)" if r.get("hosted") else
               "not read-only" if "read_only" not in r["capabilities"] else
               f"lacks capability {need}" if need not in r["capabilities"] else
               "would load or swap a model" if r.get("loads_model") else
               "not a qualified resident base" if not r.get("qualified") else None)
        (refused.append(dict(r, refused=why)) if why else ok.append(r))
    return ok, refused


def _laya(eligible, meta):
    url = os.environ.get("HIVE_LAYA_ROUTE_URL")
    if not url:
        raise LookupError("no Laya route endpoint configured (HIVE_LAYA_ROUTE_URL)")
    import urllib.request
    req = urllib.request.Request(url, data=_json({"routes": [r["route_id"] for r in eligible], **meta}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=2) as resp:
        return json.loads(resp.read(65536))["ranking"]


def advise(eligible, meta):
    try:
        ranking = (ADVISOR or _laya)(eligible, meta)
        ids = [r["route_id"] for r in eligible]
        if not isinstance(ranking, list):
            raise TypeError("ranking must be a list of route ids")
        return {"status": "advised", "ranking": [x for x in ranking if x in ids], "ignored": [x for x in ranking if x not in ids]}
    except Exception as e:
        return {"status": "unavailable", "error": f"{type(e).__name__}: {str(e)[:200]}"}


def _eligible(s, est_in, out, timeout):   # seam: canonical admission precheck (store reads only; source_call reserves atomically)
    from . import resource_leases as RL
    return RL.eligible(s, est_in, out, timeout, category="local_inference")


def route(s, sid):
    """Persist the deterministic route (and admission precheck) before any generation."""
    rec = s.get(JOB + sid)
    if rec["state"] != "ROUTING":
        return rec
    pkt = s.read_artifact(rec["packet_ref"])
    ok, refused = filter_routes(routes())
    advice = advise(ok, {"task_kind": KIND, "need": "interpret", "read_only": True}) if ok else {"status": "skipped", "reason": "no eligible route"}
    ranked = advice.get("ranking") or []
    chosen = next((r for r in ok if r["route_id"] == ranked[0]), None) if ranked else None
    by = "advisor" if chosen else "fallback:qualified_resident_base"
    chosen = chosen or next((r for r in ok if r["kind"] == "resident_local"), None)
    adm = _eligible(s, pkt["est_in"], pkt["limits"]["out"], pkt["timeout_s"]) if chosen else (False, "no eligible route")
    from . import roster
    decision = {"job": roster.labelled("side_task", pkt["est_in"], pkt["limits"]["out"]), "route_id": (chosen or {}).get("route_id"), "kind": (chosen or {}).get("kind"), "model_id": (chosen or {}).get("model_id"),
                "category": (chosen or {}).get("category"), "inference": bool(chosen), "selected_by": by if chosen else None,
                "eligible": [r["route_id"] for r in ok], "refused": [{"route_id": r["route_id"], "why": r["refused"]} for r in refused],
                "advisor": advice, "admission": {"ok": bool(adm[0]), "why": adm[1], "checked_at": _now()}, "decided_at": _now(),
                "packet_sha256": pkt["sha256"]}
    ref = s.put_artifact(decision)

    def f(r):
        if r["state"] != "ROUTING":
            return
        r["route"] = dict(decision, route_ref=ref)
        r["timing"]["routed_unix"] = time.time()
        if not chosen:
            r.update(state="REFUSED", blocker={"kind": "route", "reason": "no eligible read-only qualified route"})
        elif not adm[0]:
            r.update(state="WAITING_RESOURCE", blocker={"kind": "resource", "reason": adm[1], "since": _now()})
        else:
            r["state"] = "QUEUED"
        _note(r, f"routed before generation: {decision['route_id']} ({decision['selected_by']})")
    return _commit(s, JOB + sid, "side.routed", f, evidence_ref=ref)


# ---------------------------------------------------------------- execution (registered supervisor only)
@contextmanager
def supervising(owner):
    tok = _SUPERVISOR.set(owner)
    try:
        yield
    finally:
        _SUPERVISOR.reset(tok)


def _registered(s):
    owner = _SUPERVISOR.get()
    if not owner:
        return False
    inst = s.get("supervisor/instance") or {}
    return inst.get("owner") == owner and inst.get("pid") == os.getpid()


def _held(s):
    return (s.root / "STOP").exists() or bool((s.get("supervisor/control") or {}).get("pause"))


def runnable(s):
    """True when a routed side child is QUEUED (maintenance yields to it)."""
    return any((s.get(JOB + i) or {}).get("state") in ("QUEUED", "ROUTING") for i in s.get(INDEX, []) if is_side(i))


def drain(s, *, boundary, budget_s=None, guard=None):
    """At most ONE side step now, only inside the registered supervisor, never nested, never under global hold/STOP.
    budget_s is the caller's remaining deadline; a side call needing more is left queued. guard() re-checks the
    caller's own ownership before and after the side call (and may raise to end the caller's work).
    Returns {"ran": True, ...} only when a side call or terminal settlement happened."""
    if _DRAINING.get() or not _registered(s) or _held(s):
        return None
    tok = _DRAINING.set(True)
    try:
        for sid in [i for i in s.get(INDEX, []) if is_side(i)]:
            rec = s.get(JOB + sid) or {}
            st = rec.get("state")
            try:
                if st == "ROUTING":
                    route(s, sid)
                    continue
                if st in ("RUNNING", "CANCEL_REQUESTED") and not _lease_alive((rec.get("lease") or {}).get("pid"), (rec.get("lease") or {}).get("token"),
                                                                             (rec.get("lease") or {}).get("at"), time.time(), rec["timeout_s"] + 300):
                    return dict(_settle_dead(s, sid), ran=True)
                if st not in ("QUEUED", "WAITING_RESOURCE") or rec.get("desired_state") != "RUNNING":
                    continue
                if budget_s is not None and budget_s < rec["timeout_s"] + MARGIN_S:
                    continue
                if st == "WAITING_RESOURCE" and _RETRY_AT.get(sid, 0) > time.monotonic():
                    continue
            except Fenced:
                continue
            except Exception as e:   # side bookkeeping never breaks the parent's boundary
                s.record_evidence(sid, "side.drain_error", {"boundary": boundary, "error": f"{type(e).__name__}: {str(e)[:300]}"})
                continue
            if guard:
                guard()
            try:
                out = _run(s, sid, boundary)
            except Exception as e:
                s.record_evidence(sid, "side.drain_error", {"boundary": boundary, "error": f"{type(e).__name__}: {str(e)[:300]}"})
                out = None
            if guard:
                guard()
            if out:
                return out
        return None
    finally:
        _DRAINING.reset(tok)


def _settle_dead(s, sid):
    def f(r):
        if r["state"] not in ("RUNNING", "CANCEL_REQUESTED"):
            return
        inv = r["invocations"][-1] if r["invocations"] else None
        if inv and inv["state"] == "DISPATCHED":
            inv.update(state="UNKNOWN", completed_unix=None, usage={"input_tokens": None, "output_tokens": None, "cached_tokens": None, "coverage": "unknown"},
                       note="owner died after dispatch was committed; the request may have run (resource lease op_key needs reconciliation)")
            r["usage"].update(model_calls=None, input_tokens=None, output_tokens=None, cached_tokens=None)   # unknown, never the initial zeros
        r.update(state="UNKNOWN", lease=None, blocker={"kind": "uncertain", "reason": "dispatch outcome unknown; never re-dispatched automatically", "op_key": (inv or {}).get("op_key"),
                                                       "lease_rid": (inv or {}).get("lease_rid"), "dead_owner": r.get("lease"), "resource_hold": HOLD_LABEL})
        _note(r, "side owner died mid-request: held UNKNOWN")
    _commit(s, JOB + sid, "side.uncertain", f)
    return {"side_id": sid, "state": "UNKNOWN"}


def _call(s, out_dir, packet, model_id, op_key):   # seam: the one read-only request through the existing gateway
    from . import m2_model as M
    return M.source_call(s, out_dir, packet["messages"], op_key, packet["seed"], packet["limits"]["in"], packet["limits"]["out"],
                         packet["timeout_s"], backend=model_id, category="local_inference", hold_until_completion=True)


def _accounting(s):   # seam: where _call's gateway books its lease (source_call without a stub endpoint: canonical store, fixture=False)
    return None, False


def _wait(s, sid, kind, why):
    _RETRY_AT[sid] = time.monotonic() + RECHECK_S

    def f(r):
        if r["state"] in ("QUEUED", "WAITING_RESOURCE", "RUNNING", "CANCEL_REQUESTED"):
            r.update(state="WAITING_RESOURCE" if r["desired_state"] == "RUNNING" else "CANCELLED", lease=None,
                     blocker={"kind": kind, "reason": str(why)[:400], "since": (r.get("blocker") or {}).get("since") or _now(), "checked_at": _now()})
            r.setdefault("resource_waits", []).append({"kind": kind, "reason": str(why)[:200], "at": _now()})
            del r["resource_waits"][:-20]
    return _commit(s, JOB + sid, "side.resource_wait", f)


def _run(s, sid, boundary):
    from . import disk_admission as DA, m2_model as M, resource_leases as RL
    rec = s.get(JOB + sid)
    pkt, rt = s.read_artifact(rec["packet_ref"]), rec["route"]
    ok, why = _eligible(s, pkt["est_in"], pkt["limits"]["out"], pkt["timeout_s"])
    if not ok:
        if rec["state"] == "QUEUED" or (rec.get("blocker") or {}).get("reason") != why:
            _wait(s, sid, "resource", why)
        else:
            _RETRY_AT[sid] = time.monotonic() + RECHECK_S
        return None
    owner, inv_id, n = "side-" + uuid.uuid4().hex[:8], uuid.uuid4().hex, len(rec["invocations"]) + 1
    op_key = f"{sid}:answer:{n}"

    def claim(r):
        if r["state"] not in ("QUEUED", "WAITING_RESOURCE") or r["desired_state"] != "RUNNING":
            raise _Skip()
        r["generation"] = r.get("generation", 0) + 1
        r["lease"] = {"owner": owner, "pid": os.getpid(), "token": _start_token(os.getpid()), "at": time.time(), "generation": r["generation"]}
        r.update(state="RUNNING", blocker=None)
        r["invocations"].append({"invocation_id": inv_id, "operation_id": r["operation_id"], "op_key": op_key, "state": "DISPATCHED", "boundary": boundary,
                                 "route_id": rt["route_id"], "model_id": rt["model_id"], "route_ref": rt["route_ref"], "packet_ref": r["packet_ref"],
                                 "dispatched_unix": time.time(), "generation": r["generation"]})
        r["timing"].setdefault("first_dispatch_unix", time.time())
    try:   # committed outbox BEFORE the request
        rec = _commit(s, JOB + sid, "side.dispatched", claim)
    except _Skip:
        return None
    fence = {"owner": owner, "generation": rec["lease"]["generation"]}
    out_dir = s.root / "output" / "side" / sid / f"invocation-{n}"
    try:
        disk = DA.reserve(s, f"{sid}:disk:{n}", [{"path": str(out_dir), "bytes": 1 << 20, "kind": "output"}])
    except DA.DiskRefused as e:
        _finish(s, sid, fence, inv_id, "NOT_SENT", note=f"disk admission: {e}", wait=("disk", str(e)))
        return {"side_id": sid, "state": "WAITING_RESOURCE"}
    out_dir.mkdir(parents=True, exist_ok=True)
    t0, res, sent = time.time(), None, True
    try:
        res = _call(s, out_dir, pkt, rt["model_id"], op_key)
    except RL.Refused as e:   # no lease: nothing was sent
        sent = False
        _finish(s, sid, fence, inv_id, "NOT_SENT", note=f"resource gate: {e}", wait=("resource", str(e)))
    except Exception as e:
        # The gateway marks what it knows (lease_sent); otherwise these types are refusals before any request and anything
        # else may have been sent (the gateway then settled 'unknown' and the until-completion lease keeps its slot).
        sent = isinstance(e, M.DispatchedError) or getattr(e, "lease_sent", not isinstance(e, (M.Refused, M.Invalidated, M.CapReached, M.PromptTooLarge, ValueError)))
        note = str(e)[:400] if isinstance(e, M.DispatchedError) else f"{type(e).__name__}: {str(e)[:300]}"
        if sent:
            _finish(s, sid, fence, inv_id, "UNKNOWN", note=note, t0=t0, lease_rid=getattr(e, "lease_rid", None))
        else:
            _finish(s, sid, fence, inv_id, "NOT_SENT", note=note, fail=True, lease_rid=getattr(e, "lease_rid", None))
    else:
        state = "COMPLETED" if res["status"] == "ok" else "UNKNOWN" if res.get("outcome") in ("timeout", "unknown") else "FAILED"
        _finish(s, sid, fence, inv_id, state, res=res, t0=t0)
    finally:
        try:
            DA.release(s, disk["rid"], "ok" if sent else "error")   # this process's own writes have ended either way
        except Exception as e:
            s.record_evidence(sid, "side.disk_release_error", {"rid": disk["rid"], "error": str(e)[:300]})
    return dict(view(s, sid), ran=True)


def _finish(s, sid, fence, inv_id, state, *, res=None, note=None, t0=None, wait=None, fail=False, lease_rid=None):
    now = time.time()
    ref = s.put_artifact({"kind": "side_answer", "side_id": sid, "mode": "generated", "invocation_id": inv_id, "answer": res["content"],
                          "finish": res.get("finish"), "requested_model": res.get("requested_model"), "response_model": res.get("response_model")}) if state == "COMPLETED" else None

    def f(r):
        inv = next(i for i in r["invocations"] if i["invocation_id"] == inv_id)
        inv.update(state=state, completed_unix=now, note=note)
        if lease_rid:
            inv["lease_rid"] = lease_rid   # resource identity survives a raised gateway error
        if res is not None:
            use = res.get("usage") or {}
            inv.update(lease_rid=res.get("lease"), outcome=res.get("outcome"), requested_model=res.get("requested_model"), response_model=res.get("response_model"),
                       provider_request_id=res.get("provider_request_id"), provider="local LM Studio via m2_model.source_call", runtime=res.get("runtime"),
                       cause={"transport_status": res.get("transport_status"), "http_status": res.get("http_status")},
                       usage={"input_tokens": use.get("prompt_tokens"), "output_tokens": use.get("completion_tokens"),
                              "cached_tokens": (use.get("prompt_tokens_details") or {}).get("cached_tokens"), "coverage": "reported" if use else "unknown"},
                       timing=dict(res.get("timing") or {}, side_wall_s=round(now - t0, 3)))
            u = r["usage"]
            if state != "UNKNOWN":
                u["model_calls"] = (u["model_calls"] or 0) + 1 if u["model_calls"] is not None else None
                for k, v in (("input_tokens", use.get("prompt_tokens")), ("output_tokens", use.get("completion_tokens")),
                             ("cached_tokens", (use.get("prompt_tokens_details") or {}).get("cached_tokens"))):
                    u[k] = u[k] + v if isinstance(u[k], int) and isinstance(v, int) else None   # unknown stays unknown
            u["active_s"] = round(u["active_s"] + (res.get("active_s") or 0), 3)
        if state == "UNKNOWN":   # a send without positive completion: usage is unknown, the accounting lease keeps its slot
            r["usage"].update(model_calls=None, input_tokens=None, output_tokens=None, cached_tokens=None)
            inv["usage"] = {"input_tokens": None, "output_tokens": None, "cached_tokens": None, "coverage": "unknown"}
            inv["resource_hold"] = HOLD_LABEL
        r["lease"] = None
        cancelled = r["desired_state"] == "CANCELLED"
        if state == "COMPLETED" and not cancelled:
            r.update(state="ANSWERED", blocker=None, result={"answer_ref": ref, "answer_sha256": ref[10:74], "mode": "generated", "invocation_id": inv_id,
                                                              "route_id": inv["route_id"], "completed_at": _now()})
            r["timing"].update(first_response_unix=now, completed_unix=now, first_response_note="non-streaming request: first useful response = completion")
        elif state == "COMPLETED":   # positive completion after a boundary-emulated cancel: late evidence only
            inv.update(late=True, late_result_ref=ref)
            r["state"] = "CANCELLED"
            r.setdefault("cancel", {}).update(result_discarded_at=_now(), completion="positive: the request returned after cancel; its resources settled")
        elif state == "UNKNOWN":
            r.update(state="UNKNOWN", blocker={"kind": "uncertain", "reason": note or "request outcome unknown", "op_key": inv["op_key"],
                                               "lease_rid": inv.get("lease_rid"), "resource_hold": HOLD_LABEL})
            if cancelled:
                r.setdefault("cancel", {}).update(completion="unknown: hold retained until positive completion or reconciliation")
        elif state == "NOT_SENT" and wait and not cancelled:
            _RETRY_AT[sid] = time.monotonic() + RECHECK_S
            r.update(state="WAITING_RESOURCE", blocker={"kind": wait[0], "reason": wait[1][:400], "since": _now()})
            r.setdefault("resource_waits", []).append({"kind": wait[0], "reason": wait[1][:200], "at": _now()})
            del r["resource_waits"][:-20]
        elif cancelled:
            r["state"] = "CANCELLED"
            r.setdefault("cancel", {}).update(completion="not sent" if state == "NOT_SENT" else "provider returned an error")
        else:
            r.update(state="FAILED", blocker={"kind": "model", "reason": note or f"request ended {(res or {}).get('outcome')}"})
        _note(r, f"side invocation {inv_id[:8]} {state}")
    try:
        _commit(s, JOB + sid, "side.invocation_" + state.lower(), f, fence=fence)
    except Fenced as e:   # a newer owner holds the child: keep this late result as evidence only
        s.record_evidence(sid, "side.stale_result", {"invocation_id": inv_id, "state": state, "answer_ref": ref, "error": str(e)[:300]})


def cancel(root, sid, *, intent_id=None, reason=None, expected_revision=None, address=None):
    """Child-only cancel; the parent is never touched. expected_revision/address are checked in the same commit."""
    intent_id = intent_id or "ctl-" + uuid.uuid4().hex[:12]

    def go(s):
        rec = s.get(JOB + sid)
        if rec is None or rec.get("kind") != KIND:
            raise KeyError(sid)
        if any(c["intent_id"] == intent_id for c in rec["controls"]):
            return view(s, sid)

        def f(r):
            if expected_revision is not None and expected_revision != r.get("requirement_revision", 1):
                raise Stale(f"side child is at revision {r.get('requirement_revision', 1)}, the cancel expected {expected_revision}")
            check_address(r, address)
            if any(c["intent_id"] == intent_id for c in r["controls"]):
                raise ValueError(f"cancel intent {intent_id} is already committed; not applied twice")
            if r["state"] in DONE:
                raise ValueError(f"side child is already {r['state']}")
            cur = (r["invocations"] or [{}])[-1]
            ctl = {"intent_id": intent_id, "kind": "cancel", "reason": reason, "requested_at": _now(), "state_at_request": r["state"]}
            r["desired_state"] = "CANCELLED"
            if r["state"] in ("RUNNING", "CANCEL_REQUESTED", "UNKNOWN") and r.get("cancel"):
                # a repeated cancel of an in-flight/held call: the first request stands; lease, state and hold are untouched
                r["cancel"].setdefault("repeated", []).append({"intent_id": intent_id, "requested_at": _now()})
            elif r["state"] in ("RUNNING", "CANCEL_REQUESTED"):
                r["state"] = "CANCEL_REQUESTED"
                r["cancel"] = {"mode": "boundary_emulated", "remote_abort": "unsupported", "label": CANCEL_LABEL, "requested_at": _now(),
                               "intent_id": intent_id, "invocation_id": cur.get("invocation_id"), "completion": "pending: request in flight; hold retained"}
            elif r["state"] == "UNKNOWN":
                r["cancel"] = {"mode": "recorded", "intent_id": intent_id, "requested_at": _now(), "completion": "unknown: hold retained until positive completion or reconciliation"}
            else:
                r.update(state="CANCELLED", lease=None, cancel={"mode": "before_dispatch", "intent_id": intent_id, "requested_at": _now(), "acknowledged_at": _now()})
            ctl["status"] = r["state"]
            r["controls"].append(ctl)
            _note(r, f"operator cancel {intent_id}")
        _commit(s, JOB + sid, "side.control.cancel", f)
        return view(s, sid)
    return _with(root, go)


def reconcile_hold(root, sid, *, authority):
    """Operator: reconcile only an already settled lease or a positively dead owner with no reservation.
    Unknown sends stay held without invocation-bound terminal evidence. The child never gains an answer."""
    from . import resource_leases as RL

    def go(s):
        rec = s.get(JOB + sid)
        if rec is None or rec.get("kind") != KIND:
            raise KeyError(sid)
        if rec["state"] != "UNKNOWN":
            raise ValueError(f"side child is {rec['state']}; only an UNKNOWN child is reconciled")
        inv = rec["invocations"][-1]
        acct, fx = _accounting(s)
        rid = inv.get("lease_rid") or (RL.operation(acct, inv["op_key"], fixture=fx) or {}).get("rid")
        if rid is None:
            from .body_jobs import identity_state
            if identity_state((rec.get("blocker") or {}).get("dead_owner")) != "dead":
                raise RL.Refused("no reservation is not completion proof while the dispatch owner may still be alive")
            proof = {"kind": "no_reservation", "op_key": inv["op_key"], "detail": "no lease exists for this op_key in the gateway's accounting store: nothing was sent"}
        else:
            lease = RL.reconcile_occupancy(acct, rid, authority=authority)   # UNKNOWN raises RL.Refused: hold retained
            proof = {"kind": "lease_settled", "lease_rid": lease["rid"], "outcome": lease.get("outcome"), "completion_evidence": lease.get("completion_evidence")}
        ref = s.put_artifact(dict(proof, side_id=sid, invocation_id=inv["invocation_id"], authority=authority, at=_now()))

        def f(r):
            if r["state"] != "UNKNOWN":
                raise ValueError(f"side child changed to {r['state']} during reconciliation")
            last = r["invocations"][-1]
            if last["invocation_id"] != inv["invocation_id"]:
                raise ValueError("side invocation changed during reconciliation")
            if proof["kind"] == "no_reservation" and RL.operation(acct, inv["op_key"], fixture=fx, reconcile=False) is not None:
                raise RL.Refused("a reservation appeared during reconciliation; retain the unknown hold")
            last.update(reconciled={"ref": ref, "kind": proof["kind"], "at": _now()}, **({"lease_rid": proof["lease_rid"]} if "lease_rid" in proof else {}))
            cancelled = r["desired_state"] == "CANCELLED"
            r.update(state="CANCELLED" if cancelled else "FAILED", lease=None,
                     blocker=None if cancelled else {"kind": "reconciled", "reason": "outcome was unknown; hold reconciled, no answer is available", "ref": ref})
            if cancelled:
                r.setdefault("cancel", {}).update(completion=f"reconciled ({proof['kind']}); no result was kept")
            _note(r, f"UNKNOWN invocation reconciled by {authority} ({proof['kind']})")
        _commit(s, JOB + sid, "side.reconciled", f, evidence_ref=ref)
        return view(s, sid)
    return _with(root, go)


def view(s, sid):
    r = s.get(JOB + sid)
    if r is None or r.get("kind") != KIND:
        raise KeyError(sid)
    out = {k: r.get(k) for k in ("job_id", "kind", "state", "desired_state", "parent", "evidence", "scope", "route", "operation_id", "invocations",
                                  "result", "cancel", "controls", "promotions", "usage", "timing", "blocker", "event_cursor", "requirement_revision", "resource_waits")}
    out["question"] = s.read_artifact(r["question_ref"])["question"]
    out["context"] = s.read_artifact(r["context_ref"])["context"]
    if r.get("result"):
        out["answer"] = s.read_artifact(r["result"]["answer_ref"])
    return out


def pending(root):
    def go(s):
        rows = []
        for sid in s.get(INDEX, []):
            if is_side(sid) and (r := s.get(JOB + sid)) and r["state"] in OPEN + HELD:
                rows.append({"task_id": sid, "id": sid, "kind": KIND, "state": r["state"], "desired_state": r["desired_state"],
                             "parent_task_id": r["parent"]["task_id"], "parent_revision": r["parent"]["requirement_revision"],
                             "route_id": (r.get("route") or {}).get("route_id"), "blocker": r.get("blocker"), "created_at": r["created_at"]})
        return rows
    return _with(root, go)


# ---------------------------------------------------------------- parent amendments, evidence, promotion
def _amend(s, r, text, by, intent_id, expected, source=None):
    rev = r.get("requirement_revision", 1) + 1
    r.setdefault("amendments", []).append({"revision": rev, "note_ref": s.put_artifact({"note": text, "by": by}), "by": by, "at": _now(),
                                           "intent_id": intent_id, "expected_revision": expected, **({"source": source} if source else {})})
    r["requirement_revision"] = rev
    _note(r, f"requirement amended to revision {rev} by {by} (intent {intent_id})")


def _attach(r, items, intent_id, rev, side_id=None, note=None):
    for e in items:
        r.setdefault("attached_evidence", []).append({"ref": e["ref"], "sha256": e["sha256"], "kind": e.get("kind", "store"), "path": e.get("path"),
                                                      "intent_id": intent_id, "side_id": side_id, "parent_revision": rev, "note": (note or "")[:500], "at": _now()})


def current(rec):
    """The addressable current turn: running attempt/operation/invocation (all None when nothing is executing).
    turn == attempt == attempt number (work order: attempts on the running step; source: step tries; side: invocations)."""
    steps = rec.get("steps")
    none = {"step": None, "attempt": None, "turn": None, "operation_id": None, "invocation_id": None}
    if rec.get("kind") == KIND:
        if rec.get("state") not in ("RUNNING", "CANCEL_REQUESTED") or not rec.get("invocations"):
            return dict(none, operation_id=rec.get("operation_id"))
        n = len(rec["invocations"])
        return {"step": "answer", "attempt": n, "turn": n, "operation_id": rec["operation_id"], "invocation_id": rec["invocations"][-1]["invocation_id"]}
    if isinstance(steps, dict):
        for name, st in steps.items():
            if st.get("state") == "STARTED":
                inv = (st.get("invocations") or [{}])[-1]
                return {"step": name, "attempt": st.get("tries"), "turn": st.get("tries"), "operation_id": st.get("operation_id"), "invocation_id": inv.get("invocation_id")}
    elif isinstance(steps, list):
        for i, st in enumerate(steps):
            a = (st.get("attempts") or [None])[-1]
            if a and a.get("state") == "RUNNING":
                n = len(st["attempts"])
                return {"step": i + 1, "attempt": n, "turn": n, "operation_id": a.get("operation_id"), "invocation_id": a.get("invocation_id")}
    return none


ADDRESS = ("attempt", "turn", "operation_id", "invocation_id")


def check_address(rec, address):
    """Every supplied addressed field must name the record's current turn; otherwise Stale and nothing changes."""
    cur = current(rec)
    for k in ADDRESS:
        if (address or {}).get(k) is not None and address[k] != cur[k]:
            raise Stale(f"{k} {address[k]!r} is not the current {k} ({cur[k]!r})")
    return cur


def steer(root, task_id, text, *, expected_revision, intent_id, evidence=None, address=None, by="operator"):
    """Immutable amendment against the expected revision; optional parent-owned evidence is attached in the same commit."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000:
        raise ValueError("a steer needs 1..2000 characters of text")
    if type(expected_revision) is not int or not intent_id:
        raise ValueError("steer requires expected_revision and intent_id")
    key = parent_key(task_id)
    payload = {"kind": "steer", "task_id": task_id, "text": text, "expected_revision": expected_revision, "evidence": evidence, "address": address}

    def go(s):
        with O._txn(s):
            dup = _dedup(s, intent_id, payload)
            if dup:
                return dict(dup["result"], duplicate=True)
            par = s.get(key)
            if par is None:
                raise KeyError(task_id)
            cur = par.get("requirement_revision", 1)
            if cur != expected_revision:
                raise Stale(f"task is at revision {cur}, the steer expected {expected_revision}")
            check_address(par, address)
            if _terminal(par):
                raise ValueError(f"task is {par['state']}; a steer cannot change a finished task")
            ev = select_evidence(s, par, evidence) if evidence else []

            def f(r):
                _amend(s, r, text, by, intent_id, expected_revision)
                _attach(r, ev, intent_id, r["requirement_revision"])
            rec = s.commit_in_txn(key, fence=None, event_id="steer:" + intent_id, event_type="task.steered", mutate=f)["record"]
            out = {"task_id": task_id, "requirement_revision": rec["requirement_revision"], "event_cursor": rec["event_cursor"], "intent_id": intent_id}
            _remember_intent(s, intent_id, payload, out)
            return out
    try:
        return _with(root, go)
    except Stale as e:
        _with(root, lambda s: s.record_evidence(task_id, "task.intent_stale", {"kind": "steer", "intent_id": intent_id, "reason": str(e)}))
        raise


def promote(root, *, side_id, task_id, expected_revision, result, intent_id, mode="attach_evidence", note=None, reconcile=None, by="operator"):
    """One transaction: check the destination's current revision, the child's lineage and result identity
    (result = {ref, sha256} of its answer) and the explicit intent ID; record parent and child typed events together.
    mode attach_evidence leaves the requirement revision (and any healthy Body) alone; mode steer amends it with the
    selected answer. A parent that moved since the child's snapshot needs reconcile={against_revision, note}."""
    if mode not in ("attach_evidence", "steer"):
        raise ValueError("promotion mode must be attach_evidence or steer")
    if type(expected_revision) is not int or not intent_id or not isinstance(result, dict):
        raise ValueError("promote requires expected_revision, intent_id and the child result {ref, sha256}")
    key = parent_key(task_id)
    payload = {"kind": "promote", "side_id": side_id, "task_id": task_id, "expected_revision": expected_revision, "result": result,
               "mode": mode, "note": note, "reconcile": reconcile}

    def go(s):
        with O._txn(s):
            dup = _dedup(s, intent_id, payload)
            if dup:
                return dict(dup["result"], duplicate=True)
            par, child = s.get(key), s.get(JOB + side_id)
            if par is None or child is None or child.get("kind") != KIND:
                raise KeyError(task_id if par is None else side_id)
            if child["parent"]["task_id"] != task_id:
                raise ValueError(f"side child {side_id} belongs to {child['parent']['task_id']}, not {task_id}")
            res = child.get("result") or {}
            if child["state"] != "ANSWERED" or result.get("ref") != res.get("answer_ref") or result.get("sha256") != res.get("answer_sha256"):
                raise Stale("the named result is not this child's current answer (state, ref or sha256 differs)")
            prior = next((p for p in child.get("promotions", []) if p["task_id"] == task_id), None)
            if prior:
                raise ValueError(f"this side result was already promoted to {task_id} by {prior['intent_id']}; evidence merges once")
            cur, snap_rev = par.get("requirement_revision", 1), child["parent"]["requirement_revision"]
            if cur != expected_revision:
                raise Stale(f"destination is at revision {cur}, the promotion expected {expected_revision}")
            if snap_rev != cur and not (isinstance(reconcile, dict) and reconcile.get("against_revision") == cur and str(reconcile.get("note") or "").strip()):
                raise Stale(f"destination moved from revision {snap_rev} (side snapshot) to {cur}; explicit reconcile={{against_revision: {cur}, note}} is required")
            if _terminal(par):
                raise ValueError(f"destination is {par['state']}; nothing to promote into")
            ev = [{"ref": res["answer_ref"], "sha256": res["answer_sha256"]}]
            promo = {"intent_id": intent_id, "mode": mode, "task_id": task_id, "side_id": side_id, "result": ev[0], "by": by, "at": _now(),
                     "destination_revision_before": cur, "snapshot_revision": snap_rev, "reconcile": reconcile if snap_rev != cur else None}

            def fp(r):
                if mode == "steer":
                    ans = s.read_artifact(res["answer_ref"])
                    text = ((note.strip() + "\n") if note else "") + "Promoted side finding: " + str(ans.get("answer") or _json(ans.get("facts")))[:1800]
                    _amend(s, r, text, by, intent_id, expected_revision, source={"side_id": side_id, "answer_ref": res["answer_ref"]})
                _attach(r, ev, intent_id, r.get("requirement_revision", 1), side_id=side_id, note=note)
                promo["destination_revision_after"] = r.get("requirement_revision", 1)
            ref = s.put_artifact(dict(promo, destination_revision_after=cur + (mode == "steer")))
            prec = s.commit_in_txn(key, fence=None, event_id=f"promote:{intent_id}:parent", event_type="task.promoted." + mode, mutate=fp, evidence_ref=ref)["record"]
            crec = s.commit_in_txn(JOB + side_id, fence=None, event_id=f"promote:{intent_id}:child", event_type="side.promoted",
                                   mutate=lambda r: (r.setdefault("promotions", []).append(dict(promo, receipt_ref=ref)), _note(r, f"promoted to {task_id} ({mode})")),
                                   evidence_ref=ref)["record"]
            out = {"promotion_ref": ref, "task_id": task_id, "side_id": side_id, "mode": mode, "requirement_revision": prec["requirement_revision"],
                   "parent_event_cursor": prec["event_cursor"], "child_event_cursor": crec["event_cursor"], "intent_id": intent_id}
            _remember_intent(s, intent_id, payload, out)
            return out
    try:
        return _with(root, go)
    except (Stale, ValueError) as e:
        if not str(e).startswith("intent_id"):
            _with(root, lambda s: s.record_evidence(task_id, "task.promotion_rejected", {"intent_id": intent_id, "side_id": side_id, "reason": str(e)[:400]}))
        raise


def dispatch_inputs(s, rec, *, excerpt=0, complete=None):
    """What a parent dispatch may carry from operator intent: accepted amendment text and deliberately attached evidence.
    Ordinary side questions/answers are never read here. complete (default: the task has a P05 context) carries EVERY
    amendment whole and every attached item; the legacy bounded window (last three / four) remains for other paths."""
    out = {}
    full = bool(rec.get("context")) if complete is None else complete
    am = [a for a in rec.get("amendments") or [] if a.get("note_ref")]
    if am:
        out["amendments"] = [{"revision": a["revision"], "note_ref": a["note_ref"],
                              "note": str(s.read_artifact(a["note_ref"]).get("note", "")) if full else str(s.read_artifact(a["note_ref"]).get("note", ""))[:2000 if a is am[-1] else 1000]}
                             for a in (am if full else am[-3:])]
    ev = rec.get("attached_evidence") or []
    if ev:
        out["attached_evidence"] = [dict({"ref": e["ref"], "sha256": e["sha256"], "path": e.get("path") or str(s.root / e["ref"])},
                                         **({"excerpt": _excerpt(s, e, excerpt)} if excerpt else {})) for e in (ev if full else ev[-4:])]
    return out


def dispatch_basis(rec):
    """Identity of the operator inputs a packet was built from (a change rebuilds a not-yet-proposed source packet).
    A task with a P05 context also binds its context revision (route/configuration amendments); records without one keep
    the original two-field shape so in-flight packets stay valid."""
    out = {"requirement_revision": rec.get("requirement_revision", 1), "attached": len(rec.get("attached_evidence") or [])}
    if rec.get("context"): out["context_revision"] = rec["context"].get("revision", 0)
    return out
