"""Finish only the read-only smoke after the retained 280-pass landed run."""
import hashlib
import json
import runpy
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
COH = Path(__file__).resolve().parent
G = runpy.run_path(str(COH / 'pa-root-integration-run.py'))
DA, AR, LP, CAN, REPO = (G[k] for k in ('DA', 'AR', 'LP', 'CAN', 'REPO'))
sha, read, root_hold, foreground = (G[k] for k in ('sha', 'read', 'root_hold', 'foreground_clear'))
prior = Path('C:/hive-work/p09-checks/pa-root-land-1796603531870009400/receipt.json')
assert sha(prior) == 'ae115f981f0f3cb371ec0b6c37bbe8fa2810bbeb75e5f2198447ce149905f6f3'
p = read(prior)
assert p['test_counts'][0]['tests'] == '280' and p['test_counts'][0]['failures'] == '0'
assert p['child_imports']['closure_valid'] and p['direct_children_exited']
assert not p['monitor']['triggered']
assert p['calls'][-1]['label'] == 'readonly-smoke' and p['calls'][-1]['returncode'] == 1
assert all(x['returncode'] == 0 for x in p['calls'][:-1])
manifest = read(G['MANIFEST'])
G['verify_parent'](manifest)
G['verify_payload'](p['payload'], REPO, overrides=p['landed_hash_overrides'])
root_hold()
controls = foreground()
demand = G['DEMAND']
profile = LP.check(REPO, 'maintenance', demand=demand)
run = Path('C:/hive-work/p09-checks') / ('pa-root-status-' + str(time.time_ns()))
hold = DA.reserve(str(CAN), run.name, [
    {'path': str(run), 'bytes': 16 << 20, 'kind': 'output', 'observe_growth': True},
    {'path': str(CAN), 'bytes': 4 << 20, 'kind': 'output', 'observe_growth': False}], fixture=False)
run.mkdir(parents=True, exist_ok=False)
job = AR.ChildJob(run / 'children.jsonl')
doc = {'schema': 'pa-root-status-smoke-run-v1', 'landed_checks_receipt': str(prior),
       'landed_checks_sha256': sha(prior), 'status': 'FAILED', 'reservation': hold,
       'scope': 'fresh query-only canonical read; no learning writes, model calls or runtime activation',
       'profile': profile, 'failure': None, 'independent_descendant_extinction': None}
harness = COH / 'pa-root-integration-child.py'
pins = {str(x): sha(x) for x in [Path(__file__), harness, COH / 'pa-root-integration-run.py']}
logfile = None
start = time.monotonic()


def sample():
    root_hold()
    foreground()
    assert DA.held_by_me(str(CAN), hold['rid'])
    return LP.check(REPO, 'maintenance', demand=demand)['measured']


monitor = AR.YieldMonitor(run / 'yield.flag', profile['limits']['ram_reserve_mib'], interval=2,
                          sampler=sample, on_yield=lambda _: job.kill(), deadline=start + 60)
try:
    monitor.start()
    assert not monitor.triggered
    env = AR.child_env(run, 1)
    env['PYTHONPATH'] = str(REPO / 'src')
    argv = [sys.executable, '-B', '-Xutf8', str(harness), str(REPO), str(run), 'smoke']
    proc, logfile = job.start(argv, env, run / 'smoke.log', 'query-only-status-smoke')
    doc['argv'] = argv
    doc['returncode'] = proc.wait(timeout=75)
    assert doc['returncode'] == 0
    doc['smoke'] = read(run / 'smoke.json')
    doc['imports'] = read(run / 'smoke-imports.json')
    assert doc['imports']['closure_valid'] and doc['smoke']['unchanged']
    doc['parent_files_checked'] = G['verify_parent'](manifest)
    G['verify_payload'](p['payload'], REPO, overrides=p['landed_hash_overrides'])
    assert foreground() == controls
    assert {x: sha(x) for x in pins} == pins
    doc['harness_pins'] = pins
    doc['status'] = 'PASS_SCOPED_READONLY_SMOKE'
except BaseException as exc:
    import traceback
    doc['failure'] = traceback.format_exc()
finally:
    monitor.halt()
    exited = job.confirm_exited()
    doc['direct_children_exited'], doc['children'], doc['monitor'] = exited, job.records(), monitor.stop()
    if logfile:
        logfile.close()
    if not exited or doc['monitor']['triggered']:
        doc['status'] = 'FAILED'
    doc['wall_s'] = time.monotonic() - start
    root_hold()
    assert DA.held_by_me(str(CAN), hold['rid'])
    out = run / 'receipt.json'
    out.write_text(json.dumps(doc, indent=2), encoding='utf-8')
    released = DA.release(str(CAN), hold['rid'], 'ok' if doc['status'].startswith('PASS') else ('error' if exited else 'unknown'))
    print(json.dumps({'receipt': str(out), 'sha256': sha(out), 'status': doc['status'],
                      'rid': released['rid'], 'disk_state': released['state'], 'outcome': released['outcome'],
                      'failure': doc['failure']}), flush=True)
raise SystemExit(0 if doc['status'].startswith('PASS') else 1)
