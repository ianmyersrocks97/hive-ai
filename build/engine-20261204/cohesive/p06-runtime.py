"""Coordinator controls: ordinary registered HIVE queue, no second runtime owner.

Every mutation requires the final candidate receipt, live disk holds and fresh
owner/configuration observation. Cooperative stop is requested only after the
selected job is claimed, so the registered supervisor exits at its next boundary
without starting unrelated idle maintenance. It does not cancel the task.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
from hive import body_jobs as B, disk_admission as D, resource_leases as RL
from hive import source_workflow as SW, supervisor as SV, work_orders as W
from hive.storage import Store, _start_token

CANON = Path('C:/hive-work/demo/c5d')
TASK = 'HIVE-supervisor-c5d'
BASE = Path('D:/hive-work/p06-scenario')
PY = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
ENV = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(name, value):
    path = OUT / (name + '-' + str(time.time_ns()) + '.json')
    path.write_text(json.dumps(value, indent=2, default=str), encoding='utf-8')
    return str(path)


def source_files():
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((ROOT / 'src/hive').rglob('*.py'))}


def checked(s):
    proof = json.loads((OUT / 'p06-candidate-ready.json').read_bytes())
    assert source_files() == proof['source_files'], 'source differs from stable candidate'
    assert subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT, text=True).strip() == 'build/prototype'
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip() == '561aa33f0887cd6b1d135939e04327a4ba83fd87'
    for name in ('coordinator', 'scenario'):
        rec = json.loads((OUT / ('p06-' + name + '-admission.json')).read_bytes())
        hold = s.get(D.REC + rec['rid'])
        assert hold['state'] == 'RESERVED' and _start_token(hold['pid']) == hold['token'], 'hold not positively live'
    assert min(shutil.disk_usage(p).free for p in ('C:/', 'D:/')) > 536870912
    assert not [s.get('resources/lease/' + rid) for rid in s.get('resources/index', [])
                if s.get('resources/lease/' + rid)['state'] != 'SETTLED'], 'unresolved model occupancy'
    assert RL.campaign_authorization(s), 'existing local campaign authorization missing'
    capture = subprocess.run(['C:/Program Files/nodejs/node.exe', 'scripts/lmstudio_lifecycle.mjs', '--request', '-'],
                             input=json.dumps({'action':'capture', 'model':'openai/gpt-oss-20b', 'sdk_root':'C:/hive-tools', 'include_info':True}),
                             cwd=ROOT, env=ENV, capture_output=True, text=True, encoding='utf-8', timeout=45)
    if capture.returncode: raise RuntimeError(capture.stderr[-1200:])
    model = json.loads(capture.stdout)
    baseline = json.loads((OUT / 'p06-model-baseline.json').read_bytes())['capture']
    assert model['config'] == baseline['config'] and model['model'] == baseline['model'], 'loaded configuration changed'
    assert len(model['loaded']) == 1 and model['loaded'][0]['identifier'] == baseline['model'], 'loaded LLM inventory changed'
    return dict(source=proof.get('source_aggregate_sha256'), full_model_capture=model,
                free_bytes={p: shutil.disk_usage(p).free for p in ('C:/', 'D:/')})


def observed(s):
    inst = s.get('supervisor/instance') or {}
    assert inst and B.identity_state(inst) == 'alive', 'registered owner is not positively live'
    cmd = subprocess.check_output(['powershell', '-NoProfile', '-Command',
        "(Get-CimInstance Win32_Process -Filter 'ProcessId=" + str(inst['pid']) + "').CommandLine"], text=True).strip()
    assert 'supervisor run' in cmd and 'c5d' in cmd, 'owner command does not bind canonical supervisor'
    assert _start_token(inst['pid']) == inst['token']
    return dict(instance=inst, command=cmd)


def restart(s):
    before = s.get('supervisor/instance') or {}
    assert (s.get('supervisor/control') or {}).get('pause'), 'restart requires global pause'
    if before:
        state = B.identity_state(before)
        assert state in ('alive', 'dead'), 'unknown old owner'
        if state == 'alive':
            observed(s)
            assert not any(B.identity_state(json.loads(r['value']).get('runner')) == 'alive'
                           for r in s.db.execute("SELECT value FROM kv WHERE key LIKE 'body/inv/%'"))
            SV.control(CANON, stop=True)
            end = time.monotonic() + 35
            while time.monotonic() < end and B.identity_state(before) == 'alive': time.sleep(.1)
            assert B.identity_state(before) == 'dead', 'old owner did not stop'
    end = time.monotonic() + 20
    while True:
        state = subprocess.check_output(['powershell', '-NoProfile', '-Command',
            "[string](Get-ScheduledTask -TaskName '" + TASK + "').State"], text=True).strip()
        if state == 'Ready': break
        assert state == 'Running' and time.monotonic() < end, 'registered task not ready: ' + state
        time.sleep(.2)
    SV.control(CANON, pause=True, stop=False)
    subprocess.run(['powershell', '-NoProfile', '-Command', "Start-ScheduledTask -TaskName '" + TASK + "'"], check=True)
    end = time.monotonic() + 35
    while time.monotonic() < end:
        after = s.get('supervisor/instance') or {}
        if after.get('owner') != before.get('owner') and B.identity_state(after) == 'alive':
            assert (s.get('supervisor/control') or {}).get('pause')
            return dict(before=before, after=after, registered_task=TASK, old_dead=True, after_alive_paused=True)
        time.sleep(.1)
    raise RuntimeError('registered restart did not produce a live paused owner')


def run_one(s, jid):
    original = W.inspect(s, jid)
    assert original['state'] in ('QUEUED', 'PAUSED') and original.get('desired_state') == 'RUNNING'
    assert W.next_runnable(s) == jid and SW.next_runnable(s) is None, 'another task is runnable'
    assert not any(SV.get_job(s, j)['state'] in ('QUEUED', 'RUNNING', 'WAITING_RESOURCE') for j in SV.job_ids(s))
    owner = observed(s)
    assert (s.get('supervisor/control') or {}).get('pause')
    result = dict(job_id=jid, before=original, owner=owner, started_at=time.time())
    path = None
    try:
        SV.control(CANON, pause=False, stop=False)
        deadline = time.monotonic() + 35
        while True:
            job = W.inspect(s, jid)
            if job['state'] == 'RUNNING':
                assert (job.get('lease') or {}).get('pid') == owner['instance']['pid'], 'unexpected job executor'
                assert (job.get('lease') or {}).get('token') == owner['instance']['token']
                result['claim'] = job['lease']
                SV.control(CANON, stop=True)  # consumed only by the supervisor after run_job returns
                result['exit_after_job_requested_at'] = time.time()
                break
            assert job['state'] not in ('VERIFIED', 'BLOCKED'), 'task completed before cooperative exit control'
            assert time.monotonic() < deadline, 'registered owner did not claim task'
            time.sleep(.02)
        # This is observation, not an extra execution allowance. Per-operation
        # timeouts and durable continuations remain owned by ordinary HIVE.
        while True:
            job = W.inspect(s, jid)
            if job['state'] in ('VERIFIED', 'BLOCKED', 'PAUSED') and not job.get('lease'):
                result['after'] = job
                break
            if B.identity_state(owner['instance']) != 'alive':
                raise RuntimeError('registered owner exited with unfinished claim')
            time.sleep(.1)
        SV.control(CANON, pause=True)
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline and B.identity_state(owner['instance']) == 'alive': time.sleep(.1)
        assert B.identity_state(owner['instance']) == 'dead', 'cooperative exit not observed'
        result['old_owner_dead'] = True
        result['after_source_files'] = source_files()
        path = save('p06-ordinary-run', result)
        return dict(job_id=jid, state=job['state'], blocker=job.get('blocker'), receipt=path,
                    owner_dead=True, requires_registered_restart=True)
    finally:
        SV.control(CANON, pause=True)
        if not path: save('p06-ordinary-run-incomplete', result)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='command', required=True)
    sp.add_parser('restart')
    p = sp.add_parser('submit'); p.add_argument('variant', choices=('gala-v1', 'gala-v2'))
    p = sp.add_parser('run'); p.add_argument('job')
    p = sp.add_parser('retry'); p.add_argument('job'); p.add_argument('reason')
    a = ap.parse_args()
    s = Store(CANON)
    try:
        preflight = checked(s)
        receipt = save('p06-control-preflight', preflight | {'command': vars(a), 'instance': s.get('supervisor/instance'), 'control': s.get('supervisor/control')})
        if a.command == 'restart': result = restart(s)
        elif a.command == 'submit':
            observed(s)
            assert (s.get('supervisor/control') or {}).get('pause')
            freeze = json.loads((OUT / 'p06-scenario-inputs.json').read_bytes())
            inp = BASE / a.variant
            actual = {p.relative_to(inp).as_posix(): dict(sha256=sha(p), bytes=p.stat().st_size) for p in sorted(inp.rglob('*')) if p.is_file()}
            assert actual == freeze['variants'][a.variant]
            order = json.loads((OUT / ('p06-' + a.variant + '.order.json')).read_bytes())
            assert Path(order['input']).resolve() == inp.resolve()
            j = W.submit(s, order, intent_id='p06-research-action-' + a.variant,
                         binding={'protocol_sha256':sha(OUT / 'P06_ACCEPTANCE_PROTOCOL.md'), 'frozen_input_sha256':sha(OUT / 'p06-scenario-inputs.json')})
            result = dict(job_id=j['job_id'], state=j['state'], definition_ref=j['definition_ref'], variant=a.variant)
        elif a.command == 'retry':
            observed(s)
            assert (s.get('supervisor/control') or {}).get('pause')
            old = W.inspect(s, a.job)
            assert old['state'] == 'BLOCKED' and not old.get('lease')
            j = W.retry(s, a.job, a.reason)
            result = dict(job_id=j['job_id'], before=old, state=j['state'], reason=a.reason)
        else: result = run_one(s, a.job)
        result['preflight_receipt'] = receipt
        record = save('p06-control-' + a.command, result)
        print(json.dumps(result | {'control_receipt': record}, default=str))
    finally: s.close()


if __name__ == '__main__': main()
