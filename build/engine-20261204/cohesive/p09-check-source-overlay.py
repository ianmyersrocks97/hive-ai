"""Verify the replacement frozen patch against the actual archive format, before registering another runtime hypothesis."""
import hashlib, json, time
from pathlib import Path
from hive import disk_admission as DA, source_workflow as SW
from hive.storage import Store

OUT = Path(__file__).resolve().parent
BASE = Path('C:/hive-work/p09-checks/source-overlay-r3')
assert not BASE.exists(), 'retain any earlier run; choose a fresh path'
c = json.loads((OUT / 'p09-path-preflight.contract.json').read_bytes())
patch = OUT / 'p09-source-base-r3.patch'
c['base_patch'] = {'path': str(patch), 'sha256': hashlib.sha256(patch.read_bytes()).hexdigest()}
demands = SW._disk_demand(c, BASE / 'snapshot')
demands.append({'path': str(BASE), 'bytes': 16 << 20, 'kind': 'output'})
demands.append({'path': 'C:/hive-work/demo/c5d', 'bytes': 8 << 20, 'kind': 'output', 'observe_growth': False})
hold = DA.reserve(None, 'p09-source-overlay-r3', demands)
report = {'at': time.time(), 'disk_rid': hold['rid'], 'base_patch': c['base_patch']}
state = 'error'
try:
    BASE.mkdir(parents=True)
    s = Store(BASE / 'store')
    try: report['prepare'] = SW._prepare(s, {}, c, BASE / 'snapshot', None)
    finally: s.close()
    mismatches = []
    for rel, want in c['provenance']['base_source_files'].items():
        p = BASE / 'snapshot/work' / rel
        got = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
        if got != want: mismatches.append({'path': rel, 'expected': want, 'actual': got})
    report.update(pinned_files=len(c['provenance']['base_source_files']), mismatches=mismatches)
    assert not mismatches, 'prepared bytes differ from the frozen source manifest'
    report['status'] = 'PASS_EXACT_FROZEN_SOURCE'
    state = 'ok'
finally:
    report['outcome'] = state
    (OUT / 'p09-source-overlay-r3-verification.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    release = DA.release(None, hold['rid'], state)
    print(json.dumps({'report': report, 'released': release['state']}, indent=2))
