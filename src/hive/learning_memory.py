"""PA-04 / A2: delta-only memory consolidation over the existing HIVE Store, plus the F4 engineering fixture.

Additive layer. Reuses Store kv + immutable artifacts (put_artifact/read_artifact), commit_in_txn (typed event + duplicate
delivery) and check_fence. No new database, scheduler or active-pointer authority: the memory is a hash-chained log of
delta ops (ADD / UPDATE / MERGE / RETIRE) whose record artifacts are immutable. The only mutable thing is the tiny
`memory/delta/tip` pointer ({seq, tip_ref}); the current state is a fold of the chain. `superseded_by` is derived from
op links, so an old record is never rewritten. Snapshot = a marker op; rollback = a restore op, so lineage is never erased.

Everything here is synthetic-engineering scope: F4 results say nothing about general learning or LongMemEval.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date as _date, timedelta
from time import perf_counter

from .storage import Fenced, Store, check_fence

SCHEMA_REC, SCHEMA_OP, SCHEMA_EP = "hive-memory-record-v1", "hive-memory-delta-op-v1", "hive-memory-episode-v1"
TIP, JOB = "memory/delta/tip", "memory-delta"
ORIGINS = ("observed", "derived", "synthetic")
EPISODE_ORIGINS = ("observed", "replayed", "simulated", "counterfactual")
SYNTH_EPISODE = ("simulated", "counterfactual")
OPS = ("ADD", "UPDATE", "MERGE", "RETIRE")
_RANK = {"observed": 0, "derived": 1, "synthetic": 2}
_RKEYS = {"schema", "fact_id", "key", "statement", "value", "valid_from", "superseded_by", "source_episode_ids",
          "origin", "last_verified", "supersedes", "merged_from"}
_OKEYS = {"schema", "seq", "prev", "op_id", "pass_id", "kind", "record_ref", "targets", "at", "source_episode_ids",
          "reason", "restore_seq", "snapshot_id", "ts"}
_SHAPE = {"ADD": {"op", "record"}, "UPDATE": {"op", "record", "target"}, "MERGE": {"op", "record", "targets"},
          "RETIRE": {"op", "target", "at", "source_episode_ids", "reason"}}


class MemoryDeltaError(ValueError):
    """A delta, record, evidence ref or query was malformed or refused."""


class MemoryIntegrityError(MemoryDeltaError):
    """Stored memory failed a hash, chain or replay check (tampering or corruption). Reads fail closed."""


# ---------------------------------------------------------------- small helpers
def _sha(value):
    try:
        data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise MemoryDeltaError(f"value is not canonical JSON: {exc}") from None
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _day(value, what):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise MemoryDeltaError(f"{what} must be an ISO date YYYY-MM-DD")
    try:
        _date.fromisoformat(value)
    except ValueError:
        raise MemoryDeltaError(f"{what} is not a real date") from None
    return value


def _read(store, ref):
    """Store.read_artifact (parsed dict, digest-verified) with the failure split into missing vs integrity."""
    try:
        return store.read_artifact(ref)
    except FileNotFoundError:
        raise MemoryDeltaError(f"missing artifact {ref!r}") from None
    except json.JSONDecodeError as exc:
        raise MemoryIntegrityError(f"artifact {ref!r} is not valid JSON: {exc}") from None
    except ValueError as exc:
        cls = MemoryDeltaError if "invalid artifact reference" in str(exc) else MemoryIntegrityError
        raise cls(f"artifact {ref!r}: {exc}") from None
    except OSError as exc:
        raise MemoryDeltaError(f"artifact {ref!r} unreadable: {exc}") from None


# ---------------------------------------------------------------- evidence and records
def put_episode(store, *, episode_id, date, text, origin="observed", claims=()):
    """Write one immutable source episode (the evidence a memory record must cite). Returns its artifact ref.
    claims: [{key, value, statement?, retract?}] - the structured facts a deterministic consolidator may extract."""
    if origin not in EPISODE_ORIGINS or not isinstance(episode_id, str) or not episode_id or not isinstance(text, str):
        raise MemoryDeltaError("episode needs episode_id, text and origin in " + "/".join(EPISODE_ORIGINS))
    out = []
    for c in claims:
        item = {"key": c["key"], "value": c["value"]}
        if c.get("statement"):
            item["statement"] = c["statement"]
        if c.get("retract"):
            item["retract"] = True
        out.append(item)
    ep = {"schema": SCHEMA_EP, "episode_id": episode_id, "date": _day(date, "date"), "text": text, "origin": origin, "claims": out}
    _sha(ep)   # canonical-JSON check (NaN etc.) as MemoryDeltaError
    return store.put_artifact(ep)


def _episode(store, ref):
    ep = _read(store, ref)
    if not isinstance(ep, dict) or ep.get("schema") != SCHEMA_EP or ep.get("origin") not in EPISODE_ORIGINS:
        raise MemoryDeltaError(f"evidence ref {ref!r} is not an episode artifact")
    return ep


def make_record(*, key, statement, value, valid_from, source_episode_ids, origin="observed", last_verified=None,
                fact_id=None, supersedes=None, merged_from=()):
    rec = {"schema": SCHEMA_REC, "key": key, "statement": statement, "value": value, "valid_from": valid_from,
           "superseded_by": None, "source_episode_ids": list(source_episode_ids), "origin": origin,
           "last_verified": last_verified or valid_from, "supersedes": supersedes, "merged_from": sorted(merged_from)}
    rec["fact_id"] = fact_id or "f-" + _sha([key, value, valid_from, origin])[:12]
    return rec


def add(**rec):
    return {"op": "ADD", "record": make_record(**rec)}


def update(old_fact_id, **rec):
    return {"op": "UPDATE", "target": old_fact_id, "record": make_record(supersedes=old_fact_id, **rec)}


def merge(fact_ids, **rec):
    return {"op": "MERGE", "targets": sorted(fact_ids), "record": make_record(merged_from=fact_ids, **rec)}


def retire(fact_id, *, at, source_episode_ids, reason=""):
    return {"op": "RETIRE", "target": fact_id, "at": at, "source_episode_ids": list(source_episode_ids), "reason": reason}


def _check_evidence(store, ids, origin, what):
    """Every cited episode must exist (digest-checked). Synthetic evidence and synthetic origin must match both ways."""
    if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
        raise MemoryDeltaError(f"{what} needs a non-empty list of unique source_episode_ids")
    synth = [_episode(store, ref)["origin"] in SYNTH_EPISODE for ref in ids]
    if any(synth) and origin != "synthetic":
        raise MemoryDeltaError(f"{what} cites simulated/counterfactual evidence but is origin {origin!r}")
    if origin == "synthetic" and not all(synth):
        raise MemoryDeltaError(f"{what} is synthetic so it may cite only simulated/counterfactual evidence")


def _check_record(store, r):
    if not isinstance(r, dict) or set(r) != _RKEYS or r["schema"] != SCHEMA_REC:
        raise MemoryDeltaError("malformed memory record: wrong or missing fields")
    for k in ("fact_id", "key", "statement"):
        if not isinstance(r[k], str) or not 1 <= len(r[k]) <= 2000:
            raise MemoryDeltaError(f"record {k} must be a 1..2000 character string")
    if isinstance(r["value"], bool) or not isinstance(r["value"], (str, int, float)) or r["value"] == "":
        raise MemoryDeltaError("record value must be a non-empty string or number")
    _day(r["valid_from"], "valid_from")
    _day(r["last_verified"], "last_verified")
    if r["last_verified"] < r["valid_from"]:
        raise MemoryDeltaError("last_verified cannot precede valid_from")
    if r["superseded_by"] is not None:
        raise MemoryDeltaError("superseded_by is derived from ops and must be null in a new record")
    if r["origin"] not in ORIGINS:
        raise MemoryDeltaError("record origin must be observed, derived or synthetic")
    _check_evidence(store, r["source_episode_ids"], r["origin"], "record")


# ---------------------------------------------------------------- the fold (pure; shared by validate and replay)
def _blank():
    return {"records": {}, "links": {}}


def _live(st, fid):
    return fid in st["records"] and not any(st["links"][fid].values())


def _step(st, kind, rec, targets, at):
    R, L = dict(st["records"]), dict(st["links"])
    fid = rec["fact_id"] if rec else None
    if rec is not None:
        if fid in R:
            raise MemoryDeltaError(f"fact_id {fid} already exists")
        if (kind == "UPDATE") == (rec["supersedes"] is None) or (kind == "MERGE") == (not rec["merged_from"]):
            raise MemoryDeltaError(f"{kind} record has inconsistent supersedes/merged_from links")
    if kind == "ADD":
        pass
    elif kind == "UPDATE":
        (old,) = targets
        if not _live(st, old) or R[old]["key"] != rec["key"] or rec["supersedes"] != old:
            raise MemoryDeltaError("UPDATE needs a live record of the same key to supersede")
        if rec["valid_from"] <= R[old]["valid_from"]:
            raise MemoryDeltaError("UPDATE valid_from must be later than the record it supersedes")
        L[old] = dict(L[old], superseded_by=fid)
    elif kind == "MERGE":
        if len(set(targets)) < 2 or not all(_live(st, t) for t in targets) or rec["merged_from"] != sorted(targets):
            raise MemoryDeltaError("MERGE needs two or more distinct live records")
        old = [R[t] for t in targets]
        if any(o["key"] != rec["key"] or _sha(o["value"]) != _sha(rec["value"]) or o["origin"] != rec["origin"] for o in old):
            raise MemoryDeltaError("MERGE only combines records with one key, value and origin (use UPDATE for a changed value)")
        if rec["valid_from"] != min(o["valid_from"] for o in old) or \
                not set().union(*(o["source_episode_ids"] for o in old)) <= set(rec["source_episode_ids"]):
            raise MemoryDeltaError("MERGE keeps the earliest valid_from and every source episode")
        for t in targets:
            L[t] = dict(L[t], merged_into=fid)
    elif kind == "RETIRE":
        (t,) = targets
        if not _live(st, t) or at < R[t]["valid_from"]:
            raise MemoryDeltaError("RETIRE needs a live record and a date not before its valid_from")
        L[t] = dict(L[t], retired_at=at)
    else:
        raise MemoryDeltaError(f"unknown op {kind!r}: consolidation emits only {', '.join(OPS)}")
    if rec is not None:
        R[fid] = rec
        L[fid] = {"superseded_by": None, "retired_at": None, "merged_into": None}
    return {"records": R, "links": L}


def _advance(states, snaps, kind, rec, op):
    i = len(states)
    if kind == "SNAPSHOT":
        sid = op["snapshot_id"]
        if not isinstance(sid, str) or not sid or sid in snaps:
            raise MemoryDeltaError("snapshot id must be a new non-empty string")
        snaps[sid] = i
        return states[-1]
    if kind == "ROLLBACK":
        r = op["restore_seq"]
        if not isinstance(r, int) or isinstance(r, bool) or not 0 <= r < i:
            raise MemoryDeltaError("rollback target seq is outside the existing chain")
        return states[r]
    return _step(states[-1], kind, rec, op["targets"], op["at"])


def _view(st, include_synthetic=True):
    out = []
    for fid, r in sorted(st["records"].items()):
        if r["origin"] == "synthetic" and not include_synthetic:
            continue
        link = st["links"][fid]
        status = ("merged" if link["merged_into"] else "retired" if link["retired_at"]
                  else "superseded" if link["superseded_by"] else "active")
        out.append({**r, "superseded_by": link["superseded_by"] or link["merged_into"], "retired_at": link["retired_at"],
                    "status": status, "observed": r["origin"] == "observed"})
    return out


def _plan(op):
    if not isinstance(op, dict) or op.get("op") not in OPS:
        raise MemoryDeltaError(f"consolidation emits only delta ops {OPS}; got {op.get('op') if isinstance(op, dict) else op!r}")
    kind = op["op"]
    if set(op) != _SHAPE[kind]:
        raise MemoryDeltaError(f"malformed {kind} op: fields {sorted(op)}")
    targets = [op["target"]] if "target" in op else list(op.get("targets", []))
    if not all(isinstance(t, str) and t for t in targets):
        raise MemoryDeltaError("op targets must be fact_id strings")
    retire_ = kind == "RETIRE"
    plan = {"kind": kind, "record": None if retire_ else op["record"], "targets": targets,
            "at": _day(op["at"], "at") if retire_ else None,
            "source_episode_ids": list(op["source_episode_ids"]) if retire_ else [],
            "reason": str(op["reason"]) if retire_ else "", "restore_seq": None, "snapshot_id": None}
    plan["op_id"] = _sha(plan)
    return plan


# ---------------------------------------------------------------- the memory
class DeltaMemory:
    """Delta-op memory over a caller-supplied Store. Open it only on a store you own (Store() mutates)."""

    def __init__(self, store: Store, *, clock=time.time):
        self.store, self._clock, self._c = store, clock, None

    # -- chain load / verify -------------------------------------------------------------------------------
    def _replay(self):
        store, tip = self.store, self.store.get(TIP)
        states, snaps, ops = [_blank()], {}, []
        if tip is None:
            return {"seq": 0, "tip_ref": None, "states": states, "snaps": snaps, "ops": ops}
        if not isinstance(tip, dict) or not isinstance(tip.get("seq"), int):
            raise MemoryIntegrityError("tip record is malformed")
        chain, ref = [], tip.get("tip_ref")
        while ref is not None:
            op = _read(store, ref)
            if not isinstance(op, dict) or set(op) != _OKEYS or op["schema"] != SCHEMA_OP:
                raise MemoryIntegrityError(f"op artifact {ref!r} is malformed")
            chain.append((ref, op))
            ref = op["prev"]
        chain.reverse()
        for i, (ref, op) in enumerate(chain, 1):
            if op["seq"] != i or op["prev"] != (chain[i - 2][0] if i > 1 else None):
                raise MemoryIntegrityError(f"op chain is broken at seq {i}")
            try:
                rec = _read(store, op["record_ref"]) if op["record_ref"] else None
                if rec is not None and (not isinstance(rec, dict) or set(rec) != _RKEYS):
                    raise MemoryIntegrityError(f"record artifact {op['record_ref']!r} is malformed")
                states.append(_advance(states, snaps, op["kind"], rec, op))
            except MemoryIntegrityError:
                raise
            except MemoryDeltaError as exc:
                raise MemoryIntegrityError(f"op {i} does not replay: {exc}") from None
            ops.append({**op, "ref": ref})
        if tip["seq"] != len(chain):
            raise MemoryIntegrityError("tip record seq disagrees with the op chain")
        return {"seq": len(chain), "tip_ref": tip["tip_ref"], "states": states, "snaps": snaps, "ops": ops}

    def _chain(self, fresh=False):
        # ponytail: full replay on every tip change (O(ops) artifact reads); incremental fold if chains reach 10^4 ops
        tip = self.store.get(TIP)
        c = self._c
        if not fresh and c is not None and c["tip_ref"] == (tip or {}).get("tip_ref") and c["seq"] == (tip or {}).get("seq", 0):
            return c
        self._c = self._replay()
        return self._c

    @property
    def seq(self):
        return self._chain()["seq"]

    # -- the one write path ----------------------------------------------------------------------------------
    def apply(self, ops, *, pass_id, expected_seq=None):
        """Apply a delta batch atomically. Whole batch is validated first; any malformed op leaves the store untouched.
        expected_seq: fence on the chain revision (Fenced if another writer moved it). A repeated (pass_id, op) is a
        duplicate delivery: acknowledged, never applied twice. An empty batch writes nothing."""
        if not isinstance(pass_id, str) or not pass_id:
            raise MemoryDeltaError("pass_id is required")
        plans = [_plan(o) for o in ops]
        if not plans:
            return {"seq": self.seq, "applied": [], "duplicates": 0}
        return self._commit(plans, pass_id, expected_seq)

    def _commit(self, plans, pass_id, expected_seq):
        db = self.store.db
        db.execute("BEGIN IMMEDIATE")
        try:
            out = self._commit_locked(plans, pass_id, expected_seq)
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            self._c = None
            raise
        self._c = None
        return out

    def _commit_locked(self, plans, pass_id, expected_seq):
        store = self.store
        check_fence(store.get(TIP) or {}, None if expected_seq is None else {"revision": expected_seq},
                    lambda r: {"revision": r.get("seq", 0)})
        ch = self._chain(fresh=True)
        states, snaps, staged, dups = list(ch["states"]), dict(ch["snaps"]), [], 0
        for p in plans:
            eid = f"mem:{pass_id}:{p['op_id']}"
            if store.get("event/" + eid) is not None:
                dups += 1
                continue
            st, rec = states[-1], p["record"]
            if rec is not None:
                _check_record(store, rec)
            elif p["kind"] == "RETIRE":
                target = st["records"].get(p["targets"][0])
                if target is None:
                    raise MemoryDeltaError("RETIRE target does not exist")
                _check_evidence(store, p["source_episode_ids"], target["origin"], "RETIRE")
            states.append(_advance(states, snaps, p["kind"], rec, p))
            staged.append((eid, p))
        prev, n, applied = ch["tip_ref"], ch["seq"], []
        for eid, p in staged:
            n += 1
            body = {"schema": SCHEMA_OP, "seq": n, "prev": prev, "op_id": p["op_id"], "pass_id": pass_id,
                    "kind": p["kind"], "record_ref": store.put_artifact(p["record"]) if p["record"] else None,
                    "targets": p["targets"], "at": p["at"], "source_episode_ids": p["source_episode_ids"],
                    "reason": p["reason"], "restore_seq": p["restore_seq"], "snapshot_id": p["snapshot_id"],
                    "ts": self._clock()}
            ref = store.put_artifact(body)

            def mutate(rec, n=n, ref=ref):
                rec["seq"], rec["tip_ref"] = n, ref
            store.commit_in_txn(TIP, fence=None, event_id=eid, event_type="memory." + p["kind"].lower(), mutate=mutate,
                                evidence_ref=ref, job_id=JOB, create=True)
            prev = ref
            applied.append({"kind": p["kind"], "seq": n, "fact_id": (p["record"] or {}).get("fact_id") or (p["targets"] or [None])[0]})
        return {"seq": n, "applied": applied, "duplicates": dups}

    # -- snapshots / rollback (markers only; nothing is erased) ----------------------------------------------
    def _marker(self, kind, **extra):
        seq = self.seq
        plan = {"kind": kind, "record": None, "targets": [], "at": None, "source_episode_ids": [], "reason": "",
                "restore_seq": None, "snapshot_id": None, **extra}
        plan["op_id"] = _sha([plan, seq])
        return self._commit([plan], kind.lower(), None)

    def snapshot(self, name=None):
        sid = name or f"snap-{self.seq + 1}"
        self._marker("SNAPSHOT", snapshot_id=sid)
        return sid

    def rollback(self, snapshot_id):
        seq = self._chain()["snaps"].get(snapshot_id)
        if seq is None:
            raise MemoryDeltaError(f"unknown snapshot {snapshot_id!r}")
        return self._marker("ROLLBACK", restore_seq=seq, snapshot_id=snapshot_id)["seq"]

    # -- reads ----------------------------------------------------------------------------------------------
    def records(self, *, include_synthetic=False, status=None):
        out = _view(self._chain()["states"][-1], include_synthetic)
        return [r for r in out if status is None or r["status"] == status]

    def state_digest(self):
        st = self._chain()["states"][-1]
        return _sha([[f, _sha(r), st["links"][f]] for f, r in sorted(st["records"].items())])

    def lineage(self):
        return [{k: o[k] for k in ("seq", "kind", "pass_id", "targets", "record_ref", "snapshot_id", "restore_seq", "ref")}
                for o in self._chain()["ops"]]

    def answer(self, key, at=None, *, include_synthetic=False):
        """Time-valid answer for `key` as of `at` (None = latest), or an explicit abstention with a reason."""
        if at is not None:
            _day(at, "at")
        st = self._chain()["states"][-1]
        recs = [r for r in _view(st, include_synthetic) if r["key"] == key and r["status"] != "merged"]
        gone = lambda r: bool(r["retired_at"]) and (at is None or r["retired_at"] <= at)
        base = {"key": key, "at": at, "value": None, "fact_id": None, "evidence": []}
        if not recs:
            return {**base, "status": "abstain", "reason": "no_memory"}
        asof = [r for r in recs if at is None or r["valid_from"] <= at]
        if not asof:
            return {**base, "status": "abstain", "reason": "not_yet_known"}
        top = max(r["valid_from"] for r in asof)
        live = [r for r in asof if r["valid_from"] == top and not gone(r)]
        if not live:
            return {**base, "status": "abstain", "reason": "retired"}
        best, how = live, "single"
        if len({_sha(r["value"]) for r in live}) > 1:
            lo = min(_RANK[r["origin"]] for r in live)
            best, how = [r for r in live if _RANK[r["origin"]] == lo], "origin_precedence"
            if len({_sha(r["value"]) for r in best}) > 1:
                lv = max(r["last_verified"] for r in best)
                best, how = [r for r in best if r["last_verified"] == lv], "last_verified"
                if len({_sha(r["value"]) for r in best}) > 1:
                    return {**base, "status": "abstain", "reason": "conflict", "candidates": sorted(r["fact_id"] for r in best)}
        r = sorted(best, key=lambda x: x["fact_id"])[0]
        return {**base, "status": "answer", "value": r["value"], "statement": r["statement"], "fact_id": r["fact_id"],
                "origin": r["origin"], "observed": r["observed"], "valid_from": r["valid_from"],
                "last_verified": r["last_verified"], "superseded_by": r["superseded_by"],
                "evidence": list(r["source_episode_ids"]), "resolution": how if how != "single" else "single"}

    def verify(self):
        """Fail-soft integrity report: chain hashes + replay, tip vs typed event log, and live evidence of active records."""
        errors = []
        try:
            ch = self._chain(fresh=True)
        except MemoryDeltaError as exc:
            return {"ok": False, "errors": [str(exc)], "seq": None, "records": None, "active": None}
        active = _view(ch["states"][-1])
        active = [r for r in active if r["status"] == "active"]
        for r in active:
            try:
                _check_evidence(self.store, r["source_episode_ids"], r["origin"], r["fact_id"])
            except MemoryDeltaError as exc:
                errors.append(f"active record {r['fact_id']}: {exc}")
        tip = self.store.get(TIP)
        if tip is not None:
            head = self.store.event_head(JOB)
            last = self.store.events_after(JOB, head - 1, 1) if head else []
            try:
                after = _read(self.store, last[0]["envelope"]["after_ref"]) if last else None
            except MemoryDeltaError as exc:
                after = None
                errors.append(f"event log: {exc}")
            if after is not None and after != {"seq": tip["seq"], "tip_ref": tip["tip_ref"]}:
                errors.append("tip record disagrees with the last typed memory event (tip was moved outside apply)")
        return {"ok": not errors, "errors": errors, "seq": ch["seq"], "records": len(ch["states"][-1]["records"]),
                "active": len(active)}

    # -- consolidation (deterministic extractor over structured claims; no model) ----------------------------
    def _derive(self, st, ep, ref, claim):
        """One claim -> at most one delta op against `st`. Same key/value/date already known => None (no new evidence)."""
        key, value, date = claim["key"], claim["value"], ep["date"]
        origin = "synthetic" if ep["origin"] in SYNTH_EPISODE else "observed"
        same = [r for r in st["records"].values() if r["key"] == key and r["origin"] == origin]
        live = sorted((r for r in same if _live(st, r["fact_id"])), key=lambda r: (r["valid_from"], r["fact_id"]))
        head = live[-1] if live else None
        if claim.get("retract"):
            return retire(head["fact_id"], at=date, source_episode_ids=[ref], reason="retracted") if head and head["valid_from"] <= date else None
        if any(r["valid_from"] == date and _sha(r["value"]) == _sha(value) for r in same):
            return None
        if head is not None and _sha(head["value"]) == _sha(value) and head["valid_from"] <= date:
            return None   # restatement of the current value: no change (ponytail: last_verified is not bumped)
        rec = dict(key=key, statement=claim.get("statement") or f"{key} = {value}", value=value, valid_from=date,
                   source_episode_ids=[ref], origin=origin)
        if head is not None and date > head["valid_from"]:
            return update(head["fact_id"], **rec)
        return add(**rec)   # first sighting, or back-dated/concurrent: time-valid retrieval and conflict rules resolve it

    def consolidate(self, pass_id, episode_refs, *, batch_size=None, _crash_after=None):
        """Read episodes, emit only delta ops for what is new, apply them. Resumable: it re-diffs against committed state, so a
        crash between batches resumes with exactly the remaining deltas. No new evidence => zero ops, zero writes."""
        for attempt in range(3):
            ch = self._chain()
            eps = sorted(((_episode(self.store, r), r) for r in episode_refs), key=lambda e: (e[0]["date"], e[1]))
            sim, ops = ch["states"][-1], []
            for ep, ref in eps:
                for claim in ep["claims"]:
                    op = self._derive(sim, ep, ref, claim)
                    if op is not None:
                        p = _plan(op)
                        sim = _step(sim, p["kind"], p["record"], p["targets"], p["at"])
                        ops.append(op)
            applied, dups, seq, done = [], 0, ch["seq"], 0
            try:
                for i in range(0, len(ops), batch_size or len(ops) or 1):
                    if _crash_after is not None and done >= _crash_after:
                        raise RuntimeError("simulated crash between consolidation batches")
                    res = self.apply(ops[i:i + (batch_size or len(ops))], pass_id=pass_id, expected_seq=seq)
                    applied += res["applied"]
                    dups, seq, done = dups + res["duplicates"], res["seq"], done + 1
            except Fenced:
                if attempt == 2:
                    raise
                continue
            return {"pass_id": pass_id, "emitted": len(ops), "kinds": [o["op"] for o in ops], "applied": len(applied),
                    "duplicates": dups, "seq": seq, "noop": not ops}


# ================================================================ F4 public engineering fixture + M0..M3 harness
F4_ATTRS = {"region": ["us-east", "eu-west", "ap-south", "us-west", "eu-north", "sa-east", "af-south"],
            "owner": ["avery", "blake", "casey", "devon", "emery", "finley", "gray"]}
F4_ENTITIES = 25
F4_SCOPE = ("synthetic F4 engineering fixture, deterministic non-model reader; reports fixture status only, "
            "not general learning, not a LongMemEval reproduction")
# Pre-registered collapse floor, committed before the first run. 175 = 25 'region' facts x 3 versions + 25 'owner' facts x 4.
F4_COLLAPSE_FLOOR = {"records": 175, "active": 50, "answerable_recall": 0.95, "abstention_accuracy": 1.0}
F4_SPEC_SHA256 = "41b68605d677ae0d6281af7388d259c938373843b3e9096b1b8a33972bb4ee72"  # pinned after generation (drift guard only)


def f4_spec():
    """50 facts (25 entities x {region, owner}), each an initial value plus 2 or 3 dated updates; 100 questions in five types."""
    facts = []
    for i in range(F4_ENTITIES):
        for a, (attr, vals) in enumerate(F4_ATTRS.items()):
            idx = i * 2 + a
            versions = []
            for n in range(3 + idx % 2):
                d = _date(2026, 1, 5) + timedelta(days=n * 45 + (idx * 7) % 30)
                versions.append({"date": d.isoformat(), "value": vals[(idx * 5 + n * 3) % len(vals)]})
            facts.append({"key": f"svc-{i + 1:02d}/{attr}", "entity": f"svc-{i + 1:02d}", "attr": attr, "versions": versions})
    qs = []

    def q(kind, keys, at, expected, text):
        qs.append({"qid": f"q{len(qs):03d}", "type": kind, "keys": keys, "at": at, "expected": expected, "text": text})
    for j in range(20):
        f = facts[(j * 7 + 1) % 50]
        q("extraction", [f["key"]], f["versions"][0]["date"], f["versions"][0]["value"],
          f"What was the {f['attr']} of {f['entity']} stated on {f['versions'][0]['date']}?")
    for j in range(20):
        e = j + 1
        r, o = facts[j * 2], facts[j * 2 + 1]
        q("multisession", [r["key"], o["key"]], None, r["versions"][-1]["value"] + "|" + o["versions"][-1]["value"],
          f"Now, what are the region and the owner of svc-{e:02d}?")
    for j in range(20):
        f = facts[(j * 3 + 2) % 50]
        a, b = (_date.fromisoformat(f["versions"][k]["date"]) for k in (1, 2))
        at = (a + (b - a) // 2).isoformat()
        q("temporal", [f["key"]], at, f["versions"][1]["value"], f"What was the {f['attr']} of {f['entity']} on {at}?")
    for j in range(20):
        f = facts[(j * 11 + 5) % 50]
        q("update", [f["key"]], None, f["versions"][-1]["value"], f"What is the current {f['attr']} of {f['entity']}?")
    for j in range(20):
        if j < 10:
            f = facts[j * 5]
            q("abstention", [f["entity"] + "/budget"], None, None, f"What is the budget of {f['entity']}?")
        else:
            f = facts[(j * 9) % 50]
            at = (_date.fromisoformat(f["versions"][0]["date"]) - timedelta(days=1)).isoformat()
            q("abstention", [f["key"]], at, None, f"What was the {f['attr']} of {f['entity']} on {at}?")
    spec = {"facts": facts, "questions": qs}
    spec["sha256"] = _sha({"facts": facts, "questions": qs})
    return spec


def _statement(f, v):
    return f"On {v['date']} the {f['attr']} of {f['entity']} became {v['value']}."


def f4_episodes(store, spec):
    """Write one observed episode per dated version into an OWNED store. Returns the refs."""
    refs = []
    for f in spec["facts"]:
        for n, v in enumerate(f["versions"]):
            refs.append(put_episode(store, episode_id=f"{f['key']}#{n}", date=v["date"], text=_statement(f, v), origin="observed",
                                    claims=[{"key": f["key"], "value": v["value"], "statement": _statement(f, v)}]))
    return refs


def _tok(text):
    return len(text.split())


class _M0:
    name, stored = "M0", {"records": 0, "active": 0}

    def ask(self, key, at, budget):
        return None, ""


class _M1:
    """Unpruned retrieval: every raw statement kept; all statements matching the key are retrieved newest-first."""
    name = "M1"

    def __init__(self, spec):
        self.p = {f["key"]: sorted([(v["date"], _statement(f, v), v["value"]) for v in f["versions"]], reverse=True) for f in spec["facts"]}
        n = sum(len(v) for v in self.p.values())
        self.stored = {"records": n, "active": n}

    def ask(self, key, at, budget):
        ctx, used = [], 0
        for date, text, value in self.p.get(key, []):
            if budget is not None and used + _tok(text) > budget:
                break
            ctx.append((date, text, value))
            used += _tok(text)
        ok = [c for c in ctx if at is None or c[0] <= at]
        return (ok[0][2] if ok else None), " ".join(c[1] for c in ctx)


class _M2:
    """Static summary: one undated sentence per key holding only the latest value; history dropped."""
    name = "M2"

    def __init__(self, spec):
        self.s = {f["key"]: (f"{f['entity']} {f['attr']} is {f['versions'][-1]['value']}", f["versions"][-1]["value"]) for f in spec["facts"]}
        self.stored = {"records": len(self.s), "active": len(self.s)}

    def ask(self, key, at, budget):
        text, value = self.s.get(key, (None, None))
        if text is None or (budget is not None and _tok(text) > budget):
            return None, ""
        return value, text


class _M3:
    """Candidate: DeltaMemory over the owned store; the retrieved context is the one time-valid resolved record."""
    name = "M3"

    def __init__(self, mem):
        self.m = mem
        recs = mem.records()
        self.stored = {"records": len(recs), "active": sum(r["status"] == "active" for r in recs)}

    def ask(self, key, at, budget):
        a = self.m.answer(key, at)
        if a["status"] != "answer" or (budget is not None and _tok(a["statement"]) > budget):
            return None, ""
        return a["value"], a["statement"]


def evaluate(cond, questions, budget=None):
    by, lat, toks, got_all = {}, 0.0, [], []
    for q in questions:
        vals, t = [], 0
        for k in q["keys"]:
            t0 = perf_counter()
            v, ctx = cond.ask(k, q["at"], budget)
            lat += perf_counter() - t0
            t += _tok(ctx)
            vals.append(v)
        got = None if any(v is None for v in vals) else "|".join(vals)
        got_all.append((q, got))
        toks.append(t)
        by.setdefault(q["type"], []).append(got == q["expected"])
    ans = [(q, g) for q, g in got_all if q["expected"] is not None]
    abst = [(q, g) for q, g in got_all if q["expected"] is None]
    return {"condition": cond.name, "budget_tokens": budget, "questions": len(questions),
            "correct": sum(g == q["expected"] for q, g in got_all),
            "by_type": {k: {"correct": sum(v), "total": len(v)} for k, v in sorted(by.items())},
            "answerable_recall": sum(g == q["expected"] for q, g in ans) / len(ans),
            "abstention_accuracy": sum(g is None for q, g in abst) / len(abst),
            "false_answers": sum(g is not None for q, g in abst),
            "wrong_answers": sum(g is not None and g != q["expected"] for q, g in ans),
            "stored": dict(cond.stored), "active_prompt_tokens_mean": sum(toks) / len(toks), "active_prompt_tokens_max": max(toks),
            "retrieval_latency_ms_mean": lat * 1000 / len(questions)}


def _build_m3(root, spec):
    store = Store(root)
    mem = DeltaMemory(store)
    refs = f4_episodes(store, spec)
    mem.consolidate("p00", refs)
    return store, mem, refs


def run_comparison(root, budgets=(None, 10)):
    """M0 none / M1 unpruned / M2 static summary / M3 delta on the same F4 episodes, questions, reader and token budgets.
    root must be an owned, empty directory (a Store is created in it)."""
    spec = f4_spec()
    store, mem, _ = _build_m3(root, spec)
    try:
        conds = [_M0(), _M1(spec), _M2(spec), _M3(mem)]
        return {"scope": F4_SCOPE, "spec_sha256": spec["sha256"], "facts": len(spec["facts"]), "questions": len(spec["questions"]),
                "matched": "same episodes, questions, shared deterministic reader; token budget identical per row; M3 resolves by structured key (oracle query parse) as do M1/M2",
                "model_calls": 0, "actual_usage": None,
                "results": [evaluate(c, spec["questions"], b) for b in budgets for c in conds]}
    finally:
        store.close()


def collapse_test(root, passes=10, floor=F4_COLLAPSE_FLOOR):
    """One initial consolidation, then `passes` consecutive consolidation passes over the same evidence (no new evidence).
    Record count and recall are measured after every pass and compared with the committed floor."""
    spec = f4_spec()
    store = Store(root)
    try:
        mem = DeltaMemory(store)
        refs = f4_episodes(store, spec)
        rows = []

        def measure(p, rep):
            ev = evaluate(_M3(mem), spec["questions"])
            recs = mem.records()
            return {"pass": p, "emitted": rep["emitted"], "seq": mem.seq, "records": len(recs),
                    "active": sum(r["status"] == "active" for r in recs), "answerable_recall": ev["answerable_recall"],
                    "abstention_accuracy": ev["abstention_accuracy"], "digest": mem.state_digest()}
        rows.append(measure(0, mem.consolidate("p00", refs)))
        for p in range(1, passes + 1):
            rows.append(measure(p, mem.consolidate(f"p{p:02d}", refs)))
        ok = all(r["records"] >= floor["records"] and r["active"] >= floor["active"]
                 and r["answerable_recall"] >= floor["answerable_recall"]
                 and r["abstention_accuracy"] >= floor["abstention_accuracy"] for r in rows)
        return {"scope": F4_SCOPE, "floor": dict(floor), "passes": passes, "rows": rows, "floor_met": ok,
                "unchanged_after_first": len({r["digest"] for r in rows}) == 1 and len({r["seq"] for r in rows}) == 1}
    finally:
        store.close()


def rewrite_control(passes=10, floor=F4_COLLAPSE_FLOOR):
    """Negative control: a whole-store rewrite (re-summarise from the latest values each pass, as monolithic rewriting does).
    It must violate the same floor, proving the collapse test can fail."""
    spec = f4_spec()
    rows = []
    for p in range(1, passes + 1):
        cond = _M2(spec)   # the rewritten store keeps only the compact summary
        ev = evaluate(cond, spec["questions"])
        rows.append({"pass": p, "records": ev["stored"]["records"], "answerable_recall": ev["answerable_recall"]})
    return {"rows": rows, "floor_met": all(r["records"] >= floor["records"] and r["answerable_recall"] >= floor["answerable_recall"] for r in rows)}
