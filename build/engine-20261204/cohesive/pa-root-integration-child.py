"""Owned integration harness. No model calls or canonical mutations."""
import hashlib
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
source, output, mode = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
sys.path.insert(0, str(source / 'src'))
os.chdir(source)
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
before = {str(p.resolve()): sha(p) for p in (source / 'src/hive').rglob('*.py')}


def imports():
    rows = []
    for name, module in list(sys.modules.items()):
        if name != 'hive' and not name.startswith('hive.'):
            continue
        if not getattr(module, '__file__', None):
            continue
        p = Path(module.__file__).resolve()
        rows.append({'module': name, 'path': str(p), 'before': before.get(str(p)),
                     'after': sha(p), 'inside_source': p.is_relative_to(source / 'src')})
    valid = bool(rows) and all(r['inside_source'] and r['before'] == r['after'] for r in rows)
    doc = {'imports': rows, 'closure_valid': valid}
    (output / (mode + '-imports.json')).write_text(json.dumps(doc, indent=2), encoding='utf-8')
    return valid


if mode == 'tests':
    import pytest

    class CaptureImports:
        def pytest_sessionfinish(self, session, exitstatus):
            if not imports():
                session.exitstatus = 1

    rc = pytest.main(sys.argv[4:], plugins=[CaptureImports()])
    raise SystemExit(rc)

if mode != 'smoke':
    raise ValueError(mode)

from hive import learning_status as LS
from hive.executable_skills import ReadOnlyStore

canonical = Path('C:/hive-work/demo/c5d')


def logical_state():
    s = ReadOnlyStore(canonical)
    try:
        assert s.db.execute('PRAGMA query_only').fetchone()[0] == 1
        rows = s.db.execute("SELECT key,value FROM kv WHERE key LIKE 'learning/%' OR key LIKE 'selection/%' OR key LIKE 'lineage/%' OR key IN ('current_checkpoint','previous_checkpoint','supervisor/control') ORDER BY key").fetchall()
        ids = [r[0].split('/')[-1] for r in s.db.execute("SELECT key FROM kv WHERE key LIKE 'selection/comparison/%' ORDER BY key")]
        digest = hashlib.sha256(json.dumps([list(r) for r in rows], sort_keys=True).encode()).hexdigest()
        return digest, ids
    finally:
        s.close()


old, comparisons = logical_state()
projections = [LS.status_from_root(canonical, cid) for cid in comparisons]
new, after_ids = logical_state()
assert old == new and comparisons == after_ids, 'canonical learning/control state changed'
assert all(x['read_only'] is True for x in projections)
assert all(x['learning_accepted'] is False for x in projections), 'unexpected real learning acceptance'
doc = {'schema': 'pa-root-readonly-status-smoke-v1', 'canonical': str(canonical),
       'before_sha256': old, 'after_sha256': new, 'unchanged': old == new,
       'comparison_count': len(comparisons), 'projections': projections,
       'scope': 'query-only status projection on existing comparisons; no migration or acceptance'}
(output / 'smoke.json').write_text(json.dumps(doc, indent=2), encoding='utf-8')
assert imports()
print(json.dumps({'smoke': 'PASS', 'comparisons': len(comparisons), 'state_unchanged': True}))
