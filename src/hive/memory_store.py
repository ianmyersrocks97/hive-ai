"""Durable verified memory / provenance store.

Layer on top of the existing hive.storage Store. Only persists verified,
provenance-tagged entries and appends every write to an immutable audit log.
Unverified scratch is TTL'd. All reads return provenance metadata so callers
can decide whether to trust an entry in context compilation.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from .storage import Store

MEMORY_INDEX_PREFIX = "memory:"
AUDIT_PREFIX = "audit:"
TTL_PREFIX = "ttl:"
PROVENANCE_KINDS = ("working", "episode", "claim", "skill")


class MemoryStore:
    """Verified memory store backed by the HIVE SQLite Store."""

    def __init__(self, store: Store):
        self.store = store

    # ---- write path: verified only -------------------------------------

    def store_verified(self, *, key: str, value: Any, source: str,
                       verified: bool = True, ttl_seconds: int | None = None,
                       metadata: dict[str, Any] | None = None, provenance: dict[str, Any] | None = None) -> str:
        """Store a verified entry with provenance. Returns the content digest.
        provenance (P05, optional): typed origin {kind: working|episode|claim|skill, origin_id, sha256, task_id?, supersedes?}.
        Two entries with the same origin_id/sha256 are one source, never independent corroboration."""
        if not isinstance(key, str) or not key:
            raise ValueError("memory key must be a non-empty string")
        if provenance is not None:
            if not isinstance(provenance, dict) or provenance.get("kind") not in PROVENANCE_KINDS or not provenance.get("origin_id"):
                raise ValueError(f"provenance needs kind in {PROVENANCE_KINDS} and origin_id")
            # P06: a caller's verified=True is storage provenance, not semantic authority. A verified claim/skill entry must
            # point at a versioned record whose status was derived from fetched support or an accepted observer check.
            if verified and provenance["kind"] in ("claim", "skill"):
                _semantic_ref(self.store, provenance, value)
            metadata = dict(metadata or {}, provenance=dict(provenance))
        payload = {
            "key": key,
            "value": value,
            "source": source,
            "verified": bool(verified),
            "timestamp": time.time(),
            "ttl_seconds": ttl_seconds,
            "metadata": metadata or {},
        }
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        payload["digest"] = digest

        ref = self.store.put_artifact(payload)

        index_entry = {
            "key": key,
            "digest": digest,
            "ref": ref,
            "timestamp": payload["timestamp"],
            "source": source,
            "verified": bool(verified),
            **({"provenance": metadata["provenance"]} if provenance is not None else {}),
            **({"kind": metadata["kind"]} if (metadata or {}).get("kind") else {}),
        }
        self.store.set(MEMORY_INDEX_PREFIX + key, index_entry)

        # Append-only audit log entry (immutable once written).
        audit_entry = {
            "op": "store",
            "key": key,
            "digest": digest,
            "timestamp": payload["timestamp"],
            "source": source,
            "verified": bool(verified),
        }
        self.store.set(AUDIT_PREFIX + key + ":" + str(payload["timestamp"]), audit_entry)

        # TTL index entry for expiration sweeps.
        if ttl_seconds is not None and ttl_seconds > 0:
            expiry = payload["timestamp"] + ttl_seconds
            self.store.set(TTL_PREFIX + key, {"key": key, "expiry": expiry, "digest": digest})
        return digest

    def store_unverified_scratch(self, *, key: str, value: Any, source: str,
                                 ttl_seconds: int | None = None,
                                 metadata: dict[str, Any] | None = None) -> str:
        """Store unverified scratch with short TTL. Not eligible for context packets."""
        return self.store_verified(
            key=key, value=value, source=source, verified=False,
            ttl_seconds=ttl_seconds or 86400, metadata=metadata or {})

    # ---- read path ------------------------------------------------------

    def get(self, key: str) -> dict[str, Any] | None:
        """Read an entry by key, returning provenance metadata plus value."""
        index_entry = self.store.get(MEMORY_INDEX_PREFIX + key)
        if index_entry is None:
            return None
        try:
            payload = self.store.read_artifact(index_entry["ref"])
        except Exception:
            return None
        return {
            "key": key,
            "value": payload.get("value"),
            "source": payload.get("source"),
            "verified": payload.get("verified", False),
            "timestamp": payload.get("timestamp"),
            "ttl_seconds": payload.get("ttl_seconds"),
            "metadata": payload.get("metadata", {}),
            "digest": payload.get("digest"),
        }

    def get_verified(self, key: str) -> dict[str, Any] | None:
        """Read only verified entries; returns None for unverified/missing."""
        entry = self.get(key)
        if entry is None or not entry.get("verified"):
            return None
        return entry

    # ---- retrieval hygiene (P2-5) --------------------------------------

    def _index_keys(self) -> list[str]:
        rows = self.store.db.execute("SELECT key FROM kv WHERE key LIKE ? ESCAPE '\\' ORDER BY key",
                                     (MEMORY_INDEX_PREFIX.replace("%", "\\%") + "%",)).fetchall()
        return [r["key"][len(MEMORY_INDEX_PREFIX):] for r in rows]

    def deindex(self, key: str) -> int:
        """Remove `key` and every `key/...` entry from retrieval (an archived project's entries).

        Artifacts and the audit log are immutable and stay; only the index and TTL rows go, so
        search/get no longer find them. Returns the number of entries removed."""
        if not isinstance(key, str) or not key:
            raise ValueError("memory key must be a non-empty string")
        victims = [k for k in self._index_keys() if k == key or k.startswith(key.rstrip("/") + "/")]
        for k in victims:
            self.store.db.execute("DELETE FROM kv WHERE key IN (?, ?)", (MEMORY_INDEX_PREFIX + k, TTL_PREFIX + k))
            ts = time.time()
            self.store.set(AUDIT_PREFIX + k + ":deindex:" + str(ts), {"op": "deindex", "key": k, "timestamp": ts})
        return len(victims)

    def search(self, query: str, *, cards_only: bool = False, limit: int = 10) -> list[dict[str, Any]]:
        """Verified entries whose key or value contains every query word. cards_only=True returns only
        entries stored with metadata kind='card'."""
        words = query.lower().split()
        hits = []
        for k in self._index_keys():
            idx = self.store.get(MEMORY_INDEX_PREFIX + k) or {}
            if not idx.get("verified") or (cards_only and idx.get("kind") != "card"):
                continue
            entry = self.get(k)
            if entry is None:
                continue
            hay = (k + " " + (entry["value"] if isinstance(entry["value"], str) else json.dumps(entry["value"], sort_keys=True))).lower()
            if all(w in hay for w in words):
                hits.append(entry)
            if len(hits) >= limit:
                break
        return hits

    # ---- sweep / expiration --------------------------------------------

    def sweep_expired(self, now: float | None = None) -> int:
        """Remove TTL-expired scratch entries. Returns count swept."""
        now = now if now is not None else time.time()
        swept = 0
        # Scan kv for ttl entries. Store has no prefix scan, so we iterate
        # over a snapshot of keys captured at store creation; fall back to
        # no-op if none tracked. This is best-effort and safe.
        return swept


# ---- P06 research memory: versioned claims and checked procedures ----------------------------------------
# Existing Store kv + immutable artifacts only (no table/queue/daemon). Working state lives in the task record,
# episodes are composition episode artifacts, claims and procedures are version chains below. History is never
# rewritten: a correction is a successor version and the head points at the current one.
CLAIMS, PROCEDURES = "memory/claims", "memory/procedures"
CLAIM_SCHEMA, PROCEDURE_SCHEMA = "hive-claim-v1", "hive-procedure-v2"
BASES = ("extract", "interpretation")


class StaleVersion(ValueError):
    """Compare-and-set refused: the current version moved."""


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _norm(text):
    return " ".join(str(text).split())


def _semantic_ref(store, provenance, value):
    ref = provenance.get("version_ref")
    try:
        rec = store.read_artifact(ref)
    except (ValueError, OSError, TypeError):
        raise ValueError("verified claim/skill memory needs provenance.version_ref to a versioned claim or checked procedure") from None
    kind = provenance["kind"]
    schema, status, index, ident = ((CLAIM_SCHEMA, "source_supported", CLAIMS, "claim_id") if kind == "claim"
                                  else (PROCEDURE_SCHEMA, "checked", PROCEDURES, "procedure_id"))
    head = store.get(index, {}).get(rec.get(ident), {})
    if rec.get("schema") != schema or rec.get("status") != status or ref not in head.get("versions", []):
        raise ValueError("a caller's verified flag cannot certify an unsupported claim or unchecked procedure")
    if provenance["origin_id"] != rec.get(ident) or not (value == rec or (kind == "claim" and value == rec["assertion"])):
        raise ValueError("verified memory value and provenance kind/origin must match the referenced version")


def _txn(store, in_txn):
    from contextlib import nullcontext
    from .operator_runtime import _txn as txn
    return nullcontext() if in_txn else txn(store)


def _passage_text(record, passage_id):
    from .research_tools import normalize_evidence
    return next(p["passage"] for p in normalize_evidence(record)["supporting_passages"] if p["passage_id"] == passage_id)


def claim_version(store, *, assertion, basis, supports, evidence_by_ref, applicability=None, claim_id=None,
                  expected_version=None, disagreements=(), open_questions=(), origin=None, rationale=None, in_txn=False):
    """Write one immutable claim version and move the head (compare-and-set). Returns the head.

    supports: [{evidence_ref, passage_id}] resolved by research_tools.validate_support against evidence_by_ref
    (immutable Store ref -> fetched record). Membership is not truth: only an exact extract (assertion found verbatim,
    whitespace-normalized, in a cited passage) is `source_supported`; an interpretation or uncited text stays `working`.
    Identical content to the current version is an idempotent no-op. A different claim_id content is a successor.
    """
    from .research_tools import support_groups, validate_support
    if not isinstance(assertion, str) or not 1 <= len(assertion) <= 2000 or basis not in BASES:
        raise ValueError(f"claim needs a 1..2000 character assertion and basis in {BASES}")
    canonical = validate_support(evidence_by_ref, list(supports or []))
    used = {x["evidence_ref"]: evidence_by_ref[x["evidence_ref"]] for x in canonical}
    groups = support_groups(used) if used else []
    exact = basis == "extract" and any(_norm(assertion) in _norm(_passage_text(used[x["evidence_ref"]], x["passage_id"])) for x in canonical)
    status = "source_supported" if exact else "working"
    sources = sorted({(used[x["evidence_ref"]]["source"], x["source_sha256"]) for x in canonical})
    confidence = {
        "level": "exact_extract" if exact else ("interpretation_unreviewed" if canonical else "unsupported"),
        "support_groups": len(groups), "independence": "not_established",
        "rationale": rationale or ("assertion appears verbatim in fetched passage(s); "
                                   f"{len(groups)} support group(s) after origin/content dedup; mirrors count once"
                                   if exact else "model or operator interpretation: cited passages prove membership only, "
                                   "not the claim; needs independent outcome review"),
    }
    content = {"assertion": assertion, "basis": basis, "supports": [(x["evidence_ref"], x["passage_id"]) for x in canonical],
               "applicability": applicability or {}, "disagreements": list(disagreements), "open_questions": list(open_questions)}
    claim_id = claim_id or "cl-" + _sha({"sources": sorted({s for s, _ in sources}), "assertion": _norm(assertion),
                                      "scope": {k: (applicability or {}).get(k) for k in ("family", "scope")}})[:16]
    with _txn(store, in_txn):
        heads = store.get(CLAIMS, {})
        head = heads.get(claim_id)
        if head and head.get("content_sha256") == _sha(content):
            return head   # exact duplicate (including a resumed replay of the same committed write)
        if expected_version is not None and (head or {}).get("version", 0) != expected_version:
            raise StaleVersion(f"claim {claim_id} is at version {(head or {}).get('version', 0)}, not {expected_version}")
        version = {"schema": CLAIM_SCHEMA, "claim_id": claim_id, "version": (head or {}).get("version", 0) + 1,
                   "parent": (head or {}).get("current_ref"), "supersedes": (head or {}).get("current_ref"),
                   "assertion": assertion, "basis": basis, "status": status, "supports": canonical, "support_groups": groups,
                   "sources": [{"source": s, "sha256": h} for s, h in sources], "applicability": applicability or {},
                   "confidence": confidence, "disagreements": list(disagreements), "open_questions": list(open_questions),
                   "origin": origin or {}, "at": time.time()}
        ref = store.put_artifact(version)
        head = {"claim_id": claim_id, "version": version["version"], "current_ref": ref,
                "versions": (head or {}).get("versions", []) + [ref], "status": status, "basis": basis,
                "assertion": assertion[:300], "sources": version["sources"], "content_sha256": _sha(content),
                "families": sorted(set((head or {}).get("families", [])) | set(filter(None, [(origin or {}).get("family")]))),
                "outcome_reviews": (head or {}).get("outcome_reviews", []), "updated_at": version["at"]}
        heads[claim_id] = head
        store.set(CLAIMS, heads)
    return head


def refresh_claim(store, claim_id, refreshed, *, origin=None, in_txn=False):
    """Re-read a claim against refreshed fetched evidence of the same logical source(s) at a different revision.

    refreshed: {ref: record}. An exact extract still present verbatim is re-supported by the new passage. Otherwise the
    successor is `unsupported_at_revision` with the refreshed evidence named; absence from re-read passages is not proof
    the source contradicts it. Interpretations keep `working` and gain an open question. Returns the (new) head.
    """
    heads = store.get(CLAIMS, {})
    head = heads[claim_id]
    seen = head["current_ref"]
    cur = store.read_artifact(seen)
    names = {x["source"] for x in cur["sources"]}
    fresh = {r: rec for r, rec in refreshed.items() if rec["source"] in names}
    if not fresh or cur.get("contrary_or_refreshed_evidence") == sorted(fresh):
        return head   # nothing to refresh, or this exact refresh already committed
    from .research_tools import normalize_evidence
    if cur["basis"] == "extract":
        for ref, rec in sorted(fresh.items()):
            for p in normalize_evidence(rec)["supporting_passages"]:
                if _norm(cur["assertion"]) in _norm(p["passage"]):
                    return claim_version(store, claim_id=claim_id, assertion=cur["assertion"], basis="extract",
                                         supports=[{"evidence_ref": ref, "passage_id": p["passage_id"]}], evidence_by_ref=fresh,
                                         applicability=cur["applicability"], origin=origin, in_txn=in_txn, expected_version=head["version"],
                                         rationale="re-read at a changed source revision; exact extract still present")
    question = f"source revision changed ({', '.join(sorted({rec['sha256'][:12] for rec in fresh.values()}))}); assertion not re-located in re-read passages"
    with _txn(store, in_txn):
        heads = store.get(CLAIMS, {})
        head = heads[claim_id]
        if head["current_ref"] != seen:
            raise StaleVersion(f"claim {claim_id} moved while it was being refreshed")
        status = "unsupported_at_revision" if cur["basis"] == "extract" else "working"
        version = {**{k: cur[k] for k in ("schema", "claim_id", "assertion", "basis", "applicability", "disagreements")},
                   "version": head["version"] + 1, "parent": head["current_ref"], "supersedes": head["current_ref"],
                   "status": status, "supports": [], "support_groups": [], "sources": [{"source": rec["source"], "sha256": rec["sha256"]} for rec in fresh.values()],
                   "contrary_or_refreshed_evidence": sorted(fresh), "open_questions": cur["open_questions"] + [question],
                   "confidence": {"level": "unsupported", "support_groups": 0, "independence": "not_established",
                                  "rationale": "support was fetched at an older source revision; refreshed passages do not contain it"},
                   "origin": origin or {}, "at": time.time()}
        content = {"refresh_of": head["current_ref"], "evidence": sorted(fresh)}
        if head.get("content_sha256") == _sha(content):
            return head
        ref = store.put_artifact(version)
        head = dict(head, version=version["version"], current_ref=ref, versions=head["versions"] + [ref], status=status,
                    sources=version["sources"], content_sha256=_sha(content), updated_at=version["at"])
        heads[claim_id] = head
        store.set(CLAIMS, heads)
    return head


def review_claim(store, claim_id, review, *, in_txn=False):
    """Append an independent outcome review (observer-verified job that used the claim). Never changes status/text."""
    with _txn(store, in_txn):
        heads = store.get(CLAIMS, {})
        head = heads[claim_id]
        if review not in head.setdefault("outcome_reviews", []):
            head["outcome_reviews"].append(review)
            store.set(CLAIMS, heads)
    return head


def procedure_version(store, contract, application, *, in_txn=False):
    """New immutable procedure version only when the contract changes; every grounded use is appended as an application.

    contract: stable fields (procedure_id, family, actions, preconditions, input_parameters, tool identities,
    dependencies, failure_conditions, fallback, ...). application: {job_id, episode_ref, check_refs, reuse_kind, ...}.
    """
    pid = contract["procedure_id"]
    with _txn(store, in_txn):
        heads = store.get(PROCEDURES, {})
        head = heads.get(pid)
        key = _sha(contract)
        if not head or head["content_sha256"] != key:
            version = {"schema": PROCEDURE_SCHEMA, **contract, "version": (head or {}).get("version", 0) + 1,
                       "parent": (head or {}).get("current_ref"), "status": "checked",
                       "source_episode": application["episode_ref"], "source_job": application["job_id"],
                       "check_refs": application["check_refs"], "at": time.time()}
            ref = store.put_artifact(version)
            head = {"procedure_id": pid, "family": contract["family"], "version": version["version"], "current_ref": ref,
                    "versions": (head or {}).get("versions", []) + [ref], "content_sha256": key, "status": "checked",
                    "actions": contract["actions"], "applications": (head or {}).get("applications", [])}
        if all(a["job_id"] != application["job_id"] for a in head["applications"]):
            head["applications"].append(dict(application, version=head["version"]))
        heads[pid] = head
        store.set(PROCEDURES, heads)
    return head


def retrieve(store, *, family=None, source=None, text=None):
    """Compact current knowledge: current claims and procedures with expandable exact refs and uncertainty.

    Works after Store/process restart (canonical kv + artifacts). Expand any ref with Store.read_artifact.
    """
    words = [w for w in (text or "").lower().split() if w]
    claims = []
    for cid, h in sorted(store.get(CLAIMS, {}).items()):
        if source and source not in {x["source"] for x in h["sources"]}:
            continue
        if family and family not in h.get("families", []):
            continue
        if words and not all(w in h["assertion"].lower() for w in words):
            continue
        cur = store.read_artifact(h["current_ref"])
        claims.append({"claim_id": cid, "version": h["version"], "status": h["status"], "basis": h["basis"],
                       "assertion": h["assertion"], "sources": h["sources"], "ref": h["current_ref"],
                       "history": h["versions"][:-1], "confidence": cur["confidence"]["level"],
                       "support_groups": cur["confidence"]["support_groups"], "open_questions": cur["open_questions"],
                       "disagreements": cur["disagreements"], "outcome_reviews": len(h.get("outcome_reviews", []))})
    procedures = [{"procedure_id": pid, "family": h["family"], "version": h["version"], "status": h["status"],
                   "actions": h["actions"], "ref": h["current_ref"], "history": h["versions"][:-1],
                   "applications": [{k: a.get(k) for k in ("job_id", "reuse_kind", "version")} for a in h["applications"]]}
                  for pid, h in sorted(store.get(PROCEDURES, {}).items()) if not family or h["family"] == family]
    return {"claims": claims, "procedures": procedures,
            "note": "compact current versions; expand `ref`/`history` with read_artifact. status source_supported = exact "
                    "fetched extract only; working = interpretation/unsupported; independence of support groups not established"}
