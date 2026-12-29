import hashlib, hmac, json, os, re, sqlite3, subprocess, sys, uuid
from pathlib import Path

ACTIVE = {'RUNNING', 'VERIFYING', 'REVIEWING'}
TERMINAL = {'PROMOTED', 'REJECTED', 'RETRY_READY', 'BLOCKED'}
TRANSITIONS = {'QUEUED': {'RUNNING'}, 'RUNNING': {'VERIFYING', 'RETRY_READY', 'BLOCKED'}, 'VERIFYING': {'REVIEWING', 'RETRY_READY', 'BLOCKED'}, 'REVIEWING': TERMINAL, 'RETRY_READY': {'QUEUED'}}

def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)

def _alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return True
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return kernel.GetLastError() != 87  # Unknown or inaccessible means alive.
        code = ctypes.c_ulong()
        try:
            return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True

def _start_token(pid):
    """Process creation time of `pid` as a string (Windows GetProcessTimes; POSIX /proc/<pid>/stat field 22; Darwin ps lstart); None when it cannot be read (e.g. access denied)."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes as w
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(w.FILETIME)] * 4
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            created, *rest = (w.FILETIME() for _ in range(4))
            if not kernel.GetProcessTimes(handle, ctypes.byref(created), *(ctypes.byref(x) for x in rest)):
                return None
            return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
        finally:
            kernel.CloseHandle(handle)
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8') as f:
            return f.read().rsplit(')', 1)[1].split()[19]
    except FileNotFoundError:
        if sys.platform == 'darwin':
            try:
                out = subprocess.run(
                    ['ps', '-o', 'lstart=', '-p', str(pid)],
                    capture_output=True, text=True, timeout=5, check=False,
                    env=dict(os.environ, LC_ALL='C'),
                )
                token = out.stdout.strip()
                if out.returncode == 0 and token:
                    return token
            except (OSError, subprocess.SubprocessError):
                return None
        return None
    except (OSError, IndexError):
        return None

def _lease_alive(pid, token, heartbeat_at, now, stale_s):
    """A lease holder is alive when its pid is alive AND its start time equals the stored token (a reused pid has another start time).
    When the token cannot be confirmed (none stored, or unreadable: access-denied stays "alive" as in _alive) only the heartbeat decides:
    dead once heartbeat_at is older than stale_s."""
    if not _alive(pid):
        return False
    cur = _start_token(pid)
    if token and cur:
        return token == cur
    return heartbeat_at is None or now - heartbeat_at <= stale_s

_ARTIFACT_REF = re.compile(r'artifacts/[0-9a-f]{64}\.(json|enc)')

def resolve_vault_credentials(root, *, passphrase=None, recovery_code=None):
    """Forward explicit credentials, or fall back to HIVE_VAULT_PASSPHRASE only when an encrypted vault already exists."""
    if passphrase is None and recovery_code is None and (Path(root) / 'vault.meta.json').is_file():
        passphrase = os.environ.get('HIVE_VAULT_PASSPHRASE') or None
    return passphrase, recovery_code

def open_store(root, *, passphrase=None, recovery_code=None):
    """Open a Store using explicit vault credentials or HIVE_VAULT_PASSPHRASE for existing encrypted vaults."""
    passphrase, recovery_code = resolve_vault_credentials(root, passphrase=passphrase, recovery_code=recovery_code)
    return Store(root, passphrase=passphrase, recovery_code=recovery_code)

def peek_kv(root, key, *, passphrase=None, recovery_code=None, timeout=5):
    """Read one kv entry without creating a store. Encrypted vaults require credentials (or HIVE_VAULT_PASSPHRASE) and fail to None when locked."""
    root = Path(root)
    db_path = root / 'hive.sqlite3'
    if not db_path.is_file():
        return None
    if (root / 'vault.meta.json').is_file():
        try:
            s = open_store(root, passphrase=passphrase, recovery_code=recovery_code)
        except (PermissionError, ImportError, OSError, sqlite3.Error, ValueError):
            return None
        try:
            return s.get(key)
        except (sqlite3.Error, ValueError):
            return None
        finally:
            s.close()
    try:
        db = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=timeout)
        try:
            row = db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        finally:
            db.close()
        return json.loads(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None

class ArtifactReader:
    """The read half of Store's artifacts. Every view that reads them inherits this, so the state read_artifact needs is set in one place."""
    def _init_reader(self, root):
        self.root = Path(root)
        self.artifacts = self.root / 'artifacts'
        self.encrypted, self.recovery_code, self._dek, self._vec_loaded = False, None, None, False
        self._cached_blob_key, self._cached_name_key = None, None
    def _read_only(self, root):
        """For a view that must not write: it has no way to unlock a vault, so it says so instead of failing later."""
        self._init_reader(root)
        if (self.root / 'vault.meta.json').exists(): raise PermissionError('encrypted vault: read-only views cannot unlock it')
    @property
    def is_encrypted(self): return self.encrypted
    def _blob_key(self):
        if self._cached_blob_key is None:
            from .encrypted_sqlite import subkey
            self._cached_blob_key = subkey(self._dek, 'artifacts')
        return self._cached_blob_key
    def _artifact_name_key(self):
        blob_key = self._blob_key()
        if self._cached_name_key is None or self._cached_name_key[0] is not blob_key:
            self._cached_name_key = (blob_key, hmac.new(blob_key, b'hive-artifact-name-v1', hashlib.sha256).digest())
        return self._cached_name_key[1]
    def _artifact_name(self, data):
        return hmac.new(self._artifact_name_key(), data, hashlib.sha256).hexdigest()
    def _artifact_path(self, ref):
        if not isinstance(ref, str) or not _ARTIFACT_REF.fullmatch(ref):
            raise ValueError('invalid artifact reference')
        path = self.root / ref
        if path.is_symlink() or self.artifacts.is_symlink(): raise ValueError('artifact symlink refused')
        return path
    def read_artifact(self, ref):
        path = self._artifact_path(ref)
        if ref.endswith('.json') and self.encrypted: raise ValueError('plaintext artifact refused in an encrypted store')
        if ref.endswith('.enc') and not self.encrypted: raise ValueError('encrypted artifact needs an unlocked vault')
        data = path.read_bytes()
        if self.encrypted:
            from .encrypted_sqlite import decrypt_blob
            data = decrypt_blob(self._blob_key(), data, aad=path.stem.encode('ascii'))
            expected_hmac = self._artifact_name(data)
            if not hmac.compare_digest(expected_hmac, path.stem) and not hmac.compare_digest(hashlib.sha256(data).hexdigest(), path.stem):
                raise ValueError('artifact digest mismatch')
        elif hashlib.sha256(data).hexdigest() != path.stem:
            raise ValueError('artifact digest mismatch')
        return json.loads(data)
class Store(ArtifactReader):
    def __init__(self, root, *, passphrase=None, recovery_code=None):
        """passphrase/recovery_code None (and no vault on disk): the unencrypted legacy store, unchanged.
        Otherwise HV4-01 encrypted mode: SQLCipher DB + AES-GCM `artifacts/<hmac-sha256>.enc`, fail-closed."""
        self._init_reader(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.artifacts.mkdir(exist_ok=True)
        db_path = self.root / 'hive.sqlite3'
        has_vault = (self.root / 'vault.meta.json').exists()
        # Every open goes through here: a bare Store() on an existing vault gets the same env fallback as open_store().
        passphrase, recovery_code = resolve_vault_credentials(self.root, passphrase=passphrase, recovery_code=recovery_code)
        if passphrase is None and recovery_code is None:
            if has_vault: raise PermissionError('encrypted vault: passphrase or recovery code required')
            self.db = sqlite3.connect(db_path, timeout=30, isolation_level=None)
            self.db.row_factory = sqlite3.Row
            self.db.execute('PRAGMA journal_mode=WAL')
        else:
            from . import encrypted_sqlite as ES
            if has_vault:
                self._dek = ES.unlock_vault(self.root, passphrase=passphrase, recovery_code=recovery_code)
            elif db_path.exists():
                raise ValueError('an unencrypted store already exists here; encrypting it in place is not supported')
            elif passphrase is None:
                raise PermissionError('a new encrypted vault needs a passphrase (the recovery code is issued at creation)')
            else:
                self._dek, self.recovery_code = ES.create_vault(self.root, passphrase)   # print once, never stored
            self.db = ES.open_encrypted_sqlite(db_path, ES.subkey(self._dek, 'sqlcipher').hex(), load_vec=True)
            self.encrypted = self._vec_loaded = True
        self.db.executescript('''CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, spec TEXT NOT NULL, state TEXT NOT NULL, owner TEXT, generation INTEGER NOT NULL DEFAULT 0, pid INTEGER, result TEXT); CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, state TEXT NOT NULL, detail TEXT); CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);''')
    def ensure_vec(self):
        """Load sqlite-vec into the Store connection on first need (unencrypted mode loads lazily so plain
        Store users never import it)."""
        if not self._vec_loaded:
            import sqlite_vec
            self.db.enable_load_extension(True)
            try: sqlite_vec.load(self.db)
            finally: self.db.enable_load_extension(False)
            self._vec_loaded = True
    def put_artifact(self, value):
        data = _json(value).encode('utf-8')
        digest = self._artifact_name(data) if self.encrypted else hashlib.sha256(data).hexdigest()
        ext = '.enc' if self.encrypted else '.json'
        target = self.artifacts / (digest + ext)
        if not target.exists():
            if self.encrypted:
                from .encrypted_sqlite import encrypt_blob
                data = encrypt_blob(self._blob_key(), data, aad=digest.encode('ascii'))
            temp = self.artifacts / (uuid.uuid4().hex + '.tmp')
            try:
                with temp.open('xb') as f:
                    f.write(data); f.flush(); os.fsync(f.fileno())
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
        return 'artifacts/' + digest + ext
    def unlink_artifact(self, ref):
        """TTL/tombstone cleanup of one artifact blob (missing is fine)."""
        self._artifact_path(ref).unlink(missing_ok=True)
    def _need_vault(self):
        if not self.encrypted: raise ValueError('store is not encrypted')
    def rotate_passphrase(self, old_passphrase, new_passphrase):
        """Re-wrap the DEK under a new passphrase; the DB and every artifact stay as they are."""
        from . import encrypted_sqlite as ES
        self._need_vault()
        if ES.unlock_vault(self.root, passphrase=old_passphrase) != self._dek: raise PermissionError('vault key mismatch')
        ES.rewrap_passphrase(self.root, self._dek, new_passphrase)
    def unlock_with_recovery(self, recovery_code, new_passphrase):
        """Forgotten passphrase: prove the printed recovery code, then set a new passphrase."""
        from . import encrypted_sqlite as ES
        self._need_vault()
        if ES.unlock_vault(self.root, recovery_code=recovery_code) != self._dek: raise PermissionError('vault key mismatch')
        ES.rewrap_passphrase(self.root, self._dek, new_passphrase)
    def export_plaintext_db(self, dest_path):
        """HV4-11 Graceful Exit: plaintext SQLite copy of the whole Store DB at `dest_path` (must not exist)."""
        dest = Path(dest_path)
        if self.encrypted:
            from .encrypted_sqlite import export_plaintext_sqlite
            return export_plaintext_sqlite(self.db, dest)
        if dest.exists(): raise FileExistsError(dest)
        out = sqlite3.connect(dest)
        try: self.db.backup(out)
        finally: out.close()
        return dest
    def enqueue(self, spec):
        job_id = uuid.uuid4().hex
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.db.execute('INSERT INTO jobs(id,spec,state) VALUES (?,?,?)', (job_id, _json(spec), 'QUEUED'))
            self.db.execute('INSERT INTO events(job_id,state) VALUES (?,?)', (job_id, 'QUEUED'))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK'); raise
        return job_id
    def claim(self, owner, job_id=None):
        if not owner: raise ValueError('owner required')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            if job_id is None:
                # Typed side-jobs (spec.kind, e.g. ooda_experiment) are claimed only by id, never by the shared worker loop.
                row = self.db.execute("SELECT id FROM jobs WHERE state='QUEUED' AND json_extract(spec,'$.kind') IS NULL ORDER BY rowid LIMIT 1").fetchone()
            else:
                row = self.db.execute("SELECT id FROM jobs WHERE state='QUEUED' AND id=?", (job_id,)).fetchone()
            if row is None:
                self.db.execute('COMMIT'); return None
            self.db.execute("UPDATE jobs SET state='RUNNING',owner=?,generation=generation+1,pid=? WHERE id=?", (owner, os.getpid(), row['id']))
            self.db.execute('INSERT INTO events(job_id,state,detail) VALUES (?,?,?)', (row['id'], 'RUNNING', _json({'owner':owner})))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK'); raise
        return self.get_job(row['id'])
    def transition(self, job_id, state, detail=None, owner=None, generation=None):
        if state == 'RUNNING': raise ValueError('use claim to atomically assign ownership')
        self._change(job_id, state, detail, owner, generation, None, False)
    def enqueue_once(self, key, spec):
        """Exactly one successor per parent cycle, including crash replay."""
        self.db.execute('BEGIN IMMEDIATE')
        try:
            existing = self.get('enqueue:' + key)
            if existing:
                self.db.execute('COMMIT'); return existing
            job_id = uuid.uuid4().hex
            self.db.execute('INSERT INTO jobs(id,spec,state) VALUES (?,?,?)', (job_id, _json(spec), 'QUEUED'))
            self.db.execute('INSERT INTO events(job_id,state) VALUES (?,?)', (job_id, 'QUEUED'))
            self.set('enqueue:' + key, job_id)
            self.db.execute('COMMIT'); return job_id
        except BaseException:
            self.db.execute('ROLLBACK'); raise
    def finish(self, job_id, state, result, owner, generation):
        if state not in TERMINAL: raise ValueError('finish requires terminal state')
        self._change(job_id, state, None, owner, generation, result, True)
    def _change(self, job_id, state, detail, owner, generation, result, finishing):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row = self.db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row is None: raise KeyError(job_id)
            if state not in TRANSITIONS.get(row['state'], set()): raise ValueError('invalid transition')
            if row['state'] in ACTIVE and (not owner or owner != row['owner'] or generation != row['generation']): raise PermissionError('stale or unauthorized worker')
            self.db.execute('UPDATE jobs SET state=?, result=CASE WHEN ? THEN ? ELSE result END WHERE id=?', (state, finishing, _json(result) if finishing else None, job_id))
            self.db.execute('INSERT INTO events(job_id,state,detail) VALUES (?,?,?)', (job_id, state, _json(detail) if detail is not None else None))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK'); raise
    def recover(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            rows = self.db.execute("SELECT * FROM jobs WHERE state IN ('RUNNING','VERIFYING','REVIEWING')").fetchall()
            recovered = []
            for row in rows:
                if not _alive(row['pid']):
                    self.db.execute("UPDATE jobs SET state='QUEUED',owner=NULL,pid=NULL,generation=generation+1 WHERE id=?", (row['id'],))
                    self.db.execute("INSERT INTO events(job_id,state,detail) VALUES (?,'QUEUED',?)", (row['id'], _json({'recovered':True})))
                    recovered.append(row['id'])
            # Recovery and its conservative time debit must commit together.
            # CLI resume also calls this method; requeuing first would otherwise
            # hide the interrupted reservation from the next executor.
            inflight = self.get('inflight')
            interrupted = self.get_job(inflight['job']) if inflight else None
            # Also settle an orphan left by a pre-fix CLI resume. Conservatively
            # charge it before any new dispatch can replace that reservation.
            orphaned = interrupted and interrupted['state'] == 'QUEUED' and interrupted['owner'] is None
            if inflight and (inflight['job'] in recovered or orphaned):
                budget = self.get('budget')
                budget['wall_s'] += inflight['reserved_wall_s']
                self.set('budget', budget)
                self.set('inflight', None)
            self.db.execute('COMMIT'); return recovered
        except BaseException:
            self.db.execute('ROLLBACK'); raise
    def get_job(self, job_id):
        row = self.db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None: raise KeyError(job_id)
        item = dict(row); item['spec'] = json.loads(item['spec']); item['result'] = json.loads(item['result']) if item['result'] is not None else None
        item['history'] = [dict(r) for r in self.db.execute('SELECT state,detail FROM events WHERE job_id=? ORDER BY seq', (job_id,))]
        for event in item['history']:
            if event['detail'] is not None: event['detail'] = json.loads(event['detail'])
        return item
    def jobs(self):
        return [self.get_job(r['id']) for r in self.db.execute('SELECT id FROM jobs ORDER BY rowid').fetchall()]
    def get(self, key, default=None):
        row = self.db.execute('SELECT value FROM kv WHERE key=?', (key,)).fetchone()
        return json.loads(row['value']) if row else default
    def set(self, key, value):
        self.db.execute('INSERT INTO kv(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, _json(value)))
    # ---- typed, fenced record history (P02). Envelopes live in the existing `events` table; no new table or queue.
    def commit_record(self, key, *, fence, event_id, event_type, mutate, evidence_ref=None, job_id=None, fence_of=None):
        """Atomically: validate {owner, generation, requirement_revision}, mutate the existing KV record, append a typed event
        envelope (before/after state references) and write `event_cursor`. A repeated event_id is a duplicate delivery: it is
        acknowledged with the original cursor and never mutates again. Raises Fenced for a stale writer."""
        self.db.execute('BEGIN IMMEDIATE')
        try:
            out = self.commit_in_txn(key, fence=fence, event_id=event_id, event_type=event_type, mutate=mutate,
                                     evidence_ref=evidence_ref, job_id=job_id, fence_of=fence_of)
            self.db.execute('COMMIT')
            return out
        except BaseException:
            self.db.execute('ROLLBACK'); raise
    def commit_in_txn(self, key, *, fence, event_id, event_type, mutate, evidence_ref=None, job_id=None, fence_of=None, create=False):
        """Transaction-internal equivalent of commit_record: the caller already holds BEGIN IMMEDIATE (never nest)."""
        if not event_id or not event_type: raise ValueError('typed event needs event_id and event_type')
        seen = self.get('event/' + event_id)
        rec = self.get(key)
        if seen is not None:
            return {'record': rec, 'seq': seen, 'duplicate': True}
        if rec is None and not create: raise KeyError(key)
        check_fence(rec, fence, fence_of)
        if rec is None: rec, before = {}, None
        else:
            rec.pop('event_cursor', None)
            before = self.put_artifact(rec)
        mutate(rec)
        rec.pop('event_cursor', None)
        after = self.put_artifact(rec)
        jid = job_id or key.rsplit('/', 1)[-1]
        env = {'schema': 'hive-event-v1', 'event_id': event_id, 'event_type': event_type, 'key': key, 'fence': fence,
               'requirement_revision': rec.get('requirement_revision'), 'before_ref': before, 'after_ref': after, 'evidence_ref': evidence_ref}
        seq = self.db.execute('INSERT INTO events(job_id,state,detail) VALUES (?,?,?)', (jid, event_type, _json(env))).lastrowid
        rec['event_cursor'] = seq
        self.set(key, rec); self.set('event/' + event_id, seq)
        return {'record': rec, 'seq': seq, 'duplicate': False}
    def record_evidence(self, job_id, event_type, payload, *, event_id=None):
        """Immutable evidence only (stale/late callbacks, refused controls): no record changes, no cursor movement."""
        ref = self.put_artifact(payload)
        env = {'schema': 'hive-event-v1', 'event_id': event_id or uuid.uuid4().hex, 'event_type': event_type, 'evidence_only': True, 'evidence_ref': ref}
        return self.db.execute('INSERT INTO events(job_id,state,detail) VALUES (?,?,?)', (job_id, event_type, _json(env))).lastrowid
    def events_after(self, job_id, after_seq=0, limit=1000):
        rows = self.db.execute('SELECT seq,state,detail FROM events WHERE job_id=? AND seq>? ORDER BY seq LIMIT ?', (job_id, after_seq, limit)).fetchall()
        return [{'seq': r['seq'], 'event_type': r['state'], 'envelope': json.loads(r['detail']) if r['detail'] else None} for r in rows]
    def event_head(self, job_id):
        """Actual last event of a task INCLUDING evidence-only events (which never move a record's event_cursor)."""
        row = self.db.execute('SELECT MAX(seq) AS m FROM events WHERE job_id=?', (job_id,)).fetchone()
        return row['m'] or 0
    def iter_events(self, job_id, after_seq=0, through_seq=None, page=1000):
        """Every event after `after_seq` (through `through_seq`), paginated so no default page size truncates history."""
        while True:
            rows = self.events_after(job_id, after_seq, page)
            for ev in rows:
                if through_seq is not None and ev['seq'] > through_seq: return
                yield ev
            if len(rows) < page: return
            after_seq = rows[-1]['seq']
    def project_job(self, job_id, through_seq=None):
        """Rebuild a record from its typed history alone (reads artifacts; executes nothing, writes nothing). Gaps where the
        record changed outside a typed event (legacy or untracked writers) are reported, never hidden."""
        state, cursor, gaps, prev, typed = None, None, [], None, 0
        for ev in self.events_after(job_id, 0, 1 << 30):
            if through_seq is not None and ev['seq'] > through_seq: break
            env = ev['envelope']
            if not isinstance(env, dict) or env.get('schema') != 'hive-event-v1' or env.get('evidence_only'): continue
            typed += 1
            if env['before_ref'] != prev: gaps.append({'seq': ev['seq'], 'expected_before': prev, 'actual_before': env['before_ref']})
            state, cursor, prev = self.read_artifact(env['after_ref']), ev['seq'], env['after_ref']
        if state is not None: state['event_cursor'] = cursor
        return {'record': state, 'event_cursor': cursor, 'typed_events': typed, 'gaps': gaps}
    def close(self): self.db.close()


class Fenced(PermissionError):
    """A stale owner, generation or requirement revision tried to change an authoritative record."""


def _default_fence(rec):
    lease = (rec or {}).get('lease') or {}
    return {'owner': lease.get('owner'), 'generation': lease.get('generation'), 'requirement_revision': (rec or {}).get('requirement_revision', 1)}


def check_fence(rec, fence, fence_of=None):
    """None = operator/unfenced mutation (existing authority). Otherwise every supplied fence field must equal the record's current one."""
    if fence is None: return
    cur = (fence_of or _default_fence)(rec)
    for k, v in fence.items():
        if cur.get(k) != v: raise Fenced(f'stale {k}: writer has {v!r}, record has {cur.get(k)!r}')



