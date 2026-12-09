"""P09 scoped controls for the registered canonical supervisor. This script never executes a source job itself."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from hive import body_jobs as B, disk_admission as D, harness_bridge as HB
from hive import operational_learning as OL, operator_runtime as O, resource_leases as RL
from hive import source_workflow as SW, supervisor as SV, work_orders as W, workflow_graph as WG
from hive.storage import Store, _start_token

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
CANON = Path('C:/hive-work/demo/c5d')
HID = 'ol-a3c9433a43001d4a'
JID = 'sj-8f1bf11ee1ac'
TASK = 'HIVE-supervisor-c5d'
ENV = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(label, value):
    p = OUT / (label + '-' + str(time.time_ns()) + '.json')
    p.write_text(json.dumps(value, indent=2, default=str) + '\n', encoding='utf-8')
    return str(p)


def observed(s):
    owner = s.get(SV.INST) or {}
    assert B.identity_state(owner) == 'alive', 'supervisor identity is not positively live'
    cmd = subprocess.check_output(['powershell', '-NoProfile', '-Command',
        "(Get-CimInstance Win32_Process -Filter 'ProcessId=" + str(owner['pid']) + "').CommandLine"], text=True).strip()
    assert 'supervisor run' in cmd and 'c5d' in cmd and _start_token(owner['pid']) == owner['token']
    return owner


def flags(s, owner, **values):
    with O._txn(s):
        current = s.get(SV.INST) or {}
        assert all(current.get(k) == owner.get(k) for k in ('owner', 'pid', 'token'))
        assert B.identity_state(owner) == 'alive', 'control needs a fresh live owner'
        ctl = s.get(SV.CTL, {}); ctl.update(values); s.set(SV.CTL, ctl)


def checked(s):
    proof = json.loads((OUT / 'p09-operational-ready.json').read_bytes())
    assert proof['review'] == 'PASS_SCOPED'
    for rel, h in proof['files'].items(): assert sha(ROOT / rel) == h, 'source changed since scoped readiness: ' + rel
    assert subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT, text=True).strip() == 'build/prototype'
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip() == '561aa33f0887cd6b1d135939e04327a4ba83fd87'
    hold = s.get(D.REC + 'dk-bb2e4055a3ec')
    assert hold['state'] == 'RESERVED' and _start_token(hold['pid']) == hold['token']
    assert RL.campaign_authorization(s)
    assert not [r for rid in s.get(RL.IDX, []) if (r := s.get(RL.LEASE + rid)) and r['state'] != 'SETTLED'], 'unfinished model lease'
    model = subprocess.run(['C:/Program Files/nodejs/node.exe', 'scripts/lmstudio_lifecycle.mjs', '--request', '-'],
        input=json.dumps({'action': 'capture', 'model': 'openai/gpt-oss-20b', 'sdk_root': 'C:/hive-tools', 'include_info': True}),
        cwd=ROOT, env=ENV, capture_output=True, text=True, encoding='utf-8', timeout=45)
    assert model.returncode == 0, model.stderr[-1000:]
    capture = json.loads(model.stdout)
    baseline = json.loads((OUT / 'p06-model-baseline.json').read_bytes())['capture']
    assert capture['model'] == baseline['model'] and capture['config'] == baseline['config']
    assert len(capture['loaded']) == 1 and capture['loaded'][0]['identifier'] == baseline['model']
    free = {v: shutil.disk_usage(v).free for v in ('C:/', 'D:/')}
    assert min(free.values()) > 536870912
    return {'model': capture, 'free_bytes': free, 'hypothesis': s.get(OL.STATE + HID) if HID else None,
            'supervisor': s.get(SV.INST), 'control': s.get(SV.CTL), 'checkpoint': s.get('current_checkpoint')}


def no_foreign_work(s):
    assert SW.next_runnable(s) in (None, JID), 'foreign runnable source job'
    assert W.next_runnable(s) is None, 'foreign work order'
    assert not any(SV.get_job(s, j)['state'] in ('QUEUED', 'RUNNING', 'WAITING_RESOURCE') for j in SV.job_ids(s))
    assert all((h.get('binding') or {}).get('task_id') == JID for h in WG.pending_hooks(s)), 'foreign workflow hook'


def restart(s):
    assert s.get(SV.CTL, {}).get('pause')
    owner = observed(s)
    no_foreign_work(s)
    assert not any(B.identity_state(json.loads(r['value']).get('runner')) == 'alive'
                   for r in s.db.execute("SELECT value FROM kv WHERE key LIKE 'body/inv/%'"))
    flags(s, owner, maintenance_hold=True, pause=True, stop=True)
    end = time.monotonic() + 35
    while B.identity_state(owner) == 'alive' and time.monotonic() < end: time.sleep(.1)
    assert B.identity_state(owner) == 'dead', 'cooperative stop not confirmed'
    # No second runtime: restart only the already registered scheduled task.
    end = time.monotonic() + 20
    while True:
        state = subprocess.check_output(['powershell', '-NoProfile', '-Command',
            "[string](Get-ScheduledTask -TaskName '" + TASK + "').State"], text=True).strip()
        if state == 'Ready': break
        assert state == 'Running' and time.monotonic() < end
        time.sleep(.2)
    SV.control(CANON, pause=True, stop=False, maintenance_hold=True)
    subprocess.run(['powershell', '-NoProfile', '-Command', "Start-ScheduledTask -TaskName '" + TASK + "'"], check=True)
    end = time.monotonic() + 35
    while time.monotonic() < end:
        nxt = s.get(SV.INST) or {}
        if nxt.get('owner') != owner['owner'] and B.identity_state(nxt) == 'alive':
            observed(s)
            assert s.get(SV.CTL, {}).get('pause') and s.get(SV.CTL, {}).get('maintenance_hold')
            return {'before': owner, 'after': nxt, 'old_dead': True, 'new_alive_paused': True, 'registered_task': TASK}
        time.sleep(.1)
    raise RuntimeError('new registered supervisor was not observed')


def advance(s):
    owner = observed(s); no_foreign_work(s)
    assert s.get(SV.CTL, {}).get('pause')
    trace = {'owner': owner, 'started_at': time.time(), 'before': s.get(OL.STATE + HID) if HID else None, 'transitions': []}
    maintenance = s.get(SV.MAINT)
    last = None
    try:
        flags(s, owner, maintenance_hold=True, pause=False, stop=False)
        while True:
            assert B.identity_state(owner) == 'alive', 'registered supervisor exited'
            no_foreign_work(s)
            h, j = (s.get(OL.STATE + HID) if HID else None), s.get(SW.JOB + JID)
            key = (h.get('state') if h else None, j and j.get('state'), j and j.get('event_cursor'))
            if key != last:
                row = {'at': time.time(), 'hypothesis_state': h.get('state') if h else None, 'job_state': j and j.get('state'),
                       'job_event_cursor': j and j.get('event_cursor'), 'job_lease': j and j.get('lease')}
                trace['transitions'].append(row); print(json.dumps(row), flush=True); last = key
            parked = j and j.get('state') in ('BLOCKED', 'NEEDS_RECONCILIATION', 'AWAITING_CHECK', 'PAUSED') and not WG.host_wake(s, j)
            watched = (h.get('state') not in ('REGISTERED', 'SUBMITTING', 'SUBMITTED')) if HID else bool(j and j.get('state') in SW.TERMINAL)
            if (parked and not any((h.get("binding") or {}).get("task_id") == JID for h in WG.pending_hooks(s))) or watched:
                trace.update(after_hypothesis=h, after_job=j, pending_host=[p for p in HB.pending_requests(s) if p['task_id'] == JID])
                break
            time.sleep(.1)
    finally:
        flags(s, owner, pause=True, maintenance_hold=True)
        trace['ordinary_maintenance_unchanged'] = s.get(SV.MAINT) == maintenance
        trace['completed_at'] = time.time()
        path = save('p09-runtime-advance', trace)
    assert trace['ordinary_maintenance_unchanged'], 'unrelated maintenance ran'
    return {'receipt': path, 'hypothesis_state': (trace['after_hypothesis'] or {}).get('state'), 'job_state': (trace['after_job'] or {}).get('state')}


def packet(s):
    rows = [p for p in HB.pending_requests(s) if p['task_id'] == JID]; assert len(rows) == 1
    pending = rows[0]; artifact = s.read_artifact(pending['request_ref'])
    result = OUT / 'p09-path-preflight-native-result.json'; assert not result.exists()
    body = {'pending': pending, 'artifact': artifact, 'task_text': s.read_artifact(artifact['packet_text_ref'])['text'],
            'read_only_source_root': artifact['native_request']['workspace'], 'result_file': str(result),
            'classification': 'T3 native host assistance; runtime HIVE alone applies and checks'}
    p = OUT / 'p09-path-preflight-host-packet.json'; assert not p.exists()
    p.write_text(json.dumps(body, indent=2) + '\n', encoding='utf-8')
    return {'packet': str(p), 'result': str(result), 'pending': pending}


def main():
    global HID, JID
    ap = argparse.ArgumentParser(); ap.add_argument('command', choices=['preflight', 'restart', 'advance', 'packet'])
    args = ap.parse_args()
    target = json.loads((OUT / 'p09-operational-ready.json').read_bytes())
    HID, JID = target.get('hid', HID), target.get('job_id', JID)
    s = Store(CANON)
    try:
        before = checked(s); save('p09-runtime-preflight', {'command': args.command, **before})
        result = {'preflight': before} if args.command == 'preflight' else globals()[args.command](s)
        print(json.dumps({'result': result, 'receipt': save('p09-runtime-' + args.command, result)}, indent=2))
    finally: s.close()


if __name__ == '__main__': main()
