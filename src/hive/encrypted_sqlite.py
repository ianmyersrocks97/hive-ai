"""HV4-01: encryption at rest for the HIVE Store (SQLCipher 4 + AES-256-GCM artifact blobs).

Key model (owner ruling Q3): one passphrase per profile plus a printed recovery code; no shared family key.
A random 32-byte data key (DEK) is wrapped twice in `vault.meta.json` (once under a PBKDF2 key from the
passphrase, once under a PBKDF2 key from the recovery code), each slot with its own random salt. Only
salts and wrapped DEKs are written; never a passphrase, recovery code or raw key. Rotating the passphrase
or recovering re-wraps the DEK, so the database and every encrypted artifact stay as they are.
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import uuid
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

VAULT_META = "vault.meta.json"
KDF_ITERATIONS = 600_000   # OWASP 2023 figure for PBKDF2-HMAC-SHA256
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")


def derive_key(secret: str, salt: bytes, iterations: int = KDF_ITERATIONS) -> bytes:
    """PBKDF2-HMAC-SHA256 -> 32-byte key-encryption key."""
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations).derive(secret.encode("utf-8"))


def subkey(dek: bytes, label: str) -> bytes:
    """Independent 32-byte subkeys of the DEK (one for SQLCipher, one for artifact blobs)."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"hive-vault:" + label.encode()).derive(dek)


def encrypt_blob(dek: bytes, plaintext: bytes, *, aad: bytes) -> bytes:
    """AES-256-GCM; output = 12-byte random nonce || ciphertext+tag."""
    nonce = os.urandom(12)
    return nonce + AESGCM(dek).encrypt(nonce, plaintext, aad)


def decrypt_blob(dek: bytes, blob: bytes, *, aad: bytes) -> bytes:
    """Raises PermissionError on a wrong key, wrong AAD or any tampering."""
    if len(blob) < 12 + 16:
        raise PermissionError("encrypted blob too short")
    try:
        return AESGCM(dek).decrypt(blob[:12], blob[12:], aad)
    except InvalidTag:
        raise PermissionError("blob authentication failed (wrong key or tampered)") from None


# ---- recovery code ---------------------------------------------------------------------------

def new_recovery_code() -> str:
    """160 random bits as base32 in groups of four, for printing at setup."""
    raw = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in str(code).upper() if ch.isalnum())


# ---- vault metadata (salts + wrapped DEK copies only) ------------------------------------------

def _b64(b: bytes) -> str: return base64.b64encode(b).decode("ascii")
def _unb64(s: str) -> bytes: return base64.b64decode(s.encode("ascii"))


def _wrap(dek: bytes, secret: str, slot: str, iterations: int) -> dict:
    salt = os.urandom(16)
    return {"salt": _b64(salt), "wrapped_dek": _b64(encrypt_blob(derive_key(secret, salt, iterations), dek, aad=b"hive-vault-dek:" + slot.encode()))}


def _unwrap(meta: dict, secret: str, slot: str) -> bytes:
    rec = meta["slots"][slot]
    kek = derive_key(secret, _unb64(rec["salt"]), meta["iterations"])
    try:
        return decrypt_blob(kek, _unb64(rec["wrapped_dek"]), aad=b"hive-vault-dek:" + slot.encode())
    except PermissionError:
        raise PermissionError(f"wrong {slot.replace('_', ' ')}") from None


def _write_meta(path: Path, meta: dict) -> None:
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, sort_keys=True); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def create_vault(root: Path, passphrase: str, *, iterations: int = KDF_ITERATIONS) -> tuple[bytes, str]:
    """New random DEK wrapped under the passphrase and a fresh recovery code. Returns (dek, recovery_code)."""
    if not isinstance(passphrase, str) or not passphrase:
        raise ValueError("passphrase must be a non-empty string")
    dek, code = secrets.token_bytes(32), new_recovery_code()
    meta = {"schema": "hive-vault-v1", "kdf": "pbkdf2-sha256", "iterations": iterations, "cipher": "sqlcipher4+aes-256-gcm",
            "slots": {"passphrase": _wrap(dek, passphrase, "passphrase", iterations),
                      "recovery_code": _wrap(dek, normalize_recovery_code(code), "recovery_code", iterations)}}
    _write_meta(Path(root) / VAULT_META, meta)
    return dek, code


def read_meta(root: Path) -> dict:
    return json.loads((Path(root) / VAULT_META).read_text(encoding="utf-8"))


def unlock_vault(root: Path, *, passphrase: str | None = None, recovery_code: str | None = None) -> bytes:
    meta = read_meta(root)
    if passphrase is not None:
        return _unwrap(meta, passphrase, "passphrase")
    if recovery_code is not None:
        return _unwrap(meta, normalize_recovery_code(recovery_code), "recovery_code")
    raise PermissionError("encrypted vault: passphrase or recovery code required")


def rewrap_passphrase(root: Path, dek: bytes, new_passphrase: str) -> None:
    """Replace the passphrase slot only; the DB key, blobs and recovery slot stay unchanged."""
    if not isinstance(new_passphrase, str) or not new_passphrase:
        raise ValueError("passphrase must be a non-empty string")
    meta = read_meta(root)
    meta["slots"]["passphrase"] = _wrap(dek, new_passphrase, "passphrase", meta["iterations"])
    _write_meta(Path(root) / VAULT_META, meta)


# ---- SQLCipher connection ----------------------------------------------------------------------

def open_encrypted_sqlite(path, key_hex_or_passphrase: str, *, load_vec: bool = True, timeout: float = 30):
    """Open (or create) a SQLCipher 4 database. A 64-hex-char string is a raw key; anything else is a
    passphrase run through SQLCipher's own KDF. Fails closed: a wrong key raises PermissionError and the
    handle is closed before raising (no leaked file handle on Windows)."""
    from sqlcipher3 import dbapi2
    if not isinstance(key_hex_or_passphrase, str) or not key_hex_or_passphrase:
        raise ValueError("key or passphrase required")
    if _HEX64.fullmatch(key_hex_or_passphrase):
        pragma = "PRAGMA key = \"x'%s'\"" % key_hex_or_passphrase.lower()
    else:
        pragma = "PRAGMA key = '%s'" % key_hex_or_passphrase.replace("'", "''")
    conn = dbapi2.connect(str(path), timeout=timeout, isolation_level=None)
    try:
        conn.execute("PRAGMA cipher_log_level = NONE")   # a wrong key is reported by the PermissionError below, not stderr
        conn.execute(pragma)
        conn.execute("PRAGMA cipher_compatibility = 4")
        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except dbapi2.DatabaseError:
            raise PermissionError("wrong key or not an encrypted HIVE database") from None
        conn.execute("PRAGMA journal_mode = WAL")
        if load_vec:
            import sqlite_vec
            conn.enable_load_extension(True)
            try:
                sqlite_vec.load(conn)
            finally:
                conn.enable_load_extension(False)
        conn.row_factory = dbapi2.Row
        return conn
    except BaseException:
        conn.close()
        raise


def export_plaintext_sqlite(encrypted_conn_or_path, dest, key_hex_or_passphrase: str | None = None) -> Path:
    """HV4-11 Graceful Exit: write a plaintext SQLite copy (sqlcipher_export). `dest` must not exist.
    Pass an open SQLCipher connection, or a path plus its key."""
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(dest)
    own = not hasattr(encrypted_conn_or_path, "execute")
    conn = open_encrypted_sqlite(encrypted_conn_or_path, key_hex_or_passphrase) if own else encrypted_conn_or_path
    try:
        conn.execute("ATTACH DATABASE ? AS plaintext KEY ''", (str(dest),))
        try:
            conn.execute("SELECT sqlcipher_export('plaintext')")
        finally:
            conn.execute("DETACH DATABASE plaintext")
    finally:
        if own:
            conn.close()
    return dest
