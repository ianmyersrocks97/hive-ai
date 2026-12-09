"""Public artifact-reader contract check; owned scratch is admitted and retained."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time

from hive import disk_admission as DA
from hive.executable_skills import ReadOnlyStore
from hive.storage import Store


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def files(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob('*') if p.is_file() and not p.is_symlink()}


def invoke(reader, ref):
    try:
        value = reader.read_artifact(ref)
        return {'value': 'nonfinite:NaN' if isinstance(value, float) and math.isnan(value) else value}
    except Exception as exc:
        return {'error': type(exc).__name__, 'message': str(exc)}


def check(root):
    cases, skips = [], []
    for mode in ('live_wal', 'closed_immutable'):
        folder = root / mode
        rw = Store(folder)
        ro = None
        try:
            rw.set('reader/live', {'committed': 1})
            valid = [({'a': 1}, rw.put_artifact({'a': 1})), ([1, 'x'], rw.put_artifact([1, 'x'])), (7, rw.put_artifact(7))]
            malformed = []
            for raw, err in ((b'{', 'JSONDecodeError'), (b'\xff', 'UnicodeDecodeError')):
                ref = 'artifacts/' + hashlib.sha256(raw).hexdigest() + '.json'
                (folder / ref).write_bytes(raw)
                malformed.append((ref, err))
            nonfinite = b'NaN'
            nfref = 'artifacts/' + hashlib.sha256(nonfinite).hexdigest() + '.json'
            (folder / nfref).write_bytes(nonfinite)
            tamper = rw.put_artifact({'tamper': True})
            (folder / tamper).write_bytes(b'{}')
            if mode == 'closed_immutable':
                rw.close()
                assert not Path(str(folder / 'hive.sqlite3') + '-wal').exists()
                immutable_before = files(folder)
            else:
                assert Path(str(folder / 'hive.sqlite3') + '-wal').is_file()
            ro = ReadOnlyStore(folder)
            assert ro.get('reader/live') == {'committed': 1}
            assert ro.keys('reader/') == ['reader/live']
            assert ro.db.execute('PRAGMA query_only').fetchone()[0] == 1
            assert not hasattr(ro, 'set') and not hasattr(ro, 'put_artifact')
            try:
                ro.db.execute("INSERT INTO kv(key,value) VALUES ('forbidden','1')")
            except sqlite3.OperationalError as exc:
                assert 'readonly' in str(exc).lower()
            else:
                raise AssertionError('read-only connection allowed a write')
            entries = [(ref, {'value': value}, 'valid-json') for value, ref in valid]
            entries += [(nfref, {'value': 'nonfinite:NaN'}, 'nonfinite-unchanged')]
            entries += [(ref, {'error': 'ValueError', 'message': 'invalid artifact reference'}, 'invalid-ref') for ref in
                        (None, 12, '../x', str(folder / valid[0][1]), valid[0][1].upper())]
            entries += [('artifacts/' + '0' * 64 + '.json', {'error': 'FileNotFoundError'}, 'missing')]
            entries += [(tamper, {'error': 'ValueError', 'message': 'artifact digest mismatch'}, 'tamper')]
            entries += [(ref, {'error': err}, 'malformed-content') for ref, err in malformed]
            artifact_before = files(folder / 'artifacts')
            for ref, expected, kind in entries:
                left, right = invoke(rw, ref), invoke(ro, ref)
                assert left == right, (mode, kind, left, right)
                assert all(right.get(k) == v for k, v in expected.items()), (kind, right, expected)
                cases.append({'mode': mode, 'case': kind, 'result': 'PASS', 'observed': right})
            assert files(folder / 'artifacts') == artifact_before
            ro.close(); ro = None
            if mode == 'closed_immutable':
                assert files(folder) == immutable_before, 'immutable read changed filesystem bytes'
            cases.append({'mode': mode, 'case': 'read-only-connection-and-artifacts', 'result': 'PASS'})
        finally:
            if ro is not None:
                ro.close()
            rw.close()

    for directory in (False, True):
        folder = root / ('directory-link' if directory else 'file-link')
        rw = Store(folder)
        ro = ReadOnlyStore(folder)
        ref = 'artifacts/' + hashlib.sha256(b'{}').hexdigest() + '.json'
        target = root / ('link-target-dir' if directory else 'link-target.json')
        try:
            if directory:
                target.mkdir()
                (target / Path(ref).name).write_bytes(b'{}')
                rw.artifacts.rmdir()  # owned, newly created and empty
                link = rw.artifacts
            else:
                target.write_bytes(b'{}')
                link = folder / ref
            try:
                os.symlink(target, link, target_is_directory=directory)
            except OSError as exc:
                if os.name == 'nt' and getattr(exc, 'winerror', None) == 1314:
                    skips.append({'case': 'directory-symlink' if directory else 'file-symlink', 'reason': 'Windows symlink privilege unavailable', 'winerror': exc.winerror})
                    continue
                raise
            expected = {'error': 'ValueError', 'message': 'artifact symlink refused'}
            assert invoke(rw, ref) == invoke(ro, ref) == expected
            cases.append({'case': 'directory-symlink' if directory else 'file-symlink', 'result': 'PASS'})
        finally:
            ro.close(); rw.close()
    return cases, skips


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--expect-shared', action='store_true')
    args = ap.parse_args()
    shared = ReadOnlyStore.read_artifact is Store.read_artifact
    assert not args.expect_shared or shared
    repo = Path(__file__).resolve().parents[3]
    sources = {str(repo / p): sha(repo / p) for p in ('src/hive/storage.py', 'src/hive/executable_skills.py')}
    root = Path('C:/hive-work/p12-checks') / ('artifact-reader-' + str(time.time_ns()))
    canonical = 'C:/hive-work/demo/c5d'
    hold = DA.reserve(canonical, 'p12-artifact-reader:' + root.name,
                      [{'path': str(root), 'bytes': 8 << 20, 'kind': 'temp'},
                       {'path': canonical, 'bytes': 8 << 20, 'kind': 'output', 'observe_growth': False}])
    outcome = 'error'
    report = {'shared_method': shared, 'source_sha256': sources, 'scratch': str(root), 'disk_rid': hold['rid']}
    try:
        root.mkdir(parents=True)
        report['cases'], report['skips'] = check(root)
        assert all(sha(path) == digest for path, digest in sources.items())
        report['status'] = 'PASS'; outcome = 'ok'
    except Exception as exc:
        report['status'] = 'FAIL'; report['error'] = type(exc).__name__ + ': ' + str(exc)
        raise
    finally:
        (root / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        released = DA.release(canonical, hold['rid'], outcome)
        print(json.dumps({'status': report['status'], 'report': str(root / 'report.json'), 'disk_state': released['state'], 'passed': len(report.get('cases', [])), 'skips': report.get('skips', [])}))


if __name__ == '__main__':
    main()
