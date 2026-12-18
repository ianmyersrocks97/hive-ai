"""HV4-01..03 + Focus 3.1: encrypted Store, bitemporal signed memory, forget/TTL purge, <1 s rollback."""
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest

from hive import encrypted_sqlite as ES
from hive.memory_store import MemoryStore
from hive.storage import Store

PW = "correct horse battery staple"


def _grep(root: Path, *needles: str) -> list[str]:
    """Every file under root whose raw bytes contain a needle (DB, -wal, -shm, artifacts, vault meta)."""
    hits = []
    for p in Path(root).rglob("*"):
        if p.is_file():
            data = p.read_bytes()
            hits += [f"{p.name}:{n}" for n in needles if n.encode("utf-8") in data]
    return hits


def _stock_sqlite_refuses(path: Path) -> bool:
    conn = sqlite3.connect(path)
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return False
    except sqlite3.DatabaseError:
        return True
    finally:
        conn.close()


def _no_open_handle(path: Path) -> bool:
    moved = path.with_name(path.name + ".moved")
    os.replace(path, moved)   # Windows refuses while any handle is open (WinError 32)
    os.replace(moved, path)
    return True


def test_encryption_at_rest_unreadable_by_stock_sqlite(tmp_path):
    root = tmp_path / "vault"
    with closing(Store(root, passphrase=PW)) as s:
        assert s.is_encrypted and s.recovery_code
        mem = MemoryStore(s)
        out = mem.remember(key="health/note", value="SECRET-PLUM-4471 allergy", scope="user")
        assert out["verified_sig"] and out["commit_id"]
        ref = s.put_artifact({"note": "SECRET-PLUM-4471"})
        assert ref.endswith(".enc") and s.read_artifact(ref) == {"note": "SECRET-PLUM-4471"}
        assert _grep(root, "SECRET-PLUM-4471", PW, s.recovery_code) == []   # live DB, WAL and blobs
        code = s.recovery_code
    assert not list((root / "artifacts").glob("*.json")) and len(list((root / "artifacts").glob("*.enc"))) == 2
    assert _stock_sqlite_refuses(root / "hive.sqlite3")
    assert _grep(root, "SECRET-PLUM-4471", PW, code, ES.normalize_recovery_code(code)) == []
    with closing(Store(root, passphrase=PW)) as s:
        with pytest.raises(ValueError):   # plaintext artifact refs are refused in an encrypted store
            s.read_artifact("artifacts/" + "0" * 64 + ".json")
        blob = root / ref
        blob.write_bytes(blob.read_bytes()[:-1] + bytes([blob.read_bytes()[-1] ^ 1]))
        with pytest.raises(PermissionError):   # AEAD tamper detection
            s.read_artifact(ref)
        plain = s.export_plaintext_db(tmp_path / "exit.sqlite3")   # HV4-11 graceful exit
    conn = sqlite3.connect(plain)
    try:
        assert "SECRET-PLUM-4471" in conn.execute("SELECT value_json FROM memory_entries").fetchone()[0]
    finally:
        conn.close()


def test_wrong_passphrase_fails_closed_rotation_and_recovery(tmp_path):
    root = tmp_path / "vault"
    with closing(Store(root, passphrase=PW)) as s:
        code = s.recovery_code
        MemoryStore(s).remember(key="k", value="kept across rekeys")
        ref = s.put_artifact({"blob": 1})
    db = root / "hive.sqlite3"
    with pytest.raises(PermissionError):
        Store(root)   # vault exists: no silent plaintext fallback
    with pytest.raises(PermissionError):
        Store(root, passphrase="wrong")
    with pytest.raises(PermissionError):
        Store(root, recovery_code="AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH")
    with pytest.raises(PermissionError):   # direct open with a wrong raw key closes its handle before raising
        ES.open_encrypted_sqlite(db, "ab" * 32)
    assert _no_open_handle(db)
    with pytest.raises(ValueError):
        Store(tmp_path / "plain-then-encrypt").close() or Store(tmp_path / "plain-then-encrypt", passphrase=PW)

    with closing(Store(root, passphrase=PW)) as s:
        with pytest.raises(PermissionError):
            s.rotate_passphrase("wrong", "new pass 2")
        s.rotate_passphrase(PW, "new pass 2")
    with pytest.raises(PermissionError):
        Store(root, passphrase=PW)
    with closing(Store(root, passphrase="new pass 2")) as s:   # same DB + blobs, only the DEK wrap changed
        assert s.read_artifact(ref) == {"blob": 1}
        assert s.db.execute("SELECT value_json FROM memory_entries WHERE key='k'").fetchone()[0] == '"kept across rekeys"'
    with closing(Store(root, recovery_code=code.lower().replace("-", " "))) as s:   # printed code, typed loosely
        s.unlock_with_recovery(code, "after recovery")
    with closing(Store(root, passphrase="after recovery")) as s:
        assert s.read_artifact(ref) == {"blob": 1}
        assert MemoryStore(s).semantic_search("rekeys", project_id="default", allowed_scopes=["user"])[0]["key"] == "k"
    assert PW not in (root / ES.VAULT_META).read_text() and code not in (root / ES.VAULT_META).read_text()


def test_bitemporal_scope_prefilter_signatures_and_atomic_rollback(tmp_path):
    with closing(Store(tmp_path / "s")) as s:   # unencrypted Store: sqlite-vec loads lazily on first HV4 call
        assert not s.is_encrypted
        mem = MemoryStore(s)
        c1 = mem.remember(key="pref/color", value="favourite colour is teal", project_id="A")
        c2 = mem.remember(key="pref/color", value="favourite colour is orange", project_id="A")
        mem.remember(key="team/color", value="team colour is orange", project_id="A", scope="team")
        mem.remember(key="b/color", value="favourite colour is orange", project_id="B")
        hist = s.db.execute("SELECT * FROM memory_entry_history WHERE key='pref/color' ORDER BY hid").fetchall()
        assert hist[0]["valid_to"] is not None and hist[0]["superseded_by"] == c2["commit_id"]
        assert hist[1]["valid_to"] is None and hist[1]["superseded_by"] is None
        row = s.db.execute("SELECT * FROM memory_entries WHERE key='pref/color'").fetchone()
        assert row["value_json"] == '"favourite colour is orange"' and row["valid_to"] is None and mem.verify_entry(row)

        hits = mem.semantic_search("orange colour", project_id="A", allowed_scopes=["user"])
        assert [h["key"] for h in hits] == ["pref/color"] and hits[0]["verified_sig"]
        assert {h["key"] for h in mem.semantic_search("orange colour", project_id="A", allowed_scopes=["user", "team"])} == {"pref/color", "team/color"}
        assert mem.semantic_search("orange colour", project_id="C", allowed_scopes=["user", "team"]) == []
        assert mem.semantic_search("orange colour", project_id="A", allowed_scopes=["family"]) == []
        assert mem.semantic_search("orange colour", project_id="A", allowed_scopes=[]) == []
        with pytest.raises(ValueError):   # a key never moves across projects
            mem.remember(key="pref/color", value="x", project_id="B")

        # kill mid-rollback: the transaction leaves the old state, never a mix
        mem._index, real = (lambda pairs: (_ for _ in ()).throw(RuntimeError("crash"))), mem._index
        with pytest.raises(RuntimeError):
            mem.rollback(c1["commit_id"])
        mem._index = real
        assert s.db.execute("SELECT value_json FROM memory_entries WHERE key='pref/color'").fetchone()[0] == '"favourite colour is orange"'
        rb = mem.rollback(c1["commit_id"])
        assert rb["restored"] == 1 and rb["closed"] == 2   # team/color and b/color did not exist at c1
        assert [h["value"] for h in mem.semantic_search("colour", project_id="A", allowed_scopes=["user", "team"])] == ["favourite colour is teal"]

        # tamper: edited payload, then a re-signature by a foreign key, are both rejected and hidden from search
        s.db.execute("""UPDATE memory_entries SET value_json='"favourite colour is evil"' WHERE key='pref/color'""")
        assert not mem.verify_entry(s.db.execute("SELECT * FROM memory_entries WHERE key='pref/color'").fetchone())
        assert mem.semantic_search("colour", project_id="A", allowed_scopes=["user"]) == []
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        forged = MemoryStore(s, signing_key=Ed25519PrivateKey.generate())
        forged._hv4()
        r = dict(s.db.execute("SELECT * FROM memory_entries WHERE key='pref/color'").fetchone())
        s.db.execute("UPDATE memory_entries SET ed25519_sig=?, signer_pub=? WHERE key='pref/color'", (forged._sign(r), forged._pub))
        assert not mem.verify_entry(s.db.execute("SELECT * FROM memory_entries WHERE key='pref/color'").fetchone())
        assert mem.semantic_search("colour", project_id="A", allowed_scopes=["user"]) == []
    with closing(Store(tmp_path / "s2")) as s2, pytest.raises(ValueError):   # embeddings never leave the machine
        MemoryStore(s2, embed_endpoint="http://example.com/v1/embeddings")


@pytest.mark.parametrize("encrypted", [False, True], ids=["plain", "encrypted"])
def test_forget_and_ttl_purge_leave_zero_hits(tmp_path, encrypted):
    root = tmp_path / "s"
    secret, ttl_secret = "xqzsecrettoken quokka", "marmotttlsecret wombat"
    with closing(Store(root, passphrase=PW) if encrypted else Store(root)) as s:
        mem = MemoryStore(s)
        for i in range(50):
            mem.remember_batch([{"key": f"filler/{i}", "value": f"ordinary note {i}"}])
        base = mem.remember(key="diary/1", value=secret + " first draft")
        mem.remember(key="diary/1", value=secret + " second draft")
        mem.remember(key="diary/2", value=ttl_secret, ttl_seconds=60)
        ids = [r[0] for r in s.db.execute("SELECT id FROM memory_entries WHERE key IN ('diary/1','diary/2')")]
        refs = [r[0] for r in s.db.execute("SELECT artifact_ref FROM memory_entry_history WHERE key IN ('diary/1','diary/2')")]
        assert len(refs) == 3 and all((root / r).exists() for r in refs)
        assert mem.semantic_search("xqzsecrettoken", project_id="default", allowed_scopes=["user"])

        f = mem.forget("diary/1")
        p = mem.purge_expired(now=time.time() + 3600)
        assert f["forgotten"] and f["artifacts_unlinked"] == 2 and p["purged"] == 1 and p["artifacts_unlinked"] == 1
        assert f["wal_checkpoint"][0] == 0 and p["wal_checkpoint"][0] == 0   # TRUNCATE not blocked
        wal = root / "hive.sqlite3-wal"
        assert not wal.exists() or wal.stat().st_size == 0   # deleted bytes do not linger in the WAL
        rb = mem.rollback(base["commit_id"])   # tombstoned and purged keys never resurrect
        assert rb["restored"] == 0

        db = s.db
        for tok in ("xqzsecrettoken", "marmotttlsecret"):
            assert db.execute("SELECT count(*) FROM memory_entries WHERE value_json LIKE ?", (f"%{tok}%",)).fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM memory_entry_history WHERE value_json LIKE ?", (f"%{tok}%",)).fetchone()[0] == 0
            assert db.execute("SELECT rowid FROM memory_fts WHERE memory_fts MATCH ?", (tok,)).fetchall() == []
            assert mem.semantic_search(tok, project_id="default", allowed_scopes=["user"]) == [] or \
                all(tok not in str(h["value"]) for h in mem.semantic_search(tok, project_id="default", allowed_scopes=["user"]))
        assert db.execute(f"SELECT count(*) FROM memory_vec WHERE entry_rowid IN ({','.join('?' * len(ids))})", ids).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM memory_tombstones WHERE key_sha256 LIKE 'diary%'").fetchone()[0] == 0
        assert not any((root / r).exists() for r in refs)
        assert _grep(root, "xqzsecrettoken", "marmotttlsecret") == []   # DB, WAL, shm, artifacts: raw bytes
        assert len(mem.semantic_search("ordinary note", project_id="default", allowed_scopes=["user"], limit=5)) == 5
    assert _grep(root, "xqzsecrettoken", "marmotttlsecret") == []


def test_rollback_1k_changed_rows_in_100k_store_under_1s(tmp_path):
    with closing(Store(tmp_path / "bench", passphrase=PW)) as s:
        mem = MemoryStore(s)
        t0 = time.perf_counter()
        base = mem.remember_batch([{"key": f"k/{i}", "value": f"base value {i} lorem",
                                    **({"ttl_seconds": 3600} if i >= 99_995 else {})} for i in range(100_000)])
        insert_s = time.perf_counter() - t0
        changed = list(range(0, 100_000, 100))   # 1,000 keys, modified across 10 later commits
        for c in range(10):
            mem.remember_batch([{"key": f"k/{i}", "value": f"changed value {i} commit {c}"} for i in changed[c * 100:(c + 1) * 100]])
        forgotten = ["k/0", "k/100", "k/200", "k/7", "k/8"]   # three changed, two unchanged
        for k in forgotten:
            assert mem.forget(k)["forgotten"]
        assert mem.purge_expired(now=time.time() + 7200)["purged"] == 5   # k/99995..k/99999

        t0 = time.perf_counter()
        rb = mem.rollback(base["commit_id"])
        elapsed = time.perf_counter() - t0
        assert elapsed < 1.0, elapsed
        assert rb["restored"] == 997 and rb["closed"] == 0

        db = s.db
        active = db.execute("SELECT count(*) FROM memory_entries WHERE valid_to IS NULL AND tombstone=0").fetchone()[0]
        assert active == 100_000 - 10
        for i in changed[3:]:
            if i in (300, 5000, 99_900):
                r = db.execute("SELECT * FROM memory_entries WHERE key=?", (f"k/{i}",)).fetchone()
                assert r["value_json"] == f'"base value {i} lorem"' and r["commit_id"] == base["commit_id"] and mem.verify_entry(r)
        assert db.execute("SELECT count(*) FROM memory_entries WHERE value_json LIKE '%changed value%'").fetchone()[0] == 0
        gone = forgotten + [f"k/{i}" for i in range(99_995, 100_000)]
        assert db.execute(f"SELECT count(*) FROM memory_entries WHERE key IN ({','.join('?' * len(gone))})", gone).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM memory_fts").fetchone()[0] == active
        assert db.execute("SELECT count(*) FROM memory_vec").fetchone()[0] == active
        assert [h["key"] for h in mem.semantic_search("base value 300 lorem", project_id="default", allowed_scopes=["user"], limit=1)] == ["k/300"]
        print(f"\nHV4-03 bench: insert 100k {insert_s:.2f}s, rollback 1k-changed {elapsed * 1000:.1f} ms")
