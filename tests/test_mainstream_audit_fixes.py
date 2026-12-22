"""Targeted unit tests for mainstream audit fixes (HV4-01 vault plumbing, HMAC artifacts, sweep TTL, embedder backoff/versioning, FTS optimize, Darwin PID fallback)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
import sys
import time
import traceback
import types
from contextlib import closing
from pathlib import Path

import pytest

import hive
from hive import console as console_mod
from hive import memory_store as MS
from hive import resource_leases as RL
from hive import storage
from hive import supervisor as sup_mod
from hive import work_orders as wo_mod
from hive.memory_store import LOCAL_EMBEDDER_TAG, MemoryStore, _remote_embedder_tag
from hive.storage import Store, _json, _start_token, open_store, peek_kv, resolve_vault_credentials


def _fake_encrypted_sqlite(subkey_calls: list[tuple[bytes, str]] | None = None):
    """Stdlib-only stand-in for hive.encrypted_sqlite so HV4-01 storage paths run without vault extras."""
    mod = types.ModuleType("hive.encrypted_sqlite")

    def subkey(dek: bytes, label: str) -> bytes:
        if subkey_calls is not None:
            subkey_calls.append((dek, label))
        return hmac.new(dek, b"hive-vault:" + label.encode("ascii"), hashlib.sha256).digest()

    def encrypt_blob(key: bytes, plaintext: bytes, *, aad: bytes) -> bytes:
        tag = hmac.new(key, aad + b"|" + plaintext, hashlib.sha256).digest()
        masked = bytes(b ^ key[i % len(key)] for i, b in enumerate(plaintext))
        return tag + masked

    def decrypt_blob(key: bytes, blob: bytes, *, aad: bytes) -> bytes:
        if len(blob) < 32:
            raise PermissionError("encrypted blob too short")
        tag, masked = blob[:32], blob[32:]
        plaintext = bytes(b ^ key[i % len(key)] for i, b in enumerate(masked))
        expected = hmac.new(key, aad + b"|" + plaintext, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            raise PermissionError("blob authentication failed")
        return plaintext

    # Vault calls Store makes: secrets are kept only as hashes; the "encrypted" DB is a plain SQLite file.
    def _sha(secret):
        return hashlib.sha256(secret.encode()).hexdigest()

    def create_vault(root, passphrase):
        code = "FAKE-RECOVERY-CODE-1234"
        (Path(root) / "vault.meta.json").write_text(json.dumps({"passphrase": _sha(passphrase), "recovery_code": _sha(code)}), encoding="utf-8")
        return b"\x42" * 32, code

    def unlock_vault(root, *, passphrase=None, recovery_code=None):
        meta = json.loads((Path(root) / "vault.meta.json").read_text(encoding="utf-8"))
        for slot, secret in (("passphrase", passphrase), ("recovery_code", recovery_code)):
            if secret is not None:
                if _sha(secret) != meta[slot]:
                    raise PermissionError("wrong " + slot.replace("_", " "))
                return b"\x42" * 32
        raise PermissionError("encrypted vault: passphrase or recovery code required")

    def open_encrypted_sqlite(path, key_hex, *, load_vec=True):
        db = sqlite3.connect(path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    mod.subkey = subkey
    mod.encrypt_blob = encrypt_blob
    mod.decrypt_blob = decrypt_blob
    mod.create_vault = create_vault
    mod.unlock_vault = unlock_vault
    mod.open_encrypted_sqlite = open_encrypted_sqlite
    return mod


_PW = "right-secret-pw"


def _crashed_vault(tmp_path, monkeypatch):
    """An encrypted store (made by Store on the fake vault module) holding one RUNNING operator task and discovery
    experiment, so Console startup recovery has to read and write it. Returns (root, recovery_code, allowed_root)."""
    fake_es = _fake_encrypted_sqlite()
    monkeypatch.setitem(sys.modules, "hive.encrypted_sqlite", fake_es)
    monkeypatch.setattr(hive, "encrypted_sqlite", fake_es, raising=False)
    monkeypatch.delenv("HIVE_VAULT_PASSPHRASE", raising=False)
    root, inputs = tmp_path / "vault", tmp_path / "inputs"
    inputs.mkdir()
    with closing(Store(root, passphrase=_PW)) as s:
        s.set("operator/task/t1", {"state": "RUNNING", "stages": []})
        s.set("operator/discovery/e1", {"exp_id": "e1", "gap_key": "g", "state": "RUNNING", "opened_at": "1", "stages": []})
        return root, s.recovery_code, inputs


def _states(root):
    with closing(Store(root, passphrase=_PW)) as s:
        return [s.get("operator/task/t1")["state"], s.get("operator/discovery/e1")["state"]]


@pytest.mark.parametrize("slot", ["passphrase", "recovery_code"])
def test_console_starts_on_encrypted_store_with_explicit_credentials(tmp_path, monkeypatch, slot):
    root, recovery, inputs = _crashed_vault(tmp_path, monkeypatch)
    creds = {slot: _PW if slot == "passphrase" else recovery}

    console_mod.create_console_server(root, allowed_root=inputs, port=0, **creds).server_close()
    assert _states(root) == ["INTERRUPTED", "INTERRUPTED"]

    server = console_mod.create_console_server(root, port=0, canonical=True, **creds)
    server.server_close()
    surface = server.console.surface   # reads go through the vault with the same credentials (no env var here)
    assert surface.pending()["surface_model_calls"] == 0
    assert surface.projects()["surface_model_calls"] == 0
    assert surface.outputs("t1")["outputs"] == []
    assert surface.knowledge()["surface_model_calls"] == 0


def test_console_env_passphrase_opens_vault_and_leaves_plain_stores_plain(tmp_path, monkeypatch):
    root, _, inputs = _crashed_vault(tmp_path, monkeypatch)
    monkeypatch.setenv("HIVE_VAULT_PASSPHRASE", _PW)

    console = console_mod.Console(root, inputs)
    assert _states(root) == ["INTERRUPTED", "INTERRUPTED"]
    with closing(Store(root)) as s:   # a bare open, as CLI `operator launch` and the request helpers do
        assert s.is_encrypted
    assert console.op.status(console.root)["tasks"][0]["state"] == "INTERRUPTED"

    # The same env var changes nothing for a plain store, in either console mode.
    plain = tmp_path / "plain"
    console_mod.Console(plain, inputs)
    assert console_mod.Console(plain, canonical=True).surface.pending()["surface_model_calls"] == 0
    with closing(Store(plain)) as s:
        assert not s.is_encrypted
    assert not (plain / "vault.meta.json").exists()


@pytest.mark.parametrize("creds, message", [
    ({}, "passphrase or recovery code required"),
    ({"passphrase": "wrong-secret-pw"}, "wrong passphrase"),
    ({"recovery_code": "WRONG-SECRET-CODE"}, "wrong recovery code"),
])
def test_console_missing_or_wrong_credentials_fail_at_start_without_leaking(tmp_path, monkeypatch, creds, message):
    root, recovery, inputs = _crashed_vault(tmp_path, monkeypatch)
    for mode in ({"canonical": True}, {"allowed_root": inputs}):
        with pytest.raises(PermissionError, match=message) as err:
            console_mod.create_console_server(root, port=0, **mode, **creds)
        shown = "".join(traceback.format_exception(err.value)) + repr(err.value)
        assert not [secret for secret in (_PW, recovery, *creds.values()) if secret in shown]
    assert _states(root) == ["RUNNING", "RUNNING"]


def test_blob_key_cached_and_hmac_artifact_filenames_with_legacy_fallback(tmp_path, monkeypatch):
    calls: list[tuple[bytes, str]] = []
    fake_es = _fake_encrypted_sqlite(calls)
    monkeypatch.setitem(sys.modules, "hive.encrypted_sqlite", fake_es)

    dek = b"\x42" * 32
    with closing(Store(tmp_path / "s")) as s:
        s.encrypted = True
        s._dek = dek

        payload1 = {"msg": "secret-alpha"}
        payload2 = {"msg": "secret-beta"}
        raw1 = _json(payload1).encode("utf-8")
        plain_sha1 = hashlib.sha256(raw1).hexdigest()

        ref1 = s.put_artifact(payload1)
        ref2 = s.put_artifact(payload2)
        assert ref1.endswith(".enc") and ref2.endswith(".enc")
        # New encrypted filenames are keyed HMACs, not plaintext SHA-256 digests.
        assert Path(ref1).stem != plain_sha1
        # Repeat write deduplicates to the exact same keyed filename.
        assert s.put_artifact(payload1) == ref1
        assert s.read_artifact(ref1) == payload1
        assert s.read_artifact(ref2) == payload2
        # HKDF subkey derived only once and cached across all puts and reads.
        assert calls == [(dek, "artifacts")]

        # Different DEK produces a different filename for the identical plaintext.
        with closing(Store(tmp_path / "s2")) as s2:
            s2.encrypted = True
            s2._dek = b"\x99" * 32
            assert s2.put_artifact(payload1) != ref1

        # Backward-compatible read fallback for legacy <sha256(plaintext)>.enc artifacts.
        legacy_payload = {"msg": "legacy-entry"}
        legacy_raw = _json(legacy_payload).encode("utf-8")
        legacy_sha = hashlib.sha256(legacy_raw).hexdigest()
        legacy_ref = f"artifacts/{legacy_sha}.enc"
        legacy_blob = fake_es.encrypt_blob(s._blob_key(), legacy_raw, aad=legacy_sha.encode("ascii"))
        (s.root / legacy_ref).write_bytes(legacy_blob)
        assert s.read_artifact(legacy_ref) == legacy_payload

        # Validly authenticated ciphertext whose filename matches neither HMAC nor SHA-256 is refused.
        bogus_sha = "f" * 64
        bogus_ref = f"artifacts/{bogus_sha}.enc"
        bogus_blob = fake_es.encrypt_blob(s._blob_key(), legacy_raw, aad=bogus_sha.encode("ascii"))
        (s.root / bogus_ref).write_bytes(bogus_blob)
        with pytest.raises(ValueError, match="artifact digest mismatch"):
            s.read_artifact(bogus_ref)


def test_sweep_expired_deletes_expired_scratch_only(tmp_path):
    with closing(Store(tmp_path / "s")) as s:
        mem = MemoryStore(s)
        t0 = time.time()

        mem.store_unverified_scratch(key="scratch/old", value="drop-me", source="unit", ttl_seconds=10)
        old_idx = s.get("memory:scratch/old")
        old_path = s.root / old_idx["ref"]
        assert old_path.is_file()

        mem.store_unverified_scratch(key="scratch/fresh", value="keep-me", source="unit", ttl_seconds=3600)
        fresh_idx = s.get("memory:scratch/fresh")

        mem.store_verified(key="verified/ttl", value="keep-verified", source="unit", verified=True, ttl_seconds=10)
        verified_idx = s.get("memory:verified/ttl")

        # Simulate a scratch entry later overwritten by a newer verified entry (stale ttl row).
        mem.store_unverified_scratch(key="reused/key", value="v1", source="unit", ttl_seconds=10)
        mem.store_verified(key="reused/key", value="v2", source="unit", verified=True, ttl_seconds=None)

        # Orphan TTL row whose memory index row is already gone.
        s.set("ttl:orphan/key", {"key": "orphan/key", "expiry": t0 - 1, "digest": "deadbeef"})

        later = time.time() + 60   # read after setup: a slow run cannot leave a 10s TTL unexpired
        swept = mem.sweep_expired(now=later)
        assert swept == 1
        assert mem.get("scratch/old") is None
        assert s.get("ttl:scratch/old") is None
        assert not old_path.exists()
        assert mem.get("scratch/fresh") is not None and (s.root / fresh_idx["ref"]).is_file()
        assert mem.get("verified/ttl") is not None and (s.root / verified_idx["ref"]).is_file()
        assert mem.get("reused/key")["value"] == "v2"
        assert s.get("ttl:reused/key") is None
        assert s.get("ttl:orphan/key") is None
        # Audit entry recorded for expiration.
        audit_rows = s.db.execute("SELECT key, value FROM kv WHERE key LIKE 'audit:scratch/old:expire:%'").fetchall()
        assert len(audit_rows) == 1
        assert json.loads(audit_rows[0]["value"])["op"] == "expire"
        # Re-sweeping is a no-op.
        assert mem.sweep_expired(now=later + 60) == 0




def test_sweep_does_not_delete_record_refreshed_between_read_and_delete(tmp_path, monkeypatch):
    """The expiry decision and delete are one BEGIN IMMEDIATE unit: a verified refresh that lands after the
    sweep read its stale idx (and before it deletes) must survive, with its artifact."""
    with closing(Store(tmp_path / "s")) as s:
        mem = MemoryStore(s)
        mem.store_unverified_scratch(key="race/key", value="v1", source="unit", ttl_seconds=10)
        old_ref = s.get("memory:race/key")["ref"]
        real_get, fired = s.get, []

        def get_then_refresh(key, default=None):
            out = real_get(key, default)
            if key == "memory:race/key" and not fired:   # the sweep just read the stale index row
                fired.append(1)
                mem.store_verified(key="race/key", value="v2", source="unit", verified=True)
            return out

        monkeypatch.setattr(s, "get", get_then_refresh)
        assert mem.sweep_expired(now=time.time() + 60) == 0
        monkeypatch.undo()
        assert fired and mem.get("race/key")["value"] == "v2"
        assert s.get("memory:race/key")["verified"] is True
        assert (s.root / s.get("memory:race/key")["ref"]).is_file()
        assert (s.root / old_ref).is_file()   # not unlinked: nothing was swept
        assert not s.db.in_transaction
        assert s.db.execute("SELECT count(*) FROM kv WHERE key LIKE 'audit:race/key:expire:%'").fetchone()[0] == 0


def test_legacy_vector_rows_without_metadata_never_returned_for_tagged_query(tmp_path):
    """A database upgraded from before memory_vec_meta has vector rows with no tag; they must not leak into
    (or be mixed with) results for a tagged query, even when every *tagged* row matches."""
    with closing(Store(tmp_path / "s")) as s:
        s.ensure_vec = lambda: None
        s.db = _FakeDB(s.db)
        mem = MemoryStore(s, signing_key=_FakeSK())
        mem.verify_entry = lambda entry: True
        mem.remember(key="legacy/1", value="old note")
        mem.remember(key="tagged/1", value="new note")
        # Simulate the pre-upgrade row: vector present, no memory_vec_meta row.
        s.db.execute("DELETE FROM memory_vec_meta WHERE entry_rowid=1")
        assert s.db.execute("SELECT count(*) FROM memory_vec_meta").fetchone()[0] == 1 and len(s.db.vecs) == 2
        hits = mem.semantic_search("note", project_id="default", allowed_scopes=["user"])
        assert [h["key"] for h in hits] == ["tagged/1"]
        # No tagged rows at all -> nothing, never the untagged ones.
        s.db.execute("DELETE FROM memory_vec_meta")
        assert mem.semantic_search("note", project_id="default", allowed_scopes=["user"]) == []


def test_knn_hit_needs_the_query_tag_even_when_counts_agree(tmp_path):
    """One untagged vector plus one orphan metadata row makes the two counts equal; the untagged row must still not show."""
    with closing(Store(tmp_path / "s")) as s:
        s.ensure_vec = lambda: None
        s.db = _FakeDB(s.db)
        mem = MemoryStore(s, signing_key=_FakeSK())
        mem.verify_entry = lambda entry: True
        mem.remember(key="legacy/1", value="old note")
        mem.remember(key="tagged/1", value="new note")
        s.db.execute("DELETE FROM memory_vec_meta WHERE entry_rowid=1")
        s.db.execute("INSERT INTO memory_vec_meta(entry_rowid, embedder) VALUES (999, ?)", (LOCAL_EMBEDDER_TAG,))
        hits = mem.semantic_search("note", project_id="default", allowed_scopes=["user"])
        assert [h["key"] for h in hits] == ["tagged/1"]


def test_embedder_backoff_recovers_after_transient_failure(tmp_path, monkeypatch):
    now = [100.0]
    remote_calls = []

    def fake_loopback(url, model, texts, kind):
        remote_calls.append((url, model, texts, kind))
        if len(remote_calls) <= 2:
            raise OSError("LM Studio temporarily busy")
        return [[1.0] + [0.0] * (MS.EMBED_DIM - 1) for _ in texts]

    monkeypatch.setattr(MS, "_embed_loopback", fake_loopback)

    with closing(Store(tmp_path / "s")) as s:
        mem = MemoryStore(
            s,
            embed_endpoint="http://127.0.0.1:1234/v1/embeddings",
            embed_retry_base_s=5.0,
            embed_retry_max_s=20.0,
            clock=lambda: now[0],
        )
        # First failure -> fallback local, retry after 5s.
        _, tag = mem._embed_with_tag(["hello"])
        assert tag == LOCAL_EMBEDDER_TAG
        assert len(remote_calls) == 1
        assert mem._remote_failures == 1
        assert mem._remote_retry_at == 105.0

        # Inside cooldown -> no remote call attempted.
        now[0] = 104.0
        _, tag = mem._embed_with_tag(["hello"])
        assert tag == LOCAL_EMBEDDER_TAG
        assert len(remote_calls) == 1

        # After first cooldown -> retries, fails again, backs off to 10s.
        now[0] = 105.0
        _, tag = mem._embed_with_tag(["hello"])
        assert tag == LOCAL_EMBEDDER_TAG
        assert len(remote_calls) == 2
        assert mem._remote_failures == 2
        assert mem._remote_retry_at == 115.0

        # After second cooldown -> succeeds, resets backoff, returns remote tag.
        now[0] = 115.0
        _, tag = mem._embed_with_tag(["hello"])
        assert tag == _remote_embedder_tag(mem.embed_model)
        assert len(remote_calls) == 3
        assert mem._remote_failures == 0
        assert mem._remote_retry_at == 0.0
        assert mem._remote_ok is True


class _FakeCursor:
    def __init__(self, rows, lastrowid=0):
        self._rows = rows
        self.lastrowid = lastrowid

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

class _FakeDB:
    def __init__(self, real_db, executed=None):
        self._real = real_db
        self.executed = executed if executed is not None else []
        self.in_txn = False
        self.vecs: dict[int, tuple[str, str, bytes]] = {}
        self.fts: dict[int, str] = {}
        self.next_id = 1

    def execute(self, sql, params=()):
        s = " ".join(sql.split())
        self.executed.append((s, self.in_txn))
        if s == "BEGIN IMMEDIATE":
            self.in_txn = True
            return _FakeCursor([])
        if s in ("COMMIT", "ROLLBACK"):
            self.in_txn = False
            return _FakeCursor([])
        if s == MS._FTS_SCRUB or "VALUES('secure-delete'" in s:
            return _FakeCursor([])
        if s.startswith("PRAGMA wal_checkpoint"):
            return _FakeCursor([(0, 0, 0)])
        if s == "SELECT count(*) FROM memory_vec":
            return _FakeCursor([(len(self.vecs),)])
        if s.startswith("DELETE FROM memory_fts"):
            self.fts.pop(params[0], None)
            return _FakeCursor([])
        if s.startswith("DELETE FROM memory_vec "):
            self.vecs.pop(params[0], None)
            return _FakeCursor([])
        if s.startswith("SELECT entry_rowid FROM memory_vec WHERE embedding MATCH"):
            proj = params[2]
            scopes = set(params[3:])
            k = params[1]
            rows = [(eid,) for eid, (p, sc, _) in sorted(self.vecs.items()) if p == proj and sc in scopes][:k]
            return _FakeCursor(rows)
        if s.startswith("SELECT e.id FROM memory_fts"):
            # Force vector-only retrieval test (empty FTS hits).
            return _FakeCursor([])
        return self._real.execute(sql, params)

    def executemany(self, sql, seq):
        s = " ".join(sql.split())
        if s.startswith("INSERT INTO memory_fts"):
            for eid, body in seq:
                self.fts[eid] = body
            return _FakeCursor([])
        if s.startswith("INSERT INTO memory_vec("):
            for eid, proj, sc, emb in seq:
                self.vecs[eid] = (proj, sc, emb)
            return _FakeCursor([])
        return self._real.executemany(sql, seq)

    def executescript(self, script):
        # Create only the standard SQLite tables (skip FTS5/vec0 virtual tables).
        kept = [
            stmt for stmt in script.split(";")
            if stmt.strip() and "VIRTUAL TABLE" not in stmt
        ]
        return self._real.executescript(";\n".join(kept) + ";")

    def close(self):
        return self._real.close()

class _FakeSK:
    def sign(self, data: bytes) -> bytes:
        return hashlib.sha256(data).digest()

    def public_key(self):
        return types.SimpleNamespace(public_bytes_raw=lambda: b"\x11" * 32)


def test_embedder_tag_prevents_mixing_and_fts_optimize_moved_out_of_txn(tmp_path, monkeypatch):
    """Test memory_vec_meta filtering and forget/purge optimize deferral without requiring sqlite-vec."""
    executed: list[tuple[str, bool]] = []

    with closing(Store(tmp_path / "s")) as s:
        s.ensure_vec = lambda: None
        s.db = _FakeDB(s.db, executed)
        mem = MemoryStore(s, embed_endpoint="http://127.0.0.1:1234/v1/embeddings", signing_key=_FakeSK())
        mem.verify_entry = lambda entry: True

        # Row 1 indexed with local fallback tag; row 2 indexed with remote model tag.
        monkeypatch.setattr(MS, "_embed_loopback", lambda *a, **kw: (_ for _ in ()).throw(OSError("down")))
        mem.remember(key="local/1", value="alpha note", ttl_seconds=60)
        assert s.db.execute("SELECT embedder FROM memory_vec_meta WHERE entry_rowid=1").fetchone()[0] == LOCAL_EMBEDDER_TAG

        mem._remote_retry_at = 0.0
        monkeypatch.setattr(MS, "_embed_loopback", lambda url, model, texts, kind: [[0.5] + [0.0] * (MS.EMBED_DIM - 1) for _ in texts])
        mem.remember(key="remote/1", value="beta note")
        assert s.db.execute("SELECT embedder FROM memory_vec_meta WHERE entry_rowid=2").fetchone()[0] == _remote_embedder_tag(mem.embed_model)

        # Remote query sees ONLY remote vector row (local Blake2b row excluded).
        hits = mem.semantic_search("note", project_id="default", allowed_scopes=["user"])
        assert [h["key"] for h in hits] == ["remote/1"]

        # Local query sees ONLY local vector row (remote row excluded).
        mem._remote_retry_at = float("inf")
        hits = mem.semantic_search("note", project_id="default", allowed_scopes=["user"])
        assert [h["key"] for h in hits] == ["local/1"]

        # Unknown embedder tag with non-empty memory_vec_meta returns zero KNN hits (no silent mixing).
        mem._remote_retry_at = 0.0
        mem.embed_model = "other-model-v2"
        hits = mem.semantic_search("note", project_id="default", allowed_scopes=["user"])
        assert hits == []

        # Privacy default: forget() and purge_expired() scrub the FTS5 index exactly once, after COMMIT (outside the
        # write txn), so forgotten text never stays in the database file.
        def scrub_calls():
            return [(i, in_txn) for i, (sql, in_txn) in enumerate(executed) if sql == MS._FTS_SCRUB]

        executed.clear()
        assert mem.forget("remote/1")["forgotten"] is True
        calls = scrub_calls()
        assert [in_txn for _, in_txn in calls] == [False]
        assert calls[0][0] > [sql for sql, _ in executed].index("COMMIT")

        executed.clear()
        assert mem.purge_expired(now=time.time() + 120)["purged"] == 1
        calls = scrub_calls()
        assert [in_txn for _, in_txn in calls] == [False]
        assert calls[0][0] > [sql for sql, _ in executed].index("COMMIT")

        # optimize=False is an explicit opt-out: no scrub at all.
        mem.remember(key="temp/opt", value="gamma")
        executed.clear()
        assert mem.forget("temp/opt", optimize=False)["forgotten"] is True
        assert scrub_calls() == []

        mem.remember(key="temp/ttl", value="delta", ttl_seconds=60)
        executed.clear()
        assert mem.purge_expired(now=time.time() + 120, optimize=False)["purged"] == 1
        assert scrub_calls() == []

        # Explicit optimize_fts() helper runs it directly.
        executed.clear()
        assert mem.optimize_fts(checkpoint=True)["optimized"] is True
        assert [in_txn for sql, in_txn in executed if sql == MS._FTS_SCRUB] == [False]


def test_start_token_darwin_fallback(monkeypatch):
    # Patch only the `os` that storage reads (restored by monkeypatch). Patching the real os.name process-wide
    # makes pathlib/pytest crash under -v.
    monkeypatch.setattr(storage, "os", types.SimpleNamespace(name="posix", environ=os.environ))
    monkeypatch.setattr(storage.sys, "platform", "darwin")

    real_open = open

    def no_proc(path, *args, **kwargs):
        if str(path).startswith("/proc/"):
            raise FileNotFoundError(path)
        return real_open(path, *args, **kwargs)

    seen_cmds = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="Sat Dec 19 21:57:07 2026\n", stderr="")

    monkeypatch.setattr("builtins.open", no_proc)
    monkeypatch.setattr(storage.subprocess, "run", fake_run)
    assert _start_token(12345) == "Sat Dec 19 21:57:07 2026"
    assert seen_cmds[0][0] == ["ps", "-o", "lstart=", "-p", "12345"]
    assert seen_cmds[0][1]["env"]["LC_ALL"] == "C"

    # ps failure safely returns None.
    monkeypatch.setattr(storage.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a[0], 1, stdout="", stderr=""))
    assert _start_token(12345) is None

    # Non-Darwin POSIX never invokes ps when /proc/{pid}/stat is absent.
    monkeypatch.setattr(storage.sys, "platform", "linux")
    called = []
    monkeypatch.setattr(storage.subprocess, "run", lambda *a, **kw: called.append(a))
    assert _start_token(12345) is None
    assert called == []


def test_vault_credential_plumbing_and_peek(tmp_path, monkeypatch):
    plain_dir = tmp_path / "plain"
    with closing(Store(plain_dir)) as s:
        s.set(RL.LIVE.AMEND, {"version": 2, "canonical": True})
    assert peek_kv(plain_dir, RL.LIVE.AMEND) == {"version": 2, "canonical": True}
    assert RL._peek(plain_dir) == {"version": 2, "canonical": True}

    # HIVE_VAULT_PASSPHRASE is NOT applied when no vault.meta.json exists (never turns a new plain store into a vault).
    monkeypatch.setenv("HIVE_VAULT_PASSPHRASE", "env-secret")
    assert resolve_vault_credentials(tmp_path / "new-plain") == (None, None)
    assert resolve_vault_credentials(tmp_path / "new-plain", passphrase="explicit") == ("explicit", None)

    # Encrypted vault directory: env var resolves automatically when vault.meta.json exists.
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    (vault_dir / "vault.meta.json").write_text("{}", encoding="utf-8")
    (vault_dir / "hive.sqlite3").write_bytes(b"SQLCipher-bytes")
    assert resolve_vault_credentials(vault_dir) == ("env-secret", None)
    assert resolve_vault_credentials(vault_dir, recovery_code="ABCD") == (None, "ABCD")

    # resource_leases._peek never calls sqlite3.connect on an encrypted vault.
    def boom(*a, **kw):
        raise AssertionError("raw sqlite3.connect must not be called on encrypted vault")

    monkeypatch.setattr(sqlite3, "connect", boom)
    monkeypatch.delenv("HIVE_VAULT_PASSPHRASE", raising=False)
    assert RL._peek(vault_dir) is None  # missing passphrase -> clean None

    # Forwarding explicit passphrase/recovery_code through open_store, supervisor, console, work_orders.
    opened = []

    class _DummyStore:
        def __init__(self, root, passphrase=None, recovery_code=None):
            opened.append((Path(root), passphrase, recovery_code))

        def get(self, key, default=None):
            if key == RL.LIVE.AMEND:
                return {"version": 2, "canonical": True}
            return default

        def close(self):
            pass

    monkeypatch.setattr(storage, "Store", _DummyStore)
    assert RL._peek(vault_dir, passphrase="pw1") == {"version": 2, "canonical": True}
    assert opened[-1] == (vault_dir, "pw1", None)

    assert sup_mod._with(vault_dir, lambda st: "ok", passphrase="pw2") == "ok"
    assert opened[-1] == (vault_dir, "pw2", None)

    assert wo_mod._with(vault_dir, lambda st: "ok", recovery_code="rc1") == "ok"
    assert opened[-1] == (vault_dir, None, "rc1")

    c = console_mod.Console.__new__(console_mod.Console)
    c.root = vault_dir
    c._passphrase = "pw3"
    c._recovery_code = None
    with c.store():
        pass
    assert opened[-1] == (vault_dir, "pw3", None)


def test_pyproject_declares_vault_optional_dependencies():
    import tomllib

    data = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    vault = data["project"]["optional-dependencies"]["vault"]
    assert set(vault) == {"cryptography", "sqlcipher3", "sqlite-vec"}
