"""Durable verified memory / provenance store.

Layer on top of the existing hive.storage Store. Only persists verified,
provenance-tagged entries and appends every write to an immutable audit log.
Unverified scratch is TTL'd. All reads return provenance metadata so callers
can decide whether to trust an entry in context compilation.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from array import array
from typing import Any

from .storage import Store, _json

MEMORY_INDEX_PREFIX = "memory:"
AUDIT_PREFIX = "audit:"
TTL_PREFIX = "ttl:"
PROVENANCE_KINDS = ("working", "episode", "claim", "skill")


class MemoryStore:
    """Verified memory store backed by the HIVE SQLite Store."""

    def __init__(self, store: Store, *, embed_endpoint: str | None = None,
                 embed_model: str = "text-embedding-nomic-embed-text-v1.5", signing_key=None,
                 embed_retry_base_s: float = 5.0, embed_retry_max_s: float = 60.0, clock=time.monotonic):
        """embed_endpoint: optional loopback OpenAI-style /v1/embeddings URL (LM Studio). Default None = the
        deterministic offline feature-hash embedder (zero network). signing_key: optional Ed25519PrivateKey;
        default = the store's persisted key (inside the encrypted DB when the Store is encrypted)."""
        self.store = store
        if embed_endpoint is not None:
            from urllib.parse import urlsplit
            if urlsplit(embed_endpoint).hostname not in ("127.0.0.1", "localhost", "::1"):
                raise ValueError("embed_endpoint must be a loopback URL (no remote calls)")
        self.embed_endpoint, self.embed_model, self._remote_ok = embed_endpoint, embed_model, embed_endpoint is not None
        self.embed_retry_base_s, self.embed_retry_max_s, self._clock = embed_retry_base_s, embed_retry_max_s, clock
        self._remote_failures, self._remote_retry_at = 0, 0.0
        self.last_embedder_tag = LOCAL_EMBEDDER_TAG
        self._sk, self._pub, self._hv4_ready = signing_key, None, False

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
        """Remove TTL-expired unverified scratch entries. Returns count swept."""
        now = now if now is not None else time.time()
        swept = 0
        pattern = TTL_PREFIX.replace("%", "\\%") + "%"
        rows = self.store.db.execute("SELECT key, value FROM kv WHERE key LIKE ? ESCAPE '\\' ORDER BY key", (pattern,)).fetchall()
        refs_to_unlink = []
        for row in rows:
            ttl_key = row["key"]
            try:
                entry = json.loads(row["value"])
            except (ValueError, TypeError):
                continue
            if not isinstance(entry, dict):
                continue
            expiry = entry.get("expiry")
            if not isinstance(expiry, (int, float)) or isinstance(expiry, bool) or now < expiry:
                continue
            key = entry.get("key") or ttl_key[len(TTL_PREFIX):]
            idx = self.store.get(MEMORY_INDEX_PREFIX + key)
            if idx is None or (entry.get("digest") and idx.get("digest") and idx["digest"] != entry["digest"]):
                # Stale TTL row only; value-conditional so a TTL row refreshed since we read it survives.
                self.store.db.execute("DELETE FROM kv WHERE key = ? AND value = ?", (ttl_key, row["value"]))
                continue
            if idx.get("verified"):
                continue
            # Atomic expiry: re-read under the write lock and delete only if neither row changed since we
            # decided; a concurrent refresh/replacement (new index digest, verified flag, TTL) wins.
            db = self.store.db
            db.execute("BEGIN IMMEDIATE")
            try:
                cur_ttl = db.execute("SELECT value FROM kv WHERE key = ?", (ttl_key,)).fetchone()
                if cur_ttl is None or cur_ttl["value"] != row["value"] or self.store.get(MEMORY_INDEX_PREFIX + key) != idx:
                    db.execute("ROLLBACK")
                    continue
                db.execute("DELETE FROM kv WHERE key IN (?, ?)", (MEMORY_INDEX_PREFIX + key, ttl_key))
                self.store.set(
                    AUDIT_PREFIX + key + ":expire:" + str(now),
                    {"op": "expire", "key": key, "digest": idx.get("digest"), "timestamp": now},
                )
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            if idx.get("ref"):
                refs_to_unlink.append(idx["ref"])
            swept += 1
        if refs_to_unlink:
            mem_pattern = MEMORY_INDEX_PREFIX.replace("%", "\\%") + "%"
            live_refs = set()
            for row in self.store.db.execute("SELECT value FROM kv WHERE key LIKE ? ESCAPE '\\'", (mem_pattern,)).fetchall():
                try:
                    ref = json.loads(row["value"]).get("ref")
                    if ref:
                        live_refs.add(ref)
                except (ValueError, TypeError, AttributeError):
                    continue
            for ref in dict.fromkeys(refs_to_unlink):
                if ref not in live_refs:
                    self.store.unlink_artifact(ref)
        return swept

    # ---- HV4-02 / HV4-03 / Focus 3.1: bitemporal, signed, FTS5 + sqlite-vec memory -------------
    # memory_entries holds the current row per key; memory_entry_history holds every version, stamped with
    # the commit sequence that wrote it, so rollback reads only keys changed after the target commit.
    # forget() deletes a key's rows and history outright; TTL purge scrubs expired versions to 'purged'
    # markers. Neither can come back through rollback because the payload no longer exists.

    def _hv4(self):
        if self._hv4_ready:
            return
        self.store.ensure_vec()
        db = self.store.db
        db.execute("PRAGMA secure_delete = ON")   # freed pages are zeroed, so deleted payloads leave no bytes behind
        db.execute("PRAGMA cache_size = -65536")   # 64 MB (on demand): a 1k-key rollback in a 100k store stays well under 1 s
        db.executescript(_HV4_SCHEMA)
        db.execute("INSERT INTO memory_fts(memory_fts, rank) VALUES('secure-delete', 1)")   # FTS deletes rewrite the index
        if self._sk is None:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            raw = self.store.get(SIGNING_KEY)
            if raw is None:
                self._sk = Ed25519PrivateKey.generate()
                self.store.set(SIGNING_KEY, self._sk.private_bytes_raw().hex())
            else:
                self._sk = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(raw))
        self._pub = self._sk.public_key().public_bytes_raw().hex()
        self._hv4_ready = True

    def _sign(self, row: dict) -> str:
        return self._sk.sign(_signed_bytes(row)).hex()

    def verify_entry(self, entry) -> bool:
        """True only when the row is signed by this store's own Ed25519 key over its canonical payload."""
        self._hv4()
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        entry = dict(entry)
        if entry.get("signer_pub") != self._pub or not entry.get("ed25519_sig"):
            return False
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(self._pub)).verify(bytes.fromhex(entry["ed25519_sig"]), _signed_bytes(entry))
            return True
        except (InvalidSignature, ValueError, KeyError):
            return False

    def _embed_with_tag(self, texts: list[str], kind: str = "document") -> tuple[list[list[float]], str]:
        if self.embed_endpoint is not None and self._clock() >= self._remote_retry_at:
            try:
                vecs = _embed_loopback(self.embed_endpoint, self.embed_model, texts, kind)
                self._remote_failures = 0
                self._remote_retry_at = 0.0
                self._remote_ok = True
                self.last_embedder_tag = _remote_embedder_tag(self.embed_model)
                return vecs, self.last_embedder_tag
            except (OSError, ValueError, KeyError, TypeError):
                self._remote_failures += 1
                delay = min(self.embed_retry_max_s, self.embed_retry_base_s * (2 ** (self._remote_failures - 1)))
                self._remote_retry_at = self._clock() + delay
                self._remote_ok = False
        self.last_embedder_tag = LOCAL_EMBEDDER_TAG
        return [embed_text_local(t) for t in texts], LOCAL_EMBEDDER_TAG

    def _embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        return self._embed_with_tag(texts, kind)[0]

    def _begin(self):
        self.store.db.execute("BEGIN IMMEDIATE")

    def _new_commit(self, kind, reason, commit_id=None, restored_from=None, at=None):
        commit_id = commit_id or "mc-" + uuid.uuid4().hex
        seq = self.store.db.execute("INSERT INTO memory_commits(commit_id,kind,reason,restored_from,created_at) VALUES (?,?,?,?,?)",
                                    (commit_id, kind, reason, restored_from, at or time.time())).lastrowid
        return commit_id, seq

    def _index(self, pairs):
        """(entry_id, row) pairs -> FTS5 + sqlite-vec rows (tagged with the embedder model/version)."""
        if not pairs:
            return
        db = self.store.db
        texts = [_index_text(r) for _, r in pairs]
        vecs, embedder_tag = self._embed_with_tag(texts)
        db.executemany("INSERT INTO memory_fts(rowid, body) VALUES (?,?)", [(i, t) for (i, _), t in zip(pairs, texts)])
        db.executemany("INSERT INTO memory_vec(entry_rowid, project_id, scope, embedding) VALUES (?,?,?,?)",
                       [(i, r["project_id"], r["scope"], array("f", v).tobytes()) for (i, r), v in zip(pairs, vecs)])
        db.executemany("INSERT OR REPLACE INTO memory_vec_meta(entry_rowid, embedder) VALUES (?,?)",
                       [(i, embedder_tag) for i, _ in pairs])

    def _unindex(self, entry_id):
        self.store.db.execute("DELETE FROM memory_fts WHERE rowid=?", (entry_id,))
        self.store.db.execute("DELETE FROM memory_vec WHERE entry_rowid=?", (entry_id,))
        self.store.db.execute("DELETE FROM memory_vec_meta WHERE entry_rowid=?", (entry_id,))

    def remember(self, *, key, value, project_id="default", scope="user", data_class="P0", source="user",
                 ttl_seconds=None, valid_from=None, reason="remember", commit_id=None) -> dict:
        """Write one signed memory row in its own commit (plus an artifact copy: encrypted .enc in an encrypted Store).
        Updating a key closes its prior version (valid_to + superseded_by). Returns {commit_id, key, digest, verified_sig}."""
        commit_id, rows = self._write([dict(key=key, value=value, project_id=project_id, scope=scope, data_class=data_class,
                                            source=source, ttl_seconds=ttl_seconds, valid_from=valid_from)],
                                      reason=reason, commit_id=commit_id, artifacts=True)
        r = rows[0]
        return {"commit_id": commit_id, "key": key, "digest": hashlib.sha256(r["value_json"].encode("utf-8")).hexdigest(),
                "verified_sig": self.verify_entry(r)}

    def remember_batch(self, items, *, reason="remember_batch", commit_id=None, artifacts=False) -> dict:
        """Many rows in ONE commit and one transaction (bulk import). artifacts=False keeps the value in the
        (encrypted) DB only, without one artifact file per row. Returns {commit_id, count}."""
        commit_id, rows = self._write(items, reason=reason, commit_id=commit_id, artifacts=artifacts)
        return {"commit_id": commit_id, "count": len(rows)}

    def _write(self, items, *, reason, commit_id, artifacts):
        self._hv4()
        db, now = self.store.db, time.time()
        commit_id = commit_id or "mc-" + uuid.uuid4().hex
        rows = []
        for it in items:
            it = dict(it)
            key = it.get("key")
            for f in ("project_id", "scope", "data_class", "source"):
                it.setdefault(f, {"project_id": "default", "scope": "user", "data_class": "P0", "source": "user"}[f])
                if not isinstance(it[f], str) or not it[f]:
                    raise ValueError(f"memory {f} must be a non-empty string")
            if not isinstance(key, str) or not key:
                raise ValueError("memory key must be a non-empty string")
            ttl = it.get("ttl_seconds")
            if ttl is not None and not (isinstance(ttl, (int, float)) and ttl > 0):
                raise ValueError("ttl_seconds must be positive")
            row = {"key": key, "project_id": it["project_id"], "scope": it["scope"], "data_class": it["data_class"],
                   "value_json": _json(it["value"]), "source": it["source"],
                   "valid_from": float(it["valid_from"]) if it.get("valid_from") is not None else now, "valid_to": None,
                   "recorded_at": now, "superseded_by": None, "ttl_expires_at": now + ttl if ttl else None,
                   "commit_id": commit_id, "artifact_ref": None, "signer_pub": self._pub}
            row["ed25519_sig"] = self._sign(row)
            rows.append(row)
        written = []
        try:
            if artifacts:
                for r in rows:
                    r["artifact_ref"] = self.store.put_artifact({"schema": "hive-memory-entry-v1", **{k: r[k] for k in SIGNED}})
                    written.append(r["artifact_ref"])
            self._begin()
            try:
                _, seq = self._new_commit("remember", reason, commit_id, at=now)
                pairs = []
                for r in rows:
                    cur = db.execute("SELECT id, project_id FROM memory_entries WHERE key=?", (r["key"],)).fetchone()
                    if cur is not None and cur["project_id"] != r["project_id"]:
                        raise ValueError(f"key {r['key']!r} belongs to another project")
                    if cur is not None:
                        db.execute(f"UPDATE memory_entries SET {_SET}, tombstone=0 WHERE id=?", (*(r[c] for c in COLS), cur["id"]))
                        db.execute("UPDATE memory_entry_history SET valid_to=?, superseded_by=? WHERE key=? AND op='put' AND valid_to IS NULL",
                                   (now, commit_id, r["key"]))
                        self._unindex(cur["id"])
                        eid = cur["id"]
                    else:
                        eid = db.execute(f"INSERT INTO memory_entries({_COLS}) VALUES ({_QS})", tuple(r[c] for c in COLS)).lastrowid
                    db.execute(f"INSERT INTO memory_entry_history(commit_seq, op, {_COLS}) VALUES (?, 'put', {_QS})", (seq, *(r[c] for c in COLS)))
                    pairs.append((eid, r))
                self._index([p for p in {p[1]["key"]: p for p in pairs}.values()])   # last write per key wins in a batch
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        except BaseException:
            for ref in written:
                self.store.unlink_artifact(ref)
            raise
        return commit_id, rows

    def semantic_search(self, query: str, *, project_id: str, allowed_scopes, limit: int = 10) -> list[dict]:
        """Hybrid FTS5 (bm25) + sqlite-vec KNN, fused by reciprocal rank. project_id, scope IN allowed_scopes and
        active-only (tombstone=0, valid_to IS NULL) are applied inside both candidate queries, before ranking.
        Rows whose Ed25519 signature fails are never returned."""
        self._hv4()
        scopes = list(allowed_scopes or [])
        if not project_id or not scopes or limit <= 0:
            return []
        db, ph = self.store.db, ",".join("?" * len(scopes))
        active = f"e.project_id=? AND e.scope IN ({ph}) AND e.tombstone=0 AND e.valid_to IS NULL"
        fused: dict[int, float] = {}
        words = _TOKEN.findall(str(query).lower())
        if words:
            match = " OR ".join(f'"{w}"' for w in dict.fromkeys(words))
            ids = db.execute(f"SELECT e.id FROM memory_fts f JOIN memory_entries e ON e.id=f.rowid WHERE memory_fts MATCH ? AND {active} "
                             "ORDER BY f.rank LIMIT ?", (match, project_id, *scopes, limit * 4)).fetchall()
            for rank, r in enumerate(ids):
                fused[r[0]] = fused.get(r[0], 0.0) + 1.0 / (60 + rank)
        qvecs, q_tag = self._embed_with_tag([str(query)], "query")
        qv = array("f", qvecs[0]).tobytes()
        total_vec = db.execute("SELECT count(*) FROM memory_vec").fetchone()[0]   # every vector row, tagged or not: legacy untagged rows force the filtered path
        matching = db.execute("SELECT count(*) FROM memory_vec_meta WHERE embedder=?", (q_tag,)).fetchone()[0]
        ids = []
        if total_vec and matching:
            # Every KNN hit must carry the query's tag, even when the counts agree (orphan meta rows can pad them).
            allowed_vec_ids = {r[0] for r in db.execute("SELECT entry_rowid FROM memory_vec_meta WHERE embedder=?", (q_tag,)).fetchall()}
            k = limit * 4 if matching == total_vec else total_vec
            raw_ids = db.execute(f"SELECT entry_rowid FROM memory_vec WHERE embedding MATCH ? AND k=? AND project_id=? AND scope IN ({ph}) ORDER BY distance",
                                 (qv, min(k, 4096), project_id, *scopes)).fetchall()
            ids = [r for r in raw_ids if r[0] in allowed_vec_ids][:limit * 4]
        for rank, r in enumerate(ids):
            fused[r[0]] = fused.get(r[0], 0.0) + 1.0 / (60 + rank)
        out = []
        for eid in sorted(fused, key=fused.get, reverse=True):
            row = db.execute(f"SELECT e.* FROM memory_entries e WHERE e.id=? AND {active}", (eid, project_id, *scopes)).fetchone()
            if row is None or not self.verify_entry(row):
                continue
            out.append({"key": row["key"], "project_id": row["project_id"], "scope": row["scope"], "data_class": row["data_class"],
                        "value": json.loads(row["value_json"]), "source": row["source"], "commit_id": row["commit_id"],
                        "valid_from": row["valid_from"], "recorded_at": row["recorded_at"], "score": fused[eid], "verified_sig": True})
            if len(out) >= limit:
                break
        return out

    def _checkpoint(self):
        return tuple(self.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())

    def optimize_fts(self, *, checkpoint: bool = False) -> dict:
        """Explicit FTS5 maintenance: rewrite index segments to purge deleted terms from leaves."""
        self._hv4()
        self.store.db.execute(_FTS_SCRUB)
        out = {"optimized": True}
        if checkpoint:
            out["wal_checkpoint"] = self._checkpoint()
        return out

    def forget(self, key, *, project_id="default", reason="user_forget", optimize: bool = True) -> dict:
        """Permanent: deletes every version of `key` (entries, history, FTS5, sqlite-vec, artifacts), writes a
        tombstone (key stored only as SHA-256) and truncates the WAL. Rollback can never restore it.
        By default the FTS5 index is rewritten right after the commit (outside the write txn) so the removed text is not left in
        segment leaves of the database file. optimize=False is an explicit opt-out for a caller that runs optimize_fts() itself
        later in the same operation (e.g. one batched scrub at the end of a sweep); until then the text stays recoverable."""
        self._hv4()
        db = self.store.db
        self._begin()
        try:
            cur = db.execute("SELECT id, project_id FROM memory_entries WHERE key=?", (key,)).fetchone()
            if cur is None or cur["project_id"] != project_id:
                db.execute("COMMIT")
                return {"forgotten": False, "key": key, "commit_id": None}
            refs = {r[0] for r in db.execute("SELECT artifact_ref FROM memory_entry_history WHERE key=? AND artifact_ref IS NOT NULL", (key,))}
            refs |= {r[0] for r in db.execute("SELECT artifact_ref FROM memory_entries WHERE id=? AND artifact_ref IS NOT NULL", (cur["id"],))}
            commit_id, _ = self._new_commit("forget", reason)
            self._unindex(cur["id"])
            db.execute("DELETE FROM memory_entries WHERE id=?", (cur["id"],))
            db.execute("DELETE FROM memory_entry_history WHERE key=?", (key,))
            db.execute("INSERT INTO memory_tombstones(key_sha256,project_id,reason,commit_id,at) VALUES (?,?,?,?,?)",
                       (hashlib.sha256(key.encode("utf-8")).hexdigest(), project_id, reason, commit_id, time.time()))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        for ref in refs:
            self.store.unlink_artifact(ref)
        if optimize:
            db.execute(_FTS_SCRUB)
        return {"forgotten": True, "key": key, "commit_id": commit_id, "artifacts_unlinked": len(refs), "wal_checkpoint": self._checkpoint()}

    def purge_expired(self, now: float | None = None, *, optimize: bool = True) -> dict:
        """TTL janitor: every expired version is scrubbed to a 'purged' history marker (payload gone), an expired
        current row is deleted with its FTS5/sqlite-vec rows and artifacts, a tombstone records each key, and the
        WAL is truncated. Older versions that never had a TTL stay restorable.
        By default the FTS5 index is rewritten right after the commit (outside the write txn) so the removed text is not left in
        segment leaves of the database file. optimize=False is an explicit opt-out for a caller that runs optimize_fts() itself
        later in the same operation (e.g. one batched scrub at the end of a sweep); until then the text stays recoverable."""
        self._hv4()
        db, now = self.store.db, time.time() if now is None else now
        self._begin()
        try:
            cur = db.execute("SELECT id, key, project_id, artifact_ref FROM memory_entries WHERE ttl_expires_at IS NOT NULL AND ttl_expires_at <= ?", (now,)).fetchall()
            hist = db.execute("SELECT hid, key, project_id, artifact_ref FROM memory_entry_history WHERE op='put' AND ttl_expires_at IS NOT NULL AND ttl_expires_at <= ?", (now,)).fetchall()
            if not cur and not hist:
                db.execute("COMMIT")
                return {"purged": 0, "commit_id": None}
            commit_id, _ = self._new_commit("ttl_purge", "ttl_expired", at=now)
            refs = {r["artifact_ref"] for r in list(cur) + list(hist) if r["artifact_ref"]}
            for r in cur:
                self._unindex(r["id"])
                db.execute("DELETE FROM memory_entries WHERE id=?", (r["id"],))
            db.executemany("UPDATE memory_entry_history SET op='purged', value_json='null', source='', artifact_ref=NULL, ed25519_sig='', "
                           "valid_to=COALESCE(valid_to, ?), superseded_by=COALESCE(superseded_by, ?) WHERE hid=?",
                           [(now, commit_id, r["hid"]) for r in hist])
            keys = {(r["key"], r["project_id"]) for r in list(cur) + list(hist)}
            db.executemany("INSERT INTO memory_tombstones(key_sha256,project_id,reason,commit_id,at) VALUES (?,?,'ttl_purge',?,?)",
                           [(hashlib.sha256(k.encode("utf-8")).hexdigest(), p, commit_id, now) for k, p in keys])
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        for ref in refs:
            self.store.unlink_artifact(ref)
        if optimize:
            db.execute(_FTS_SCRUB)
        return {"purged": len(keys), "versions_scrubbed": len(hist), "commit_id": commit_id,
                "artifacts_unlinked": len(refs), "wal_checkpoint": self._checkpoint()}

    def rollback(self, commit_id, *, reason="rollback") -> dict:
        """Superseding commit that restores every key changed after `commit_id` to its exact signed state at that
        commit (keys created later are closed with valid_to/superseded_by). Forgotten keys have no rows left and
        TTL-purged or already-expired versions are closed instead of restored, so neither ever resurrects. One
        BEGIN IMMEDIATE transaction: a crash leaves the old or the new state. Touches only changed keys."""
        self._hv4()
        db = self.store.db
        self._begin()
        try:
            target = db.execute("SELECT seq FROM memory_commits WHERE commit_id=?", (commit_id,)).fetchone()
            if target is None:
                raise KeyError(commit_id)
            s = target["seq"]
            # no DISTINCT in SQL: the planner would walk the whole (key, hid) index; the seq index reads only changed rows
            keys = list(dict.fromkeys(r[0] for r in db.execute("SELECT key FROM memory_entry_history WHERE commit_seq > ?", (s,))))
            if not keys:
                db.execute("COMMIT")
                return {"commit_id": None, "restored_from": commit_id, "restored": 0, "closed": 0}
            now = time.time()
            new_id, new_seq = self._new_commit("rollback", reason, restored_from=commit_id, at=now)
            pairs, closed = [], 0
            for key in keys:
                snap = db.execute("SELECT * FROM memory_entry_history WHERE key=? AND commit_seq<=? ORDER BY hid DESC LIMIT 1", (key, s)).fetchone()
                cur = db.execute("SELECT * FROM memory_entries WHERE key=?", (key,)).fetchone()
                live = snap is not None and snap["op"] == "put" and (snap["ttl_expires_at"] is None or snap["ttl_expires_at"] > now)
                db.execute("UPDATE memory_entry_history SET valid_to=?, superseded_by=? WHERE key=? AND op='put' AND valid_to IS NULL", (now, new_id, key))
                if cur is not None:
                    self._unindex(cur["id"])
                if live:
                    r = dict(snap, valid_to=None, superseded_by=None)
                    vals = tuple(r[c] for c in COLS)
                    if cur is not None:
                        db.execute(f"UPDATE memory_entries SET {_SET}, tombstone=0 WHERE id=?", (*vals, cur["id"]))
                        eid = cur["id"]
                    else:
                        eid = db.execute(f"INSERT INTO memory_entries({_COLS}) VALUES ({_QS})", vals).lastrowid
                    db.execute(f"INSERT INTO memory_entry_history(commit_seq, op, {_COLS}) VALUES (?, 'put', {_QS})", (new_seq, *vals))
                    pairs.append((eid, r))
                elif cur is not None and cur["valid_to"] is None:
                    db.execute("UPDATE memory_entries SET valid_to=?, superseded_by=? WHERE id=?", (now, new_id, cur["id"]))
                    r = dict(cur, valid_to=now, superseded_by=new_id)
                    db.execute(f"INSERT INTO memory_entry_history(commit_seq, op, {_COLS}) VALUES (?, 'close', {_QS})", (new_seq, *(r[c] for c in COLS)))
                    closed += 1
            self._index(pairs)
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        return {"commit_id": new_id, "restored_from": commit_id, "restored": len(pairs), "closed": closed}


SIGNING_KEY = "memory/ed25519_private"
EMBED_DIM = 128
LOCAL_EMBEDDER_TAG = f"local:blake2b-hash-v1:{EMBED_DIM}"


def _remote_embedder_tag(model: str) -> str:
    return f"remote:{model}:mrl{EMBED_DIM}"
SIGNED = ("key", "project_id", "scope", "data_class", "value_json", "commit_id", "valid_from", "recorded_at")
COLS = ("key", "project_id", "scope", "data_class", "value_json", "source", "valid_from", "valid_to", "recorded_at",
        "superseded_by", "ttl_expires_at", "commit_id", "artifact_ref", "ed25519_sig", "signer_pub")
_COLS, _QS, _SET = ",".join(COLS), ",".join("?" * len(COLS)), ",".join(f"{c}=?" for c in COLS)
_TOKEN = re.compile(r"[a-z0-9]+")
# FTS5 secure-delete drops a deleted row's postings but leaves its terms in segment leaves; only 'optimize' rewrites
# the index from live rows, so forget/purge run it. ponytail: rewrites the whole index (~75 ms per 100k rows);
# batch forgets or move to a periodic janitor if stores grow past ~1M rows.
_FTS_SCRUB = "INSERT INTO memory_fts(memory_fts) VALUES('optimize')"
_HV4_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS memory_commits (seq INTEGER PRIMARY KEY AUTOINCREMENT, commit_id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
  reason TEXT, restored_from TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS memory_entries (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE NOT NULL, project_id TEXT NOT NULL,
  scope TEXT NOT NULL, data_class TEXT NOT NULL, value_json TEXT NOT NULL, source TEXT NOT NULL, valid_from REAL NOT NULL, valid_to REAL,
  recorded_at REAL NOT NULL, superseded_by TEXT, ttl_expires_at REAL, commit_id TEXT NOT NULL, tombstone INTEGER NOT NULL DEFAULT 0,
  artifact_ref TEXT, ed25519_sig TEXT NOT NULL, signer_pub TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS memory_entries_ttl ON memory_entries(ttl_expires_at) WHERE ttl_expires_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS memory_entry_history (hid INTEGER PRIMARY KEY AUTOINCREMENT, commit_seq INTEGER NOT NULL, op TEXT NOT NULL,
  key TEXT NOT NULL, project_id TEXT NOT NULL, scope TEXT NOT NULL, data_class TEXT NOT NULL, value_json TEXT NOT NULL, source TEXT NOT NULL,
  valid_from REAL NOT NULL, valid_to REAL, recorded_at REAL NOT NULL, superseded_by TEXT, ttl_expires_at REAL, commit_id TEXT NOT NULL,
  artifact_ref TEXT, ed25519_sig TEXT NOT NULL, signer_pub TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS memory_history_key ON memory_entry_history(key, hid);
CREATE INDEX IF NOT EXISTS memory_history_seq ON memory_entry_history(commit_seq);
CREATE INDEX IF NOT EXISTS memory_history_ttl ON memory_entry_history(ttl_expires_at) WHERE ttl_expires_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS memory_tombstones (id INTEGER PRIMARY KEY AUTOINCREMENT, key_sha256 TEXT NOT NULL, project_id TEXT NOT NULL,
  reason TEXT NOT NULL, commit_id TEXT NOT NULL, at REAL NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(body, content='', contentless_delete=1);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_vec USING vec0(entry_rowid INTEGER PRIMARY KEY, project_id TEXT partition key, scope TEXT,
  embedding float[{EMBED_DIM}]);
CREATE TABLE IF NOT EXISTS memory_vec_meta (entry_rowid INTEGER PRIMARY KEY, embedder TEXT NOT NULL);
"""


def _signed_bytes(row) -> bytes:
    return _json({k: row[k] for k in SIGNED}).encode("utf-8")


def _index_text(row) -> str:
    value = json.loads(row["value_json"])
    return row["key"] + " " + (value if isinstance(value, str) else row["value_json"])


def embed_text_local(text: str, dim: int = EMBED_DIM) -> list[float]:
    """Deterministic offline embedding: signed feature hashing of words and word bigrams, L2-normalized."""
    toks = _TOKEN.findall(str(text).lower())
    v = [0.0] * dim
    for t in toks + [a + " " + b for a, b in zip(toks, toks[1:])]:
        h = int.from_bytes(hashlib.blake2b(t.encode("utf-8"), digest_size=8).digest(), "little")
        v[h % dim] += 1.0 if h >> 63 else -1.0
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


def _embed_loopback(url: str, model: str, texts: list[str], kind: str) -> list[list[float]]:
    """nomic-embed-text v1.5 via a loopback /v1/embeddings (task prefix, Matryoshka-truncated to 128, normalized).
    Proxies are bypassed so the request can never leave the machine."""
    import urllib.request
    body = json.dumps({"model": model, "input": [f"search_{kind}: {t}" for t in texts]}).encode("utf-8")
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as resp:
        data = json.load(resp)["data"]
    out = []
    for item in sorted(data, key=lambda d: d["index"]):
        v = [float(x) for x in item["embedding"][:EMBED_DIM]]
        if len(v) != EMBED_DIM:
            raise ValueError("embedding shorter than 128 dims")
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / n for x in v])
    if len(out) != len(texts):
        raise ValueError("embedding count mismatch")
    return out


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
