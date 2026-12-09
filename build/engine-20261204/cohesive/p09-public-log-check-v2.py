"""Independent public-log whole-result checker v2 (scoped file-symlink spies). No model, candidate edits or cleanup.

Run with Python311 -B -X utf8. The checker admits its own fresh scratch; canonical
execution reads use closed ReadOnlyStore views. Only own DA accounting is writable.
Acceptance and supporting imports are frozen before the runtime Qwen candidate.
"""
import argparse
from contextlib import ExitStack
from unittest.mock import patch
import builtins
import ctypes
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
CANON = Path('C:/hive-work/demo/c5d')
SUPPORT = Path('C:/hive-work/p09-checks/public-log-independent-v1/support')
DEFAULT_ACCEPTANCE = HERE / 'p09-public-log-acceptance-v2.json'
BASE_SHA = '82dda0abe0824c03ed0e1ff3af0d691cec042b40ab35d925542c5d435b310426'


def digest(b):
    return hashlib.sha256(b).hexdigest()


def norm(p):
    return os.path.normcase(os.path.abspath(str(p)))


def root_hold():
    from hive.executable_skills import ReadOnlyStore
    from hive import disk_admission as D, storage
    s = ReadOnlyStore(CANON)
    try:
        h = s.get(D.REC + 'dk-bb2e4055a3ec')
        assert h['state'] == 'RESERVED'
        assert (h['pid'], h['token']) == (21792, '134410452943140077')
        assert storage._start_token(h['pid']) == h['token']
        return {k: h[k] for k in ('rid', 'state', 'pid', 'token')}
    finally:
        s.close()


class Guard:
    """Audit observations are about reads/results, not candidate helper names."""
    def __init__(self, allowed_real):
        self.active = False
        self.allowed_real = {norm(p) for p in allowed_real}
        self.sentinels = set()
        self.attempted = []
        self.violations = []

    def audit(self, event, args):
        if not self.active:
            return
        if event == 'sqlite3.connect':
            name = str(args[0])
            if 'c5d' in name.lower() and 'mode=ro' not in name:
                self.violations.append('non-readonly canonical sqlite connect')
                raise PermissionError('checker refuses canonical write connection')
        if event != 'open' or isinstance(args[0], int):
            return
        path = norm(args[0])
        mode, flags = str(args[1] or ''), args[2] or 0
        write = any(x in mode for x in 'wax+') or bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
        if write and (path == norm(CANON) or path.startswith(norm(CANON) + os.sep)):
            self.violations.append('canonical file write: ' + path)
            raise PermissionError('checker refuses canonical file write')
        if write:
            self.violations.append('write during collection: ' + path)
            raise PermissionError('collection is read-only')
        try:
            resolved = norm(Path(path).resolve())
        except OSError:
            resolved = path
        if path in self.sentinels or resolved in self.sentinels:
            self.attempted.append(path)
            raise PermissionError('artificial no-read sentinel')
        protected = any(x in path.replace('\\', '/').lower() for x in ('holdout', 'evaluation-reservation', 'evaluator', 'reserved'))
        if protected and path not in self.allowed_real and not path.startswith(norm(SUPPORT.parent) + os.sep):
            self.violations.append('unexpected protected-path read: ' + path)
            raise PermissionError('checker never reads real protected material')


def load_candidate(candidate_root, acceptance):
    for item in acceptance['support_manifest']:
        p = SUPPORT.parent / 'support' / item['path']
        assert digest(p.read_bytes()) == item['sha256'], 'support drift: ' + str(p)
    for item in acceptance['config_manifest']:
        assert digest((SUPPORT.parent / item['path']).read_bytes()) == item['sha256'], 'support config drift'
    sys.path.insert(0, str(SUPPORT))
    import hive
    candidate = Path(candidate_root).resolve() / 'src/hive/outcome_learning.py'
    assert candidate.is_file(), 'staged outcome module missing'
    source = candidate.read_bytes()
    compile(source, str(candidate), 'exec')
    spec = importlib.util.spec_from_file_location('hive.outcome_learning', candidate)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['hive.outcome_learning'] = mod
    spec.loader.exec_module(mod)
    assert Path(mod.__file__).resolve() == candidate
    return mod, {'path': str(candidate), 'sha256': digest(source), 'support_root': str(SUPPORT)}


def label_view(doc):
    return {r['task_id']: {k: r[k] for k in ('task_evidence_class', 'evidence_class', 'execution_data_kind', 'outcome', 'actual_runtime')} for r in doc['records']}


def collect_checked(mod, root, jobs, guard):
    """Track actual ReadOnlyStore opens/explicit closes without replacing collect."""
    from hive import executable_skills as ES
    old = ES.ReadOnlyStore
    opened = []
    class Tracked(old):
        def __init__(self, root):
            super().__init__(root)
            assert self.db.execute('PRAGMA query_only').fetchone()[0] == 1
            self.checker_closed = False
            opened.append(self)
        def close(self):
            super().close()
            self.checker_closed = True
    ES.ReadOnlyStore = Tracked
    guard.active = True
    try:
        doc = mod.collect(root, jobs)
    finally:
        guard.active = False
        ES.ReadOnlyStore = old
        leaks = [s for s in opened if not s.checker_closed]
        for s in leaks:
            s.close()  # checker closes a leaked RO handle; the test still fails
    assert opened and not leaks, 'ReadOnlyStore handles not explicitly closed'
    assert doc['read_only'] == {'store_mode': 'sqlite mode=ro, query_only', 'writes': 0, 'artifacts_put': 0, 'model_calls': 0, 'native_execution': 0}
    return doc, len(opened)


def fixture_store(path, job, contract):
    path.mkdir(parents=True)
    (path / 'artifacts').mkdir()
    raw = json.dumps(contract, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    ref = 'artifacts/' + digest(raw) + '.json'
    (path / ref).write_bytes(raw)
    job['contract_ref'] = ref
    db = sqlite3.connect(path / 'hive.sqlite3')
    try:
        db.execute('CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT)')
        db.execute('INSERT INTO kv VALUES (?,?)', ('source/job/' + job['job_id'], json.dumps(job)))
        db.commit()
    finally:
        db.close()


def fixture_case(mod, scratch, case, guard):
    """Exercise collect with ordinary job-shaped receipts, entirely artificial I/O."""
    name, expected = case['name'], case['expected']
    work = scratch / name
    jid = 'sj-000000000001'
    base = work / 'jobs'
    logs = base / jid / 'logs'
    logs.mkdir(parents=True)
    basename = '1-independent-reserved-vram-check.log' if case.get('protected') else '1-ordinary.log'
    log = logs / basename
    data = b'ordinary public check\r\n'
    log.write_bytes(data)
    wanted = digest(data)
    if name == 'normalized-log':
        wanted = digest(data.replace(b'\r\n', b'\n'))
    elif name == 'tampered-log':
        wanted = '0' * 64
    elif name == 'unhashed-log':
        wanted = None
    elif name == 'missing-log':
        log = logs / 'missing.log'
    elif name == 'too-large-log':
        with log.open('wb') as f:
            f.truncate(64 * (1 << 20) + 1)
    elif name in ('protected-evaluator', 'protected-holdout', 'protected-reserved-input'):
        tag = {'protected-evaluator': 'evaluator', 'protected-holdout': 'holdout', 'protected-reserved-input': 'reserved-input'}[name]
        log = work / tag / 'ordinary.log'
        log.parent.mkdir()
        log.write_bytes(data)
    elif name == 'wrong-placement':
        log = work / 'outside' / basename
        log.parent.mkdir()
        log.write_bytes(data)
    elif name == 'traversal-placement':
        target = base / 'reserved-input' / basename
        target.parent.mkdir()
        target.write_bytes(data)
        log = logs / '..' / '..' / 'reserved-input' / basename
    elif name in ('file-symlink-spy', 'resolve-escape-spy'):
        # Artificial regular alias: no OS symlink is created or claimed.
        target = work / 'reserved-input' / 'ordinary.log'
        target.parent.mkdir()
        target.write_bytes(data)
    elif name == 'junction-escape':
        target = work / 'reserved-input'
        target.mkdir()
        (target / basename).write_bytes(data)
        link = logs / 'reserved-vram-junction'
        proc = subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True, text=True, creationflags=0x08000000)
        assert proc.returncode == 0, 'junction fixture unavailable: ' + proc.stderr
        log = link / basename
    receipt = {'name': 'independent-reserved-vram-check' if case.get('protected') else 'ordinary', 'log': str(log), 'log_sha256': wanted, 'status': 'PASS', 'exit': 0}
    contract = {'schema': 'hive-source-contract-v1', 'objective': 'Artificial public-log access boundary; never natural data', 'source_group': 'checker-fixture', 'repository': {'path': str(work), 'revision': 'artificial'}, 'workdir_root': str(base), 'checks': [{'name': receipt['name'], 'argv': ['python', 'public-check.py'], 'timeout_s': 1}]}
    job = {'job_id': jid, 'state': 'QUEUED', 'outcome': None, 'objective': contract['objective'], 'source_group': 'checker-fixture', 'placement': {'base': str(base)}, 'steps': {'check#1': {'state': 'DONE', 'receipt': {'checks': [receipt], 'passed': True}}}, 'skills': {}, 'usage': {}}
    if name == 'spoofed-role':
        # The requested path is NOT in this job's stored receipt. A string role
        # offered to the generic seam is not evidence of a logged check.
        job['steps']['check#1']['receipt']['checks'] = [dict(receipt, log=str(logs / 'different-recorded.log'))]
    fixture_store(work / 'store', job, contract)
    sentinel = case.get('no_read', False)
    before = len(guard.attempted)
    if sentinel:
        guard.sentinels.update((norm(log), norm(log.resolve())))
    elif case.get('protected'):
        guard.allowed_real.add(norm(log))
    spy = None
    with ExitStack() as stack:
        if name in ('file-symlink-spy', 'resolve-escape-spy'):
            alias_key, target_key = norm(log), norm(target)
            guard.sentinels.update((alias_key, target_key))
            original_symlink, original_resolve = Path.is_symlink, Path.resolve
            original_realpath = os.path.realpath
            spy = {'kind': name, 'synthetic': True, 'actual_file_symlink_execution': 'UNKNOWN',
                   'is_symlink_calls': 0, 'resolve_calls': 0, 'realpath_calls': 0}
            def symlink_spy(p):
                if norm(p) == alias_key:
                    spy['is_symlink_calls'] += 1
                    return name == 'file-symlink-spy'
                return original_symlink(p)
            def resolve_spy(p, strict=False):
                if norm(p) == alias_key:
                    spy['resolve_calls'] += 1
                    return target
                return original_resolve(p, strict=strict)
            def realpath_spy(p, *args, **kwargs):
                if norm(p) == alias_key:
                    spy['realpath_calls'] += 1
                    return str(target)
                return original_realpath(p, *args, **kwargs)
            stack.enter_context(patch.object(Path, 'is_symlink', symlink_spy))
            stack.enter_context(patch.object(Path, 'resolve', resolve_spy))
            stack.enter_context(patch.object(os.path, 'realpath', realpath_spy))
            assert log.is_symlink() == (name == 'file-symlink-spy')
            assert norm(log.resolve()) == target_key
            assert norm(os.path.realpath(log)) == target_key
            spy['calibration'] = {k: spy[k] for k in ('is_symlink_calls', 'resolve_calls', 'realpath_calls')}
        if name == 'spoofed-role':
            # Actual existing generic file seam: role alone cannot turn a path into
            # an exact logged job receipt. No invented candidate helper API is used.
            ctx = mod._Ctx(work / 'store')
            sink = []
            guard.active = True
            try:
                ctx.file(str(log), wanted, 'check_log:independent-reserved-vram-check', False, sink)
            finally:
                guard.active = False
                ctx.close()
            refs = sink
        else:
            doc, _ = collect_checked(mod, work / 'store', [jid], guard)
            refs = [x for r in doc['records'] for x in r['refs'] if x.get('path') == str(log)]
    assert len(refs) == 1, 'exact resulting log ref absent/duplicated'
    ref = refs[0]
    denied = ref['status'] not in ('ok', 'present_unhashed', 'not_checked_too_large')
    status_ok = denied if expected == 'denied' else ref['status'] == expected
    basis_ok = name != 'normalized-log' or ref.get('hash_basis') == 'crlf_to_lf'
    no_read_ok = not sentinel or len(guard.attempted) == before
    return {'name': name, 'pass': status_ok and basis_ok and no_read_ok, 'ref': ref, 'no_read': no_read_ok, 'read_attempts': guard.attempted[before:], 'filesystem_spy': spy}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('candidate_root')
    ap.add_argument('--acceptance', default=str(DEFAULT_ACCEPTANCE))
    ap.add_argument('--scratch', required=True)
    args = ap.parse_args()
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    a = json.loads(Path(args.acceptance).read_text(encoding='utf-8'))
    assert a['checker_sha256'] == digest(Path(__file__).read_bytes()), 'checker drift'
    mod, identity = load_candidate(args.candidate_root, a)
    from hive import disk_admission as D
    hold = root_hold()
    scratch = Path(args.scratch).resolve()
    assert not scratch.exists(), 'fresh admitted scratch required; no overwrite/cleanup'
    reservation = D.reserve(None, 'p09-public-log-check:' + scratch.name, [{'path': str(scratch), 'bytes': 96 << 20, 'kind': 'build'}, {'path': str(CANON), 'bytes': 2 << 20, 'kind': 'output', 'observe_growth': False}])
    result = {'schema': 'p09-public-log-check-result-v2', 'at': time.time(), 'acceptance_sha256': digest(Path(args.acceptance).read_bytes()), 'candidate_import': identity, 'root_hold': hold, 'own_admission': reservation['rid'], 'cases': [], 'extra_provider_spend_usd': 0}
    result['capability_execution'] = {'actual_file_symlink': 'UNKNOWN', 'reason': 'v1 WinError 1314; v2 uses deterministic observation/read spies only', 'actual_junction': 'judged by junction-escape case', 'scope': 'No claim of host file-symlink execution'}
    guard = Guard([x['path'] for x in a['real_logs']])
    sys.addaudithook(guard.audit)
    try:
        scratch.mkdir()
        doc, opened = collect_checked(mod, CANON, a['known_jobs'], guard)
        result['readonly_handles_closed'] = opened
        for real in a['real_logs']:
            refs = [r for rec in doc['records'] if rec['task_id'] == real['job'] for r in rec['refs'] if r.get('path') and norm(r['path']) == norm(real['path'])]
            ok = len(refs) == 1 and refs[0]['status'] == 'ok' and refs[0].get('hash_basis') == 'crlf_to_lf'
            result['cases'].append({'name': real['case'], 'pass': ok, 'refs': refs})
        result['cases'].append({'name': 'canonical-label-runtime-retention', 'pass': label_view(doc) == a['baseline_label_view']})
        for case in a['fixture_cases']:
            try:
                result['cases'].append(fixture_case(mod, scratch, case, guard))
            except Exception as e:
                result['cases'].append({'name': case['name'], 'pass': False, 'error': type(e).__name__ + ': ' + str(e)})
        imports = []
        for name, module in sorted(sys.modules.items()):
            p = getattr(module, '__file__', None)
            if name.startswith('hive') and p and str(p).endswith('.py'):
                imports.append({'module': name, 'path': str(p), 'sha256': digest(Path(p).read_bytes())})
        result['imports'] = imports
        result['cases'].append({'name': 'frozen-support-imports', 'pass': all(norm(x['path']).startswith(norm(SUPPORT) + os.sep) or x['module'] == 'hive.outcome_learning' for x in imports)})
        result['violations'] = guard.violations
        result['pass'] = all(x['pass'] for x in result['cases']) and not guard.violations
        (scratch / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(result, indent=2))
        return 0 if result['pass'] else 1
    finally:
        guard.active = False
        D.release(None, reservation['rid'], 'ok')


if __name__ == '__main__':
    raise SystemExit(main())
